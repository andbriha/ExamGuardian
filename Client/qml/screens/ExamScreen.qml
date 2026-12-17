import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs as Dialogs

Page {
    id: root
    background: Rectangle { color: "#f3f6fa" }
    signal examFinished()
    palette.windowText: "#233f59"

    // Data is loaded through ExamVM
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
    onCurrentIndexChanged: {
        stopAudio()
        optionScroll.contentItem.contentY = 0
    }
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

    // Timer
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
            if (success) { saveDelay.stop(); root.saveStatus = "Answers saved" }
            else { root.saveStatus = "Waiting for save confirmation…"; if (!saveDelay.running) saveDelay.start() }
        }
        function onSessionTerminated() { mainWindow.exitExamMode(); resultSuccess = true; resultMessage = "The attempt was ended by the server or teacher."; resultDialog.open() }
    }

    Timer { id: saveDelay; interval: 10000; onTriggered: root.saveStatus = "Could not confirm that answers were saved. Check your connection; the client is retrying." }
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
        anchors.margins: 24
        anchors.rightMargin: pad.visible ? pad.width + 32 : 24
        spacing: 12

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
        Button { text: "Reconnect"; visible: root.loadError.length > 0; onClicked: { root.loadError = ""; ExamVM.loadExam() } }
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

        // Top panel
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 72
            color: "#122f4d"
            radius: 14
            border.color: "#E2E8F0"

            RowLayout {
                anchors.fill:    parent
                anchors.margins: 15
                spacing: 15

                Image { source: "qrc:/brand/logo-dark.png"; Layout.preferredWidth: 26; Layout.preferredHeight: 26; mipmap: true; visible: parent.width > 650 }
                Label {
                    text: ExamVM.examTitle
                    textFormat: Text.PlainText
                    font.pixelSize: 16
                    font.bold: true
                    color: "#ffffff"
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }

                AppIcon { symbol: "clock"; tint: "#c9d9e8"; visible: parent.width > 520 }
                Label {
                    text: root.formatTime(root.totalSeconds)
                    font.pixelSize: 18
                    font.bold: true
                    color: root.totalSeconds < 300 ? "#ffb6ac" : "#ffffff"
                }

                AppButton {
                    symbol: "notes"
                    id: padButton
                    objectName: "scratchpadToggle"
                    visible: pad.active
                    enabled: root.canAnswer
                    checkable: true
                    text: qsTr("Notes")
                    onClicked: if (checked && pad.item) pad.item.focusEditor()
                }

                AppButton {
                    text: "Finish exam"
                    destructive: true
                    enabled: root.canAnswer
                    onClicked: confirmDialog.open()
                }
            }
        }

        Label { text: mainWindow.technicalStatus; visible: text.length > 0; color: "#92400e"; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        Label { text: "The camera is not sending frames. Check the connection; your answers are saved separately."; visible: mainWindow.cameraNeedsAttention; color: "#92400e"; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        Label { text: "Microphone unavailable. Check the connection and recording permission; contact your teacher if needed."; visible: mainWindow.microphoneNeedsAttention; color: "#92400e"; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        Label { text: mainWindow.uploadStatus; visible: !mainWindow.isExamActive; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        Button { text: "Close client"; visible: root.resultSuccess && !mainWindow.isExamActive; enabled: mainWindow.pendingVideoUploads === 0; onClicked: Qt.quit() }
        Button { text: "Exit with the queue saved on this PC"; visible: root.resultSuccess && !mainWindow.isExamActive && mainWindow.pendingVideoUploads > 0; onClicked: Qt.quit() }
        // Question counter
        RowLayout {
            visible: root.showQuestions
            Layout.fillWidth: true
            spacing: 16
            Label {
                text: qsTr("Question %1 of %2").arg(root.currentIndex + 1).arg(root.questions.length)
                color: "#153550"
                font.pixelSize: 15
                font.bold: true
            }
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: 6
                radius: 3
                color: "#dbe6ef"
                Rectangle {
                    width: root.questions.length ? parent.width * root.answeredCount / root.questions.length : 0
                    height: parent.height
                    radius: 3
                    color: "#08766d"
                }
            }
            Label {
                text: qsTr("%1 answered").arg(root.answeredCount)
                color: "#08766d"
                font.bold: true
                font.pixelSize: 14
            }
        }

        Rectangle {
            Layout.fillWidth: true
            visible: root.showQuestions
            Layout.preferredHeight: Math.min(questionLabel.implicitHeight + 36, root.height * 0.28)
            color: "white"
            radius: 12
            border.color: "#d5e0eb"

            ScrollView {
                id: promptScroll
                anchors.fill: parent
                anchors.margins: 16
                contentWidth: availableWidth
                clip: true
                Label {
                    id: questionLabel
                    width: promptScroll.availableWidth - 12
                    textFormat: Text.PlainText
                    text: root.prompt(root.currentQuestion)
                    font.pixelSize: 18
                    font.weight: Font.DemiBold
                    wrapMode: Text.Wrap
                    color: "#122f4d"
                    onTextChanged: promptScroll.contentItem.contentY = 0
                }
            }
        }

        // Answer options
        Label {
            visible: root.showQuestions && root.listeningQuestion
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            text: qsTr("Use headphones if allowed. Microphone monitoring continues during playback.")
        }

        RowLayout {
            visible: root.showQuestions && (root.multiple || root.listeningQuestion)
            Layout.fillWidth: true
            AppButton {
                symbol: playback === "playing" ? "stop" : "play"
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
            id: optionScroll
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.showQuestions && !root.written && !root.interaction
            clip: true
            contentWidth: availableWidth
            Column {
                width: optionScroll.availableWidth - 12
                spacing: 8
                Repeater {
                    model: root.currentQuestion ? root.currentQuestion.options : []
                    delegate: AnswerCard {
                        required property var modelData
                        readonly property int number: modelData.orderIndex
                        objectName: "answerOption" + number
                        width: parent.width
                        multiple: root.multiple
                        enabled: root.canAnswer
                        text: root.currentQuestion && root.selected(root.conflicts[root.currentQuestion.id], number)
                            ? qsTr("%1 (local draft)").arg(modelData.text) : modelData.text
                        checked: !!root.currentQuestion && root.selected(root.answers[root.currentQuestion.id], number)
                        onClicked: root.choose(number)
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            visible: root.showQuestions || !!root.saveStatus

            AppButton {
                visible: root.showQuestions
                symbol: "back"
                text: qsTr("Back")
                enabled: root.canAnswer && root.currentIndex > 0
                onClicked: root.currentIndex--
            }
            Label {
                text: root.saveStatus
                visible: text.length > 0
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                color: "#405a78"
            }
            Item { Layout.fillWidth: true; visible: !root.saveStatus }
            AppButton {
                symbol: "next"
                text: qsTr("Next")
                visible: root.canAnswer && root.currentIndex < root.questions.length - 1
                highlighted: true
                onClicked: root.currentIndex++
            }
            AppButton {
                symbol: "check"
                text: qsTr("Submit exam")
                visible: root.showQuestions && root.currentIndex >= root.questions.length - 1
                highlighted: true
                enabled: root.canAnswer
                onClicked: confirmDialog.open()
            }
        }
    }

    Dialog {
        id: confirmDialog
        anchors.centerIn: parent
        title: "Finish exam?"
        modal: true
        standardButtons: Dialog.Yes | Dialog.No
        Label {
            text: "Answered " + root.answeredCount +
                  " of " + root.questions.length + " questions.\nContinue?"
            wrapMode: Text.WordWrap
        }
        onAccepted: root.submitExam()
    }

    Dialog {
        id: resultDialog
        anchors.centerIn: parent
        width: 420
        title: "Test results"
        modal: true
        closePolicy: Popup.NoAutoClose
        standardButtons: Dialog.Ok

        ColumnLayout {
            spacing: 15
            anchors.fill: parent

            Label {
                text: qsTr("Summary")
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
                text: "Video evidence upload status will be shown separately after completion."
                font.pixelSize: 12
                color: "#718096"
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
        }

        onAccepted: { if (root.resultSuccess) root.examFinished() }
    }
}
