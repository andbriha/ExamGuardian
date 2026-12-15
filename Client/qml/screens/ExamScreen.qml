import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs as Dialogs

Page {
    id: root
    background: Rectangle { color: "#F5F7FA" }
    signal examFinished()

    // Дані завантажуються через ExamVM
    property bool isLoaded:       false
    property var  questions:      ExamVM.questions
    readonly property var currentQuestion: questions && questions[currentIndex] ? questions[currentIndex] : null
    readonly property var interaction: currentQuestion?.interaction
    readonly property bool written: !!currentQuestion && currentQuestion.written === true
    readonly property bool multiple: !!currentQuestion && currentQuestion.multipleAnswers === true
    readonly property bool listeningQuestion: !!currentQuestion && currentQuestion.hasAudio === true
    readonly property int answeredCount: questions ? questions.filter(q =>
        q.interaction ? q.interaction.prompts.every((_, i) => !!answers[q.id]?.[i]?.trim()) :
        q.written ? !!(answers[q.id] || "").trim() : q.multipleAnswers ? !!answers[q.id] : answers[q.id] !== undefined).length : 0

    function prompt(question) {
        if (question?.interaction?.kind !== "gaps") return question?.text || ""
        let number = 0
        return question.text.replace(/___/g, () => "[" + (++number) + "]")
    }

    function stopAudio() {
        if (ExamVM.listening) ExamVM.listening.stop()
    }
    onCurrentIndexChanged: stopAudio()
    onCanAnswerChanged: if (!canAnswer) stopAudio()
    Component.onDestruction: stopAudio()

    function selected(value, index) {
        return multiple ? !!(value & (1 << index)) : value === index
    }

    function choose(index) {
        if (!canAnswer || !currentQuestion) return
        const id = currentQuestion.id
        recordAnswer(multiple ? (answers[id] || 0) ^ (1 << index) : index)
        ExamVM.saveAnswers(answers)
    }

    function recordAnswer(value) {
        const id = currentQuestion.id
        const updated = Object.assign({}, answers)
        updated[id] = value
        answers = updated
        if (conflicts[id] !== undefined) {
            ExamVM.resolveAnswer(String(id))
            conflicts = ExamVM.answerConflicts()
        }
    }

    Timer {
        id: saveWritten
        interval: 350
        onTriggered: if (root.canAnswer) ExamVM.saveAnswers(root.answers)
    }

    property int  currentIndex:   0
    property int  totalSeconds:   ExamVM.durationSeconds
    property var  answers:        ({})  // Question ID to index, selection mask, text or ordered answer fields

    // Таймер
    Timer {
        id: examTimer
        interval: 1000
        repeat:   true
        running:  isLoaded && !root.resultSuccess && root.totalSeconds > 0
        onTriggered: {
            root.totalSeconds = ExamVM.durationSeconds
            if (root.totalSeconds <= 0) submitExam()
        }
    }

    function formatTime(secs) {
        let m = Math.floor(secs / 60)
        let s = secs % 60
        return String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0")
    }

    property bool resultSuccess: false
    property string saveStatus: ""
    property var conflicts: ({})

    function reviewNextConflict() {
        for (let i = 0; i < questions.length; ++i) {
            if (conflicts[questions[i].id] !== undefined) {
                currentIndex = i
                return
            }
        }
    }
    property string loadError: ""
    property int interruptedSession: 0
    property url appealPhoto: ""
    Dialogs.FileDialog {
        id: photoPicker
        nameFilters: ["Photos (*.jpg *.jpeg *.png)"]
        onAccepted: root.appealPhoto = selectedFile
    }
    property string resultMessage: ""

    property bool submitting: false
    readonly property bool showQuestions: root.isLoaded && mainWindow.isExamActive && !root.resultSuccess && root.totalSeconds > 0
    readonly property bool canAnswer: showQuestions && !root.submitting
    Timer {
        id: deadlineRetry
        interval: 10000
        onTriggered: root.submitExam()
    }

    function submitExam() {
        if (root.resultSuccess || !root.isLoaded) return
        root.totalSeconds = ExamVM.durationSeconds
        if (root.totalSeconds <= 0) {
            confirmDialog.close()
            mainWindow.exitExamMode()
        }
        if (root.submitting) return
        root.submitting = true
        ExamVM.submitAnswers(root.answers)
    }

    Connections {
        target: ExamVM
        function onResumeRequired(sessionId) { root.interruptedSession = sessionId }
        function onResumeMessage(message) { root.loadError = message }
        function onExamLoaded() {
            root.interruptedSession = 0
            root.loadError = ""
            root.questions    = ExamVM.questions
            root.totalSeconds = ExamVM.durationSeconds
            root.answers = ExamVM.savedAnswers
            response.reload()
            root.conflicts = ExamVM.answerConflicts()
            root.reviewNextConflict()
            root.isLoaded     = true
            if (root.totalSeconds > 0) mainWindow.enterExamMode()
            else submitExam()
        }
        function onSubmitFinished(success, message) {
            root.submitting = false
            if (root.resultSuccess) return
            if (!success && ExamVM.durationSeconds <= 0) {
                mainWindow.exitExamMode()
                root.saveStatus = qsTr("Time is up. Waiting for the server to confirm the result. Keep the client open.")
                deadlineRetry.restart()
                return
            }
            resultSuccess = success
            if (success) mainWindow.exitExamMode()
            resultMessage = message
            resultDialog.open()
        }
        function onExamLoadFailed(message) { root.loadError = message }
        function onAnswersSaving() {
            root.saveStatus = qsTr("Saving answers…")
            if (!saveDelay.running) saveDelay.start()
        }
        function onAnswersSaved(success) {
            if (success) { saveDelay.stop(); root.saveStatus = "Відповіді збережено" }
            else { root.saveStatus = "Очікуємо підтвердження збереження…"; if (!saveDelay.running) saveDelay.start() }
        }
        function onSessionTerminated() { mainWindow.exitExamMode(); resultSuccess = true; resultMessage = "Спробу завершено сервером або викладачем."; resultDialog.open() }
    }

    Timer { id: saveDelay; interval: 10000; onTriggered: root.saveStatus = "Не вдалося підтвердити збереження відповідей. Перевірте з’єднання; клієнт повторює спробу." }
    Timer { interval: 5000; repeat: true; running: root.isLoaded && mainWindow.isExamActive; onTriggered: { ExamVM.saveAnswers(root.answers); ExamVM.heartbeat() } }
    Component.onCompleted: {
        ExamVM.loadExam()
    }

    Loader {
        id: pad
        objectName: "scratchpadLoader"
        active: root.showQuestions && ExamVM.allowDigitalScratchpad === true
        visible: active && padButton.checked
        width: Math.min(root.width * 0.36, 420)
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.margins: 16
        sourceComponent: Scratchpad {
            editable: root.canAnswer && pad.visible
            attemptId: ExamVM.sessionId
            onCloseRequested: padButton.checked = false
        }
        onActiveChanged: if (!active) padButton.checked = false
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 40
        anchors.rightMargin: pad.visible ? pad.width + 32 : 40
        spacing: 16

        // Proctoring observations are reviewed by the examiner without interrupting the student.
        ColumnLayout {
            visible: root.interruptedSession > 0 && !root.isLoaded
            Layout.fillWidth: true
            TextField {
                id: reason
                Layout.fillWidth: true
                maximumLength: 1000
                placeholderText: qsTr("Explain the interruption to your teacher")
            }
            RowLayout {
                Button {
                    text: root.appealPhoto.toString() ? qsTr("Remove photo") : qsTr("Attach photo (optional)")
                    onClicked: {
                        if (root.appealPhoto.toString()) root.appealPhoto = ""
                        else photoPicker.open()
                    }
                }
                Button {
                    text: qsTr("Request permission")
                    enabled: reason.text.trim().length > 0
                    onClicked: ExamVM.requestResume(root.interruptedSession, reason.text, root.appealPhoto)
                }
                Button {
                    text: qsTr("Repeat verification")
                    onClicked: {
                        const stack = root.StackView.view
                        stack.pop(stack.get(stack.depth - 3))
                    }
                }
            }
        }
        Label { text: root.loadError; visible: text.length > 0; color: "#b91c1c"; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        Button { text: "Повторити підключення"; visible: root.loadError.length > 0; onClicked: { root.loadError = ""; ExamVM.loadExam() } }
        RowLayout {
            Layout.fillWidth: true
            visible: root.showQuestions && Object.keys(root.conflicts).length > 0
            Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: "#92400e"
                text: qsTr("Answers to review: %1. Review each local draft and confirm the answer to keep.").arg(Object.keys(root.conflicts).length)
            }
            Button { text: qsTr("Review"); onClicked: root.reviewNextConflict() }
        }
        Label { text: root.saveStatus; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        // Топ-панель
        Rectangle {
            Layout.fillWidth: true
            height: 60
            color: "white"
            radius: 8
            border.color: "#E2E8F0"

            RowLayout {
                anchors.fill:    parent
                anchors.margins: 15
                spacing: 15

                Label {
                    text: ExamVM.examTitle
                    font.pixelSize: 16
                    font.bold: true
                    color: "#2D3748"
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }

                Label {
                    text: root.formatTime(root.totalSeconds)
                    font.pixelSize: 18
                    font.bold: true
                    color: root.totalSeconds < 300 ? "#E53E3E" : "#2D3748"
                }

                Button {
                    id: padButton
                    objectName: "scratchpadToggle"
                    visible: pad.active
                    enabled: root.canAnswer
                    checkable: true
                    text: qsTr("Notes")
                    onClicked: if (checked && pad.item) pad.item.focusEditor()
                }

                Button {
                    text: "Завершити іспит"
                    palette.button: "#E53E3E"
                    palette.buttonText: "white"
                    enabled: root.canAnswer
                    onClicked: confirmDialog.open()
                }
            }
        }

        Label { text: mainWindow.technicalStatus; visible: text.length > 0; color: "#92400e"; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        Label { text: "Камера не надсилає кадри. Перевірте підключення; ваші відповіді зберігаються окремо."; visible: mainWindow.cameraNeedsAttention; color: "#92400e"; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        Label { text: "Мікрофон недоступний. Перевірте підключення та дозвіл на запис; за потреби зверніться до викладача."; visible: mainWindow.microphoneNeedsAttention; color: "#92400e"; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        Label { text: mainWindow.uploadStatus; visible: !mainWindow.isExamActive; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        Button { text: "Закрити клієнт"; visible: root.resultSuccess && !mainWindow.isExamActive; enabled: mainWindow.pendingVideoUploads === 0; onClicked: Qt.quit() }
        Button { text: "Вийти зі збереженою чергою на цьому ПК"; visible: root.resultSuccess && !mainWindow.isExamActive && mainWindow.pendingVideoUploads > 0; onClicked: Qt.quit() }
        // Лічильник питань
        Label {
            text: "Питання " + (root.currentIndex + 1) +
                  " з " + root.questions.length
            font.pixelSize: 13
            color: "#718096"
        }

        // Блок питання
        Rectangle {
            Layout.fillWidth: true
            visible: root.showQuestions
            height: questionLabel.implicitHeight + 40
            color: "white"
            radius: 8
            border.color: "#E2E8F0"

            Label {
                id: questionLabel
                textFormat: Text.PlainText
                anchors { fill: parent; margins: 20 }
                text: root.questions.length > 0
                      ? root.prompt(root.currentQuestion)
                      : "Завантаження..."
                font.pixelSize: 16
                wrapMode: Text.WordWrap
                color: "#2D3748"
            }
        }

        // Варіанти відповідей
        Label {
            visible: root.showQuestions && root.listeningQuestion
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            text: qsTr("Use headphones if allowed. Microphone monitoring continues during playback.")
        }

        RowLayout {
            visible: root.showQuestions && (root.multiple || root.listeningQuestion)
            Layout.fillWidth: true
            Button {
                objectName: "playListening"
                visible: root.listeningQuestion
                readonly property string playback: ExamVM.listening ? ExamVM.listening.state : "idle"
                text: playback === "loading" ? qsTr("Loading audio…")
                    : playback === "playing" ? qsTr("Stop audio")
                    : playback === "error" ? qsTr("Retry audio") : qsTr("Play audio")
                enabled: root.canAnswer && playback !== "loading"
                onClicked: {
                    if (playback === "playing") root.stopAudio()
                    else ExamVM.playQuestionAudio(root.currentQuestion.id)
                }
            }
            Label {
                visible: root.multiple
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: qsTr("Select all correct answers. Only an exact match earns points.")
            }
        }

        InteractionFields {
            visible: root.showQuestions && !!root.interaction
            enabled: root.canAnswer
            Layout.fillWidth: true
            Layout.fillHeight: true
            task: root.interaction
            response: root.interaction ? root.answers[root.currentQuestion.id] : undefined
            draft: root.interaction ? root.conflicts[root.currentQuestion.id] : undefined
            onEdited: values => {
                if (!root.canAnswer || !root.interaction) return
                root.recordAnswer(values)
                if (root.interaction.kind === "matching") ExamVM.saveAnswers(root.answers)
                else saveWritten.restart()
            }
        }

        ColumnLayout {
            visible: root.showQuestions && root.written
            Layout.fillWidth: true
            Layout.fillHeight: true
            readonly property var draft: root.written ? root.conflicts[root.currentQuestion.id] : undefined
            id: writing
            RowLayout {
                visible: writing.draft !== undefined
                Button {
                    text: qsTr("Use local draft")
                    enabled: root.canAnswer
                    onClicked: { response.restoring = true; response.text = writing.draft; response.restoring = false; response.saveText() }
                }
                Button {
                    text: qsTr("Keep server text")
                    enabled: root.canAnswer
                    onClicked: response.saveText()
                }
            }
            ScrollView {
                Layout.fillWidth: true
                Layout.preferredHeight: 80
                visible: writing.draft !== undefined
                TextArea {
                    readOnly: true
                    text: writing.draft ?? ""
                    wrapMode: TextEdit.Wrap
                    textFormat: TextEdit.PlainText
                }
            }
            ScrollView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                TextArea {
                    id: response
                    objectName: "writtenResponse"
                    placeholderText: qsTr("Write your answer here")
                    wrapMode: TextEdit.Wrap
                    textFormat: TextEdit.PlainText
                    readOnly: !root.canAnswer
                    property bool restoring: false
                    function reload() {
                        restoring = true
                        clear()
                        text = root.currentQuestion?.written ? root.answers[root.currentQuestion.id] || "" : ""
                        restoring = false
                    }
                    function saveText() {
                        if (restoring || !root.canAnswer || !root.written) return
                        if (text.length > 4000) {
                            remove(4000, text.length)
                            return
                        }
                        root.recordAnswer(text)
                        saveWritten.restart()
                    }
                    onTextChanged: saveText()
                    Connections {
                        target: root
                        function onCurrentQuestionChanged() { response.reload() }
                    }
                }
            }
            Label { text: qsTr("Graded by your instructor (%1 of 4000 characters)").arg(response.text.length) }
        }

        ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.showQuestions && !root.written && !root.interaction
            clip: true
            contentWidth: availableWidth
            Column {
                width: parent.width
                spacing: 8
                Repeater {
                    model: root.currentQuestion ? root.currentQuestion.options : []
                    delegate: Loader {
                        id: option
                        required property var modelData
                        width: parent.width
                        readonly property int number: modelData.orderIndex
                        readonly property string label: root.currentQuestion && root.selected(root.conflicts[root.currentQuestion.id], number)
                            ? qsTr("%1 (local draft)").arg(modelData.text) : modelData.text
                        readonly property bool chosen: !!root.currentQuestion && root.selected(root.answers[root.currentQuestion.id], number)
                        sourceComponent: root.multiple ? check : radio
                        Component {
                            id: check
                            CheckDelegate {
                                objectName: "answerOption" + option.number
                                enabled: root.canAnswer
                                text: option.label
                                checked: option.chosen
                                onClicked: root.choose(option.number)
                            }
                        }
                        Component {
                            id: radio
                            RadioDelegate {
                                objectName: "answerOption" + option.number
                                enabled: root.canAnswer
                                text: option.label
                                checked: option.chosen
                                onClicked: root.choose(option.number)
                            }
                        }
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true

            Button {
                text: "← Назад"
                enabled: root.canAnswer && root.currentIndex > 0
                onClicked: root.currentIndex--
            }

            Item { Layout.fillWidth: true }

            Label {
                text: root.answeredCount +
                      " / " + root.questions.length + " відповідей"
                color: "#718096"
                font.pixelSize: 14
                font.bold: true
            }

            Item { Layout.fillWidth: true }

            Button {
                text: "Далі →"
                visible: root.canAnswer && root.currentIndex < root.questions.length - 1
                highlighted: true
                onClicked: root.currentIndex++
            }

            Button {
                text: "Здати іспит ✓"
                visible: root.currentIndex >= root.questions.length - 1
                palette.button: "#2E7D32"
                palette.buttonText: "white"
                highlighted: true
                enabled: root.canAnswer
                onClicked: confirmDialog.open()
            }
        }
    }

    Dialog {
        id: confirmDialog
        anchors.centerIn: parent
        title: "Завершити іспит?"
        modal: true
        standardButtons: Dialog.Yes | Dialog.No
        Label {
            text: "Відповіли на " + root.answeredCount +
                  " з " + root.questions.length + " питань.\nПродовжити?"
            wrapMode: Text.WordWrap
        }
        onAccepted: root.submitExam()
    }

    Dialog {
        id: resultDialog
        anchors.centerIn: parent
        width: 420
        title: "Результати тестування"
        modal: true
        closePolicy: Popup.NoAutoClose
        standardButtons: Dialog.Ok

        ColumnLayout {
            spacing: 15
            anchors.fill: parent

            Label {
                text: "📋 Підсумок"
                font.pixelSize: 18
                font.bold: true
                color: "#2E7D32"
            }

            Label {
                text: root.resultMessage
                font.pixelSize: 16
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }

            Label {
                text: "Стан передачі відеоматеріалів буде показано окремо після завершення."
                font.pixelSize: 12
                color: "#718096"
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
        }

        onAccepted: { if (root.resultSuccess) root.examFinished() }
    }
}
