import QtQuick

QtObject {
    id: session

    required property var media
    required property var exam
    required property var processes
    required property var cameraRecorder
    required property var deskRecorder
    required property var screenRecorder
    readonly property bool withScreen: exam.recordScreen !== false
    readonly property bool withDesk: exam.requireDeskCamera === true
    signal entered()
    signal exited()
    signal failed(string message)

    enum Phase { Idle, Preparing, Running, Stopping, Finished }
    property int phase: ExamSession.Idle
    property bool faulted: false
    readonly property bool active: phase === ExamSession.Running && !faulted

    readonly property RecordingStream camera: RecordingStream {
        name: "camera"
        recorder: session.cameraRecorder
        media: session.media
        exam: session.exam
        onAllocationFailed: session.failAllocation()
        onClosed: function(rotationRequested) {
            session.streamClosed(rotationRequested)
        }
    }
    readonly property RecordingStream desk: RecordingStream {
        name: "desk"
        recorder: session.deskRecorder
        media: session.media
        exam: session.exam
        onAllocationFailed: session.failAllocation()
        onClosed: rotationRequested => session.streamClosed(rotationRequested)
    }
    readonly property RecordingStream screen: RecordingStream {
        name: "screen"
        recorder: session.screenRecorder
        media: session.media
        exam: session.exam
        onAllocationFailed: session.failAllocation()
        onClosed: function(rotationRequested) {
            session.streamClosed(rotationRequested)
        }
    }

    readonly property Timer rotation: Timer {
        interval: 30000
        repeat: true
        running: session.active
        onTriggered: {
            session.camera.rotate()
            if (session.active && session.withScreen) session.screen.rotate()
            if (session.active && session.withDesk) session.desk.rotate()
        }
    }

    readonly property Connections events: Connections {
        target: session.media
        function onRecordingReady(cameraIndex, screenIndex, deskIndex) {
            session.begin(cameraIndex, screenIndex, deskIndex)
        }
    }

    function prepare() {
        if (phase !== ExamSession.Idle) return
        phase = ExamSession.Preparing
        media.prepareRecording(withDesk)
    }

    function begin(cameraIndex, screenIndex, deskIndex) {
        if (phase !== ExamSession.Preparing) return
        if (exam.durationSeconds <= 0) {
            phase = ExamSession.Idle
            return
        }
        if (withDesk && (!deskIndex || deskIndex < 1)) {
            phase = ExamSession.Idle
            failed(qsTr("Could not prepare desk recording. Contact your instructor."))
            return
        }
        processes.runFullScan()
        if (!exam.setKeyBlock(true)) {
            phase = ExamSession.Idle
            return
        }
        camera.reset(cameraIndex)
        if (withScreen) screen.reset(screenIndex)
        if (withDesk) desk.reset(deskIndex)
        media.startContinuousProctoring(Math.floor(exam.elapsedSeconds()))
        phase = ExamSession.Running
        if (faulted) return
        const cameraStarted = camera.openNext()
        if (faulted) return
        if (!cameraStarted || (withScreen && !screen.openNext()) || (withDesk && !faulted && !desk.openNext())) {
            failed("Recording failed: check free disk space and write permissions.")
            stop()
            return
        }
        if (!faulted) entered()
    }

    function failAllocation() {
        failed(qsTr("Recording stopped. Check disk space and permissions. Contact your teacher before continuing."))
        stop()
    }

    function streamClosed(rotationRequested) {
        if (active && !rotationRequested)
            recordingError(qsTr("Recording stopped unexpectedly. Contact your teacher."))
        finalizeIfDrained()
    }

    function recordingError(message) {
        if (!active) return
        camera.rotating = false
        screen.rotating = false
        desk.rotating = false
        faulted = true
        failed(message)
        Qt.callLater(session.stop)
    }

    function stop() {
        if (phase === ExamSession.Preparing) {
            phase = ExamSession.Idle
            return
        }
        if (phase !== ExamSession.Running) return
        // Deactivating the screen source can synchronously stop its recorder.
        camera.rotating = false
        screen.rotating = false
        desk.rotating = false
        phase = ExamSession.Stopping
        exam.setKeyBlock(false)
        media.stopContinuousProctoring()
        camera.stop()
        if (withScreen) screen.stop()
        if (withDesk) desk.stop()
        finalizeIfDrained()
        exited()
    }

    function finalizeIfDrained() {
        if (phase !== ExamSession.Stopping || !camera.drained || !screen.drained || !desk.drained) return
        phase = ExamSession.Finished
        media.finalizeEvidence(camera.lastIndex, withScreen ? screen.lastIndex : 0, withDesk ? desk.lastIndex : -1)
    }
}
