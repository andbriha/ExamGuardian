import QtQuick

QtObject {
    id: session

    required property var media
    required property var exam
    required property var cameraRecorder
    required property var deskRecorder
    required property var screenRecorder
    readonly property var plan: exam.capturePlan || ({})
    readonly property bool withCamera: plan.faceCamera !== "Off"
    readonly property bool withMicrophone: plan.microphone !== "Off"
    readonly property bool analyzeCamera: withCamera && plan.faceCamera !== "RecordOnly"
    readonly property bool analyzeAudio: plan.microphone === undefined || plan.microphone === "RecordAndFlagSpeech"
    readonly property bool withMedia: withCamera || withScreen || withDesk
    property bool inputPrepared: false
    readonly property bool lockdown: plan.lockdown !== false
    readonly property bool withScreen: exam.recordScreen !== false
    readonly property bool withDesk: exam.requireDeskCamera === true
    signal entered()
    signal exited()
    signal failed(string message)

    enum Phase { Idle, Preparing, Running, Pausing, Paused, Stopping, Finished }
    property int phase: ExamSession.Idle
    property bool faulted: false
    readonly property bool active: phase === ExamSession.Running && !faulted
    readonly property bool recordingDegraded: (withCamera && camera.degraded) || (withScreen && screen.degraded) || (withDesk && desk.degraded)

    readonly property RecordingStream camera: RecordingStream {
        name: "camera"
        recorder: session.cameraRecorder
        media: session.media
        exam: session.exam
        onAllocationFailed: markDegraded(qsTr("Low disk space or storage error"))
        onFaulted: function(reason) { session.handleStreamFault(name, reason) }
        onRecovered: session.handleStreamRecovered(name)
        onClosed: function(rotationRequested, wasFault) {
            session.streamClosed(name, rotationRequested, wasFault)
        }
    }
    readonly property RecordingStream desk: RecordingStream {
        name: "desk"
        recorder: session.deskRecorder
        media: session.media
        exam: session.exam
        onAllocationFailed: markDegraded(qsTr("Low disk space or storage error"))
        onFaulted: function(reason) { session.handleStreamFault(name, reason) }
        onRecovered: session.handleStreamRecovered(name)
        onClosed: function(rotationRequested, wasFault) {
            session.streamClosed(name, rotationRequested, wasFault)
        }
    }
    readonly property RecordingStream screen: RecordingStream {
        name: "screen"
        recorder: session.screenRecorder
        media: session.media
        exam: session.exam
        onAllocationFailed: markDegraded(qsTr("Low disk space or storage error"))
        onFaulted: function(reason) { session.handleStreamFault(name, reason) }
        onRecovered: session.handleStreamRecovered(name)
        onClosed: function(rotationRequested, wasFault) {
            session.streamClosed(name, rotationRequested, wasFault)
        }
    }

    readonly property Timer rotation: Timer {
        interval: 30000
        repeat: true
        running: session.active && session.withMedia
        onTriggered: {
            if (session.withCamera) session.camera.rotate()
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

    function streamFor(streamName) {
        if (streamName === "camera") return withCamera ? camera : null
        if (streamName === "screen") return withScreen ? screen : null
        if (streamName === "desk") return withDesk ? desk : null
        return null
    }

    function streamLabel(streamName) {
        if (streamName === "camera") return qsTr("Camera")
        if (streamName === "screen") return qsTr("Screen")
        if (streamName === "desk") return qsTr("Desk camera")
        return streamName
    }

    function prepare() {
        if (phase !== ExamSession.Idle && phase !== ExamSession.Finished) return
        phase = ExamSession.Preparing
        if (withMedia) media.prepareRecording(withDesk, withCamera, withScreen)
        else begin(0, 0, 0)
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
        if (lockdown && !inputPrepared && !exam.setKeyBlock(true)) {
            phase = ExamSession.Idle
            return
        }
        if (withCamera) {
            camera.reset(cameraIndex)
            camera.activeStream = true
        }
        if (withScreen) {
            screen.reset(screenIndex)
            screen.activeStream = true
        }
        if (withDesk) {
            desk.reset(deskIndex)
            desk.activeStream = true
        }
        if (analyzeCamera || analyzeAudio)
            media.startContinuousProctoring(Math.floor(exam.elapsedSeconds()), analyzeCamera, analyzeAudio)
        phase = ExamSession.Running
        const startError = qsTr("Recording could not start. Check disk space and device permissions.")
        if (withCamera && !camera.openNext()) camera.markDegraded(startError)
        if (withScreen && !screen.openNext()) screen.markDegraded(startError)
        if (withDesk && !desk.openNext()) desk.markDegraded(startError)
        entered()
    }

    function handleStreamFault(streamName, reason) {
        failed(qsTr("%1 recording interrupted (%2). Retrying automatically — your exam continues and this gap is logged for your teacher.")
               .arg(streamLabel(streamName)).arg(reason))
        if (typeof exam.reportEnvironmentObservation === "function")
            exam.reportEnvironmentObservation("recording_gap", streamName + ": " + reason)
    }

    function handleStreamRecovered(streamName) {
        if (typeof exam.reportEnvironmentObservation === "function")
            exam.reportEnvironmentObservation("recording_resumed", streamName)
        if (!recordingDegraded)
            failed("")
    }

    function streamClosed(streamName, rotationRequested, wasFault) {
        if (active && !rotationRequested && !wasFault) {
            const target = streamFor(streamName)
            if (target)
                target.markDegraded(qsTr("Recording stopped unexpectedly."))
        }
        finalizeIfDrained()
    }

    function handleStreamError(streamName, message) {
        if (!active) return
        const target = streamFor(streamName)
        if (target)
            target.handleError(message)
    }

    function retryStream(streamName) {
        if (!active) return
        const target = streamFor(streamName)
        if (target)
            target.retryNow()
    }

    function recordingError(message) {
        handleStreamError("camera", message)
    }

    // Keep the attempt and its chunk counters alive until Core confirms the deadline.
    property bool resumeRequested: false
    function pauseAtDeadline() {
        if (!active) return
        phase = ExamSession.Pausing
        if (analyzeCamera || analyzeAudio) media.stopContinuousProctoring()
        if (withCamera) camera.stop()
        if (withScreen) screen.stop()
        if (withDesk) desk.stop()
        finalizeIfDrained()
    }

    function resumeAfterExtension() {
        if (phase === ExamSession.Pausing) {
            resumeRequested = true
            return
        }
        if (phase !== ExamSession.Paused || exam.durationSeconds <= 0) return
        phase = ExamSession.Preparing
        begin(camera.lastIndex + 1, screen.lastIndex + 1, desk.lastIndex + 1)
        if (active && withMedia) {
            exam.reportEnvironmentObservation("recording_gap", "Local deadline passed while awaiting server confirmation")
            exam.reportEnvironmentObservation("recording_resumed", "Server confirmed additional time")
        }
    }

    function stop() {
        if (phase === ExamSession.Preparing) {
            if (lockdown && inputPrepared) exam.setKeyBlock(false)
            exited()
            phase = ExamSession.Idle
            return
        }
        if (phase === ExamSession.Paused || phase === ExamSession.Pausing) {
            resumeRequested = false
            phase = ExamSession.Stopping
            if (lockdown) exam.setKeyBlock(false)
            finalizeIfDrained()
            exited()
            return
        }
        if (phase !== ExamSession.Running) return
        // Deactivating the screen source can synchronously stop its recorder.
        phase = ExamSession.Stopping
        if (lockdown) exam.setKeyBlock(false)
        if (analyzeCamera || analyzeAudio) media.stopContinuousProctoring()
        if (withCamera) camera.stop()
        if (withScreen) screen.stop()
        if (withDesk) desk.stop()
        finalizeIfDrained()
        exited()
    }

    function finalizeIfDrained() {
        if (!camera.drained || !screen.drained || !desk.drained) return
        if (phase === ExamSession.Pausing) {
            phase = ExamSession.Paused
            if (resumeRequested) {
                resumeRequested = false
                resumeAfterExtension()
            }
            return
        }
        if (phase !== ExamSession.Stopping) return
        phase = ExamSession.Finished
        if (withMedia) media.finalizeEvidence(withCamera ? camera.lastIndex : -1, withScreen ? screen.lastIndex : 0, withDesk ? desk.lastIndex : -1)
    }
}
