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
    onActiveChanged: { if (isExamActive && !active && !bypass("focusEnforcement")) ExamVM.reportFocusLoss() }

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
    readonly property bool deskCameraLive: capture.deskReady
    property int obscuredSamples: 0
    property int missingDeskContext: 0
    property bool sawWorkArea: false
    property string deskWarning: ""
    Timer {
        interval: 3100
        repeat: true
        running: capture.recording && capture.deskReady && !!capture.deskId
        onRunningChanged: {
            MediaVM.resetDeskSample()
            mainWindow.missingDeskContext = 0
            mainWindow.sawWorkArea = false
            mainWindow.obscuredSamples = 0
            mainWindow.deskWarning = ""
        }
        onTriggered: MediaVM.sampleDesk(capture.deskSink, false)
    }
    Connections {
        target: MediaVM
        enabled: capture.recording && capture.deskReady && !!capture.deskId
        function onDeskAnalyzed(sample) {
            if (!sample.light) return
            if (sample.blocked) {
                mainWindow.missingDeskContext = 0
                mainWindow.obscuredSamples++
                if (mainWindow.obscuredSamples >= 3)
                    mainWindow.deskWarning = qsTr("Desk view may be obstructed. Check the lens and lighting.")
            } else {
                mainWindow.obscuredSamples = 0
                // Only warn about lost context after a positive reference.
                // A skipped hand check is unknown, never a missing hand.
                if (sample.paper === "visible" && sample.hands > 0)
                    mainWindow.sawWorkArea = true
                if (mainWindow.sawWorkArea && sample.paper !== "visible" && sample.hands === 0)
                    mainWindow.missingDeskContext++
                else
                    mainWindow.missingDeskContext = 0
                mainWindow.deskWarning = mainWindow.missingDeskContext >= 5
                    ? qsTr("Page and hands are no longer clear. Check the desk camera position.") : ""
            }
        }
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
            if (available || !mainWindow.isExamActive) { cameraHelpDelay.stop(); mainWindow.cameraNeedsAttention = false }
            else if (!cameraHelpDelay.running && !mainWindow.cameraNeedsAttention) cameraHelpDelay.start()
        }
        function onMicrophoneAvailabilityChanged(available) {
            if (available) { microphoneHelpDelay.stop(); mainWindow.microphoneNeedsAttention = false }
            else if (!microphoneHelpDelay.running && !mainWindow.microphoneNeedsAttention) microphoneHelpDelay.start()
        }
        function onEvidenceFinalized(status) { uploadStatus = status === "Delivered" ? "Recording delivery confirmed. The teacher will provide the verdict." : "Evidence partially delivered. Teacher review is required." }
        function onPendingUploadsChanged(count) { pendingVideoUploads = count; uploadStatus = count === 0 ? "The video upload queue is empty" : "Queued evidence items: " + count }
        function onVideoUploadFailed(message) { uploadStatus = message }
    }

    ExamCapture {
        id: capture
        targetScreen: mainWindow.screen
        recording: session.active
        recordScreen: session.withScreen
        onStreamError: function(streamName, message) { session.handleStreamError(streamName, message) }
        onStreamReady: function(streamName) { session.retryStream(streamName) }
    }

    readonly property string environmentPause: environment.pauseReason
    readonly property string environmentAdvice: environment.advice
    EnvironmentMonitor {
        id: environment
        processes: ProcessVM
        exam: ExamVM
        running: session.active
    }

    ExamSession {
        id: session
        media: MediaVM
        exam: ExamVM
        cameraRecorder: capture.cameraRecorder
        deskRecorder: capture.deskRecorder
        screenRecorder: capture.screenRecorder
        onFailed: function(message) { mainWindow.technicalStatus = message }
        onEntered: mainWindow.lockWindow()
        onExited: mainWindow.restoreWindow()
    }

    function enterExamMode() {
        session.prepare()
    }
    function pauseAtDeadline() {
        session.pauseAtDeadline()
        capture.stopPreview()
    }
    function resumeAfterExtension() {
        capture.resumePreview()
        session.resumeAfterExtension()
    }
    function exitExamMode() { session.stop() }

    function lockWindow() {
        if (!bypass("focusEnforcement")) {
            mainWindow.flags = Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
            mainWindow.showFullScreen()
        }
    }

    function restoreWindow() {
        cameraHelpDelay.stop()
        cameraNeedsAttention = false
        microphoneHelpDelay.stop()
        microphoneNeedsAttention = false
        capture.stopPreview()
        mainWindow.flags = Qt.Window
        mainWindow.showNormal()
        mainWindow.width = 1024
        mainWindow.height = 768
    }

    function returnToCatalog() {
        MediaVM.cancelManualCheckIn()
        capture.stopPreview()
        mainWindow.flags = Qt.Window
        mainWindow.showNormal()
        ExamVM.selectExam(0)
        if (stackView.depth >= 2)
            stackView.pop(stackView.get(1))
        ExamVM.loadAvailableExams()
        rulesChanged.open()
    }
    Connections { target: ExamVM; function onExamUpdated() { mainWindow.returnToCatalog() } }
    Connections { target: MediaVM; function onExamUpdated() { mainWindow.returnToCatalog() } }
    Dialog {
        id: rulesChanged
        anchors.centerIn: parent
        modal: true
        title: qsTr("Exam updated")
        standardButtons: Dialog.Ok
        Label { text: qsTr("Select the exam again to review the updated rules and schedule.") }
    }
    StackView {
        id: stackView
        anchors.fill: parent
        initialItem: LoginScreen {
            onLoginSuccess: stackView.push(examSelectionComponent)
        }
    }

    Component {
        id: examSelectionComponent
        ExamSelectionScreen {
            onExamSelected: function(faceId, deskId) {
                capture.faceId = faceId
                capture.deskId = deskId
                ProcessVM.setDeskCamera(deskId)
                stackView.push(processCheckComponent)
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
                stackView.push(mediaCheckComponent)
            }
        }
    }

    Component {
        id: mediaCheckComponent
        MediaCheckScreen {
            id: verification
            preview: capture
            property bool finalCheck: false
            onMediaCheckPassed: {
                finalCheck = true
                progressHint = qsTr("Checking your device before starting…")
                ProcessVM.runFullScan()
            }
            Connections {
                target: ProcessVM
                function onScanCompleted() {
                    if (!verification.finalCheck) return
                    verification.finalCheck = false
                    if (verification.StackView.status !== StackView.Active) return
                    if (!ProcessVM.isEnvironmentSafe) { stackView.push(processCheckComponent); return }
                    ExamVM.setDeskCameraReady(capture.deskReady)
                    stackView.push(examComponent)
                }
            }
        }
    }

    Component {
        id: examComponent
        ExamScreen { onExamFinished: mainWindow.closeAfterExam() }
    }

}
