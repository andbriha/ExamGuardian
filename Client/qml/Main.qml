import QtQuick
import QtQuick.Controls
import QtQuick.Window

ApplicationWindow {
    id: mainWindow
    visible: true
    width: 1024
    height: 768
    visibility: Window.Windowed
    title: "ExamGuardian"
    function bypass(control) { return typeof DevVM !== "undefined" && DevVM.active.indexOf(control)>=0 }
    onActiveChanged: { if (isExamActive && session.plan.checkEnvironment !== false && !active && !bypass("focusEnforcement")) ExamVM.reportFocusLoss() }

    readonly property bool finishingRecordings: session.phase === ExamSession.Stopping || session.phase === ExamSession.Pausing
    property int pendingVideoUploads: 0
    property bool exitConfirmed: false
    property var gazeModel: null
    function closeAfterExam() {
        if (finishingRecordings) return
        exitConfirmed = true
        Qt.quit()
    }

    onClosing: function(event) {
        if (finishingRecordings) {
            event.accepted = false
            return
        }
        if (!exitConfirmed && stackView.currentItem?.resultSuccess === true && pendingVideoUploads > 0) {
            event.accepted = false
            stackView.currentItem.showDelivery()
        }
    }
    property string uploadStatus: ""
    readonly property bool deskCameraLive: capture?.deskReady === true
    readonly property var policy: ExamVM.selectedExam.proctoring || ({})
    readonly property bool checksEnvironment: policy.checkEnvironment !== false
    readonly property bool hasRecordings: session.withMedia
    property bool inputLocked: false
    function prepareInput() {
        if (policy.lockdown !== false && !inputLocked) {
            if (!ExamVM.setKeyBlock(true)) {
                lockFailure.open()
                return false
            }
            inputLocked = true
        }
        return true
    }
    function releaseLock() {
        if (inputLocked) ExamVM.setKeyBlock(false)
        inputLocked = false
    }
    Dialog {
        id: lockFailure
        anchors.centerIn: parent
        title: qsTr("Device check incomplete")
        modal: true
        standardButtons: Dialog.Ok
        Label { text: qsTr("Keyboard restrictions could not start. Check device permissions.") }
        onAccepted: mainWindow.returnToCatalog(false)
        onRejected: mainWindow.returnToCatalog(false)
    }
    readonly property bool isExamActive: session.active
    property string technicalStatus: ""
    property bool cameraNeedsAttention: false
    property bool microphoneNeedsAttention: false
    Timer { id: microphoneHelpDelay; interval: 10000; onTriggered: mainWindow.microphoneNeedsAttention = mainWindow.isExamActive }
    Timer { id: cameraHelpDelay; interval: 10000; onTriggered: mainWindow.cameraNeedsAttention = mainWindow.isExamActive }
    Connections {
        target: MediaVM
        function onCameraAvailabilityChanged(available) {
            if (available || !mainWindow.isExamActive || !session.analyzeCamera) { cameraHelpDelay.stop(); mainWindow.cameraNeedsAttention = false }
            else if (!cameraHelpDelay.running && !mainWindow.cameraNeedsAttention) cameraHelpDelay.start()
        }
        function onMicrophoneAvailabilityChanged(available) {
            if (available || !mainWindow.isExamActive || !session.analyzeAudio) { microphoneHelpDelay.stop(); mainWindow.microphoneNeedsAttention = false }
            else if (!microphoneHelpDelay.running && !mainWindow.microphoneNeedsAttention) microphoneHelpDelay.start()
        }
        function onEvidenceFinalized(status) { uploadStatus = status === "Delivered" ? "Recording delivery confirmed. The teacher will provide the verdict." : "Evidence partially delivered. Teacher review is required." }
        function onPendingUploadsChanged(count) { pendingVideoUploads = count; uploadStatus = count === 0 ? "The video upload queue is empty" : "Queued evidence items: " + count }
        function onVideoUploadFailed(message) { uploadStatus = message }
    }

    // Create recorders only after the student accepts the selected requirements.
    readonly property var capture: captureLoader.item
    property string faceDeviceId: ""
    property string deskDeviceId: ""
    Loader {
        id: captureLoader
        active: false
        sourceComponent: ExamCapture {
            targetScreen: mainWindow.screen
            faceId: mainWindow.faceDeviceId
            deskId: mainWindow.deskDeviceId
            recording: session.active && session.withMedia
            useMic: session.withMicrophone && (session.active || mainWindow.finishingRecordings)
            recordScreen: session.withScreen
            onStreamError: function(streamName, message) { session.handleStreamError(streamName, message) }
            onStreamReady: function(streamName) { session.retryStream(streamName) }
        }
    }

    EnvironmentMonitor {
        id: environment
        processes: ProcessVM
        exam: ExamVM
        running: session.active && session.plan.checkEnvironment !== false
        onRunningChanged: ProcessVM.watchDisplays(running)
    }

    ExamSession {
        id: session
        media: MediaVM
        exam: ExamVM
        cameraRecorder: capture?.cameraRecorder ?? null
        deskRecorder: capture?.deskRecorder ?? null
        screenRecorder: capture?.screenRecorder ?? null
        onFailed: function(message) { mainWindow.technicalStatus = message }
        inputPrepared: mainWindow.inputLocked
        onEntered: if (session.lockdown) mainWindow.lockWindow()
        onExited: mainWindow.restoreWindow()
    }

    function enterExamMode() {
        session.prepare()
    }
    function pauseAtDeadline() {
        session.pauseAtDeadline()
        capture?.stopPreview()
    }
    function resumeAfterExtension() {
        if (session.withCamera) capture.resumePreview()
        session.resumeAfterExtension()
    }
    function exitExamMode() {
        session.stop()
        mainWindow.releaseLock()
        capture?.stopPreview()
    }

    function lockWindow() {
        if (!bypass("focusEnforcement")) {
            mainWindow.flags = Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
            mainWindow.showFullScreen()
        }
    }

    function restoreWindow() {
        inputLocked = false
        technicalStatus = ""
        cameraHelpDelay.stop()
        cameraNeedsAttention = false
        microphoneHelpDelay.stop()
        microphoneNeedsAttention = false
        capture?.stopPreview()
        mainWindow.flags = Qt.Window
        mainWindow.showNormal()
        mainWindow.width = 1024
        mainWindow.height = 768
    }

    function resetEntry() {
        releaseLock()
        gazeModel = null
        MediaVM.cancelManualCheckIn()
        capture?.stopPreview()
        mainWindow.flags = Qt.Window
        mainWindow.showNormal()
        MediaVM.setVideoSink(null)
        stackView.resetToCatalog()
        captureLoader.active = false
        ExamVM.setAdmissionToken("")
    }
    function restartEntry(page) {
        resetEntry()
        stackView.push(page, StackView.Immediate)
    }
    function returnToCatalog(changed = true) {
        resetEntry()
        mainWindow.uploadStatus = ""
        mainWindow.faceDeviceId = mainWindow.deskDeviceId = ""
        ExamVM.selectExam(0)
        ExamVM.loadAvailableExams()
        if (changed) rulesChanged.open()
    }
    Connections {
        target: ExamVM
        function onExamUpdated() { mainWindow.returnToCatalog() }
        function onExamLoadFailed(message) { if (!session.active) mainWindow.releaseLock() }
    }
    Connections { target: MediaVM; function onExamUpdated() { mainWindow.returnToCatalog() } }
    Dialog {
        id: rulesChanged
        anchors.centerIn: parent
        modal: true
        title: qsTr("Exam updated")
        standardButtons: Dialog.Ok
        Label { text: qsTr("Select the exam again to review the updated rules and schedule.") }
    }
    ExamEntryStack {
        id: stackView
        anchors.fill: parent
        processes: ProcessVM
        checksEnvironment: mainWindow.checksEnvironment
        onBlocked: mainWindow.restartEntry(processCheckComponent)
        onReady: function(retry) {
            if (!mainWindow.prepareInput()) return
            ExamVM.setDeskCameraReady(mainWindow.deskCameraLive)
            if (retry) ExamVM.loadExam()
            else stackView.push(examComponent)
        }
        initialItem: LoginScreen {
            onLoginSuccess: stackView.openCatalog(examSelectionComponent)
        }
    }

    Component {
        id: examSelectionComponent
        ExamSelectionScreen {
            onExamSelected: function(faceId, deskId) {
                mainWindow.faceDeviceId = faceId
                mainWindow.deskDeviceId = deskId
                ProcessVM.setCameraChecks(mainWindow.policy.faceCamera !== "Off", deskId)
                ProcessVM.setTeacherOverrides(ExamVM.environmentOverrides)
                stackView.push(mainWindow.checksEnvironment ? processCheckComponent : agreementComponent)
            }
        }
    }
    Component {
        id: processCheckComponent
        ProcessCheckScreen {
            onProceedToExam: function(detectedApps) {
                stackView.push(agreementComponent)
            }
        }
    }

    Component {
        id: agreementComponent
        AgreementScreen {
            onAccepted: function(policyVersion) {
                ExamVM.acceptConsent(policyVersion)
                captureLoader.active = mainWindow.policy.faceCamera !== "Off" || mainWindow.policy.recordScreen === true
                if (mainWindow.policy.faceCamera === "Off") stackView.push(accountWaiting)
                else stackView.push(mediaCheckComponent)
            }
        }
    }

    Component {
        id: accountWaiting
        Page {
            id: waitingPage
            property real remaining: Math.max(0, Date.parse(ExamVM.selectedExam.scheduledStartTime) - ExamVM.catalogTimeMs())
            Label {
                anchors.centerIn: parent
                text: waitingPage.remaining > 0 ? qsTr("Exam opens in %1 seconds").arg(Math.ceil(waitingPage.remaining / 1000)) : qsTr("Opening exam…")
            }
            Button {
                anchors { horizontalCenter: parent.horizontalCenter; top: parent.verticalCenter; topMargin: 36 }
                text: qsTr("Back to exams")
                onClicked: mainWindow.returnToCatalog(false)
            }
            Timer {
                interval: 500
                running: waitingPage.StackView.status === StackView.Active
                repeat: true
                onTriggered: {
                    waitingPage.remaining = Math.max(0, Date.parse(ExamVM.selectedExam.scheduledStartTime) - ExamVM.catalogTimeMs())
                    if (waitingPage.remaining <= 0) { stop(); stackView.requestStart() }
                }
            }
        }
    }
    Component {
        id: mediaCheckComponent
        MediaCheckScreen {
            preview: capture
            onMediaCheckPassed: {
                if (mainWindow.checksEnvironment)
                    progressHint = qsTr("Checking your device before starting…")
                stackView.requestStart()
            }
        }
    }

    Component {
        id: examComponent
        ExamScreen {
            onRepeatEntry: mainWindow.restartEntry(agreementComponent)
            onReconnectRequested: {
                // Once admitted, retry only the questions. A new start still needs a fresh scan.
                if (ExamVM.retryingQuestions()) {
                    if (mainWindow.prepareInput()) ExamVM.loadExam()
                } else stackView.requestStart(true)
            }
            onExamFinished: mainWindow.closeAfterExam()
            onReturnToExams: mainWindow.returnToCatalog(false)
        }
    }

}
