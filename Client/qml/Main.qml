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

    property int pendingVideoUploads: 0
    property string uploadStatus: ""
    readonly property bool deskCameraLive: capture.deskReady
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
        onFailed: function(message) { session.recordingError(message) }
    }

    EnvironmentMonitor {
        processes: ProcessVM
        exam: ExamVM
        running: session.active
    }

    ExamSession {
        id: session
        media: MediaVM
        exam: ExamVM
        processes: ProcessVM
        cameraRecorder: capture.cameraRecorder
        deskRecorder: capture.deskRecorder
        screenRecorder: capture.screenRecorder
        onFailed: function(message) { mainWindow.technicalStatus = message }
        onEntered: mainWindow.lockWindow()
        onExited: mainWindow.restoreWindow()
    }

    function enterExamMode() {
        if (ExamVM.requireDeskCamera && !capture.deskReady) {
            mainWindow.technicalStatus = qsTr("Desk camera disconnected. Contact your instructor.")
            return
        }
        session.prepare()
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
        AgreementScreen { onAccepted: stackView.push(mediaCheckComponent) }
    }

    Component {
        id: mediaCheckComponent
        MediaCheckScreen {
            preview: capture
            onMediaCheckPassed: {
                ExamVM.setDeskCameraReady(capture.deskReady)
                ProcessVM.runFullScan()
                if (ProcessVM.virtualizationBlocked) { stackView.push(processCheckComponent); return }
                stackView.push(examComponent)
            }
        }
    }

    Component {
        id: examComponent
        ExamScreen { onExamFinished: mainWindow.exitExamMode() }
    }

}
