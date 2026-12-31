import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Controls.Basic as Basic

Page {
    id: page
    signal examSelected(string faceId, string deskId)
    readonly property bool missingRequiredPhoto: chosenExam?.hasReferencePhoto === false
        && chosenExam.proctoring?.checkIn === "VerifiedProfile" && chosenExam.proctoring?.manualFallback === false
    readonly property bool needsDesk: chosenExam?.requireDeskCamera === true
    property string errorText: ""
    property bool loaded: false
    property int chosenId: 0
    property double nowMs: ExamVM.catalogTimeMs()
    property string updatedAt: ""
    property var chosenExam: {
        for (let exam of ExamVM.availableExams) if (exam.id === chosenId) return exam
        return null
    }
    function startMs(exam) { return Date.parse(exam.scheduledStartTime) }
    function endMs(exam) {
        return Date.parse(exam.activeDeadlineUtc || exam.entryClosesUtc || exam.scheduledEndTime)
    }
    function scheduleText(exam) {
        if (exam.activeDeadlineUtc)
            return qsTr("Attempt in progress · Your deadline is %1").arg(dateText(exam.activeDeadlineUtc))
        if (exam.entryWindowMinutes > 0)
            return qsTr("Start at %1 or later, before %2 · Full %3 min once started")
                .arg(dateText(exam.scheduledStartTime)).arg(dateText(exam.entryClosesUtc)).arg(exam.durationMinutes)
        return dateText(exam.scheduledStartTime) + "  –  " + dateText(exam.scheduledEndTime)
    }
    function nextStep(exam) {
        if (!exam) return qsTr("Select an exam from the list.")
        if (missingRequiredPhoto) return qsTr("A profile photo is required. Ask your examiner to add one before you start.")
        if (!canStart(exam)) return qsTr("Entry is closed. Check the waiting room time, exam schedule and connection.")
        if (exam.activeDeadlineUtc) return qsTr("Your original deadline still applies. A restart requires examiner approval.")
        if (exam.proctoring?.checkEnvironment === false) return qsTr("Next, review the exam rules and permitted devices.")
        return exam.entryWindowMinutes > 0
            ? qsTr("Complete system checks and start before the entry window closes.")
            : qsTr("Next: system checks. Joining late does not extend the exam time.")
    }
    function lobbyMs(exam) { return startMs(exam) - (exam.lobbyMinutes || 0) * 60000 }
    function canStart(exam) { return !!exam && nowMs >= lobbyMs(exam) && nowMs < endMs(exam) && !errorText }
    function dateText(value) { return Qt.formatDateTime(new Date(value), "dd.MM.yyyy HH:mm t") }
    function statusText(exam) {
        if (nowMs < startMs(exam)) {
            if (nowMs >= lobbyMs(exam)) return qsTr("Waiting room open")
            let minutes = Math.ceil((startMs(exam) - nowMs) / 60000)
            return minutes > 60 ? "Scheduled" : "Starts in " + minutes + " min."
        }
        if (nowMs >= endMs(exam)) return qsTr("Entry closed")
        return exam.activeDeadlineUtc ? qsTr("Resume attempt") : qsTr("Ready to start")
    }
    Component.onCompleted: ExamVM.loadAvailableExams()
    Timer { interval: 5000; repeat: true; running: page.visible; onTriggered: ExamVM.loadAvailableExams() }
    Timer { interval: 1000; repeat: true; running: page.visible; onTriggered: page.nowMs = ExamVM.catalogTimeMs() }
    Connections {
        target: ExamVM
        function onCatalogLoaded() {
            page.loaded = true
            page.errorText = ""
            page.nowMs = ExamVM.catalogTimeMs()
            page.updatedAt = Qt.formatTime(new Date(), "HH:mm:ss")
            if (!page.chosenExam) page.chosenId = 0
        }
        function onCatalogLoadFailed(message) { page.errorText = message }
    }
    CameraCheckDialog {
        id: cameraCheck
        isBlocked: name => page.chosenExam?.proctoring?.checkEnvironment !== false && MediaVM.isVirtualCamera(name) && ((page.chosenExam?.environmentOverrides || []).indexOf("camera") < 0)
    }
    SetupCheckDialog {
        id: setupCheck
        objectName: "setupCheckDialog"
        checkCamera: page.chosenExam?.proctoring?.faceCamera !== "Off"
        checkMic: page.chosenExam?.proctoring?.microphone !== "Off"
        checkEnvironment: page.chosenExam?.proctoring?.checkEnvironment !== false
        checkScreen: page.chosenExam ? page.chosenExam.recordScreen === true : true
        needsDesk: page.needsDesk
        deskReady: cameraCheck.checkedDeskId !== ""
        onCheckPair: cameraCheck.open()
        environmentOverrides: page.chosenExam?.environmentOverrides || []
        isBlocked: name => page.chosenExam?.proctoring?.checkEnvironment !== false && MediaVM.isVirtualCamera(name) && ((page.chosenExam?.environmentOverrides || []).indexOf("camera") < 0)
    }
    background: Rectangle { color: "#f3f6fa" }
    ColumnLayout {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.margins: 28
        width: Math.min(page.width - 48, 1024)
        spacing: 14
        StageHeading { step: 1; title: qsTr("Your exams"); symbol: "book" }
        Label { text: "Scheduled and available exams for your group. Times are shown in this device’s time zone."; wrapMode: Text.WordWrap; Layout.fillWidth: true; color: "#475569" }
        RowLayout {
            Layout.fillWidth: true
            Label { text: ExamVM.catalogLoading ? "Refreshing…" : "Auto-refresh every 5 seconds" + (page.updatedAt ? " · Updated " + page.updatedAt : ""); color: "#64748b"; Layout.fillWidth: true; wrapMode: Text.WordWrap }
            AppButton { objectName: "setupCheckBtn"; symbol: "shield"; text: qsTr("Check my setup"); onClicked: setupCheck.open() }
            AppButton { visible: !page.chosenExam || page.needsDesk; symbol: "camera"; text: qsTr("Check two cameras"); onClicked: cameraCheck.open() }
            AppButton { symbol: "refresh"; text: "Refresh"; enabled: !ExamVM.catalogLoading; onClicked: ExamVM.loadAvailableExams() }
        }
        Label { text: page.errorText; visible: text.length > 0; color: "#b91c1c"; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        Label { visible: page.loaded && !exams.count; text: "You have no upcoming or available exams assigned yet. New exams will appear automatically. If you expect an exam, confirm your group with your teacher."; wrapMode: Text.WordWrap; Layout.fillWidth: true }
        ListView {
            id: exams
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 12
            model: ExamVM.availableExams
            ScrollBar.vertical: ScrollBar {}
            delegate: Basic.ItemDelegate {
                id: card
                required property var modelData
                readonly property bool selected: page.chosenId === modelData.id
                Accessible.name: modelData.title + ", " + page.statusText(modelData)
                width: ListView.view.width - 14
                implicitHeight: details.implicitHeight + 32
                padding: 16
                onClicked: page.chosenId = modelData.id
                background: Rectangle {
                    radius: 14
                    color: card.selected ? "#f0fbf8" : "white"
                    border.width: card.selected || card.visualFocus ? 2 : 1
                    border.color: card.visualFocus ? "#2587d4" : card.selected ? "#08766d"
                                : card.hovered ? "#8ca8bf" : "#dce4ed"
                }
                contentItem: ColumnLayout {
                    id: details
                    spacing: 8
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        AppIcon { symbol: card.selected ? "check" : "notes"; size: 22 }
                        Label {
                            text: card.modelData.title
                            textFormat: Text.PlainText
                            font.pixelSize: 19
                            font.bold: true
                            color: "#122f4d"
                            wrapMode: Text.Wrap
                            Layout.fillWidth: true
                        }
                        Label {
                            readonly property bool available: page.canStart(card.modelData)
                            text: page.statusText(card.modelData)
                            color: available ? "#056555" : "#405a78"
                            background: Rectangle { radius: 12; color: parent.available ? "#cef3e6" : "#e6edf6" }
                            padding: 7
                            font.pixelSize: 13
                            font.bold: true
                        }
                    }
                    Label {
                        text: page.scheduleText(card.modelData)
                              + (!card.modelData.activeDeadlineUtc && card.modelData.lobbyMinutes ? qsTr(" · Waiting room from %1").arg(page.dateText(page.lobbyMs(card.modelData))) : "")
                        wrapMode: Text.Wrap
                        Layout.fillWidth: true
                        color: "#304b66"
                        font.pixelSize: 14
                    }
                    RowLayout {
                        AppIcon { symbol: "clock"; size: 16; tint: "#526b83" }
                        Label {
                            text: qsTr("%1 min    ·    Passing score %2/100").arg(card.modelData.durationMinutes).arg(card.modelData.passingScore)
                            color: "#526b83"
                            font.pixelSize: 14
                        }
                    }
                    Label {
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        color: "#526b83"
                        readonly property var plan: card.modelData.proctoring || ({})
                        text: (plan.profile || "Verified") + " · "
                              + (plan.faceCamera === "Off" ? "No webcam" : "Webcam")
                              + (plan.microphone === "Off" ? " · No microphone" : " · Microphone")
                              + (plan.checkIn === "AccountOnly" ? " · No profile photo" : plan.checkIn === "ManualOnly" ? " · Examiner check-in" : " · Identity check")
                              + " · " + (card.modelData.recordScreen === false ? "Screen recording off" : "Screen recording on")
                              + (card.modelData.recordQuestionActivity ? "   ·   Question activity logged" : "")
                              + (card.modelData.estimateGaze ? "   ·   Optional gaze calibration" : "")
                    }
                    Label {
                        visible: card.modelData.requireDeskCamera === true
                        text: qsTr("Two cameras required. Check your face and desk views before starting.")
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                        color: "#92400e"
                    }
                    Label {
                        visible: card.modelData.allowDigitalScratchpad === true
                        text: qsTr("Built-in text scratchpad available. Notes are temporary and visible if screen recording is enabled.")
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                        color: "#036362"
                    }
                    Label { visible: !!card.modelData.description; text: card.modelData.description || ""; textFormat: Text.PlainText; wrapMode: Text.Wrap; Layout.fillWidth: true; color: "#475569" }
                }
            }
        }
        Label {
            visible: !!page.chosenExam && page.chosenExam?.proctoring?.faceCamera !== "Off"
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: "#233f59"
            text: page.chosenExam?.correctiveGlassesAllowed === true
                ? qsTr("Corrective glasses approved. No smart glasses. Remove or cover mirrors.")
                : qsTr("No glasses. Ask your examiner in advance if you need corrective glasses. Remove or cover mirrors.")
        }
        Label {
            visible: page.needsDesk
            text: cameraCheck.checkedDeskId ? qsTr("Face and desk cameras selected.") : qsTr("Open Check two cameras and confirm both live views to continue.")
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        Label { text: page.nextStep(page.chosenExam); wrapMode: Text.WordWrap; Layout.fillWidth: true; color: "#475569" }
        AppButton {
            Layout.alignment: Qt.AlignRight
            symbol: "next"
            text: page.chosenExam?.proctoring?.checkEnvironment === false ? qsTr("Review exam rules") : qsTr("Continue to system checks")
            enabled: !page.missingRequiredPhoto && page.canStart(page.chosenExam) && (!page.needsDesk || !!cameraCheck.checkedDeskId)
            highlighted: true
            onClicked: { ExamVM.selectExam(page.chosenId); MediaVM.setExamId(page.chosenId); page.examSelected(page.needsDesk ? cameraCheck.checkedFaceId : "", page.needsDesk ? cameraCheck.checkedDeskId : "") }
        }
    }
}
