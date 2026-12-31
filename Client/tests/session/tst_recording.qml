import QtQuick
import QtMultimedia
import QtTest
import "../../qml/session"

TestCase {
    name: "ExamRecording"

    Component {
        id: silentCapture
        ExamCapture { targetScreen: null; recording: false; recordScreen: false }
    }

    function test_silentCaptureHasNoAudioInput() {
        const capture = createTemporaryObject(silentCapture, this)
        verify(capture !== null)
        compare(capture.mic, null)
        verify(!capture.previewing)
        compare(capture.cameraRecorder.recorderState, MediaRecorder.StoppedState)
        compare(capture.screenRecorder.recorderState, MediaRecorder.StoppedState)
    }

    component Recorder: QtObject {
        property int recorderState: MediaRecorder.StoppedState
        property int duration: 1750
        property string outputLocation
        property bool delayed: false
        property int starts: 0
        function record() {
            starts++
            recorderState = MediaRecorder.RecordingState
        }
        function stop() {
            if (!delayed) finish()
        }
        function finish() { recorderState = MediaRecorder.StoppedState }
    }

    Component {
        id: fixture
        ExamSession {
            id: attempt
            property var capturePlan: ({})
            property int requests: 0
            property bool locked: false
            property int proctoring: 0
            property string refuse: ""
            property var events: []
            property var observations: []
            property int durationSeconds: 90
            property bool requireDeskCamera: false
            property bool recordScreen: true
            signal recordingReady(int cameraIndex, int screenIndex, int deskIndex)
            deskRecorder: Recorder {}
            cameraRecorder: Recorder {}
            screenRecorder: Recorder {}
            exam: attempt
            media: attempt
            function elapsedSeconds() { return 7.5 }
            function prepareRecording() { requests++ }
            function setKeyBlock(enabled) { locked = enabled; return true }
            function startContinuousProctoring(offset) { proctoring++ }
            function stopContinuousProctoring() { proctoring-- }
            function reportEnvironmentObservation(type, details) { observations.push([type, details]) }
            function beginVideoChunk(name, index, offset) {
                const key = name + index
                return key === refuse ? "" : key
            }
            function uploadExamVideoChunk(path, index, name, offset, seconds) {
                events.push([path, index, name, offset, seconds])
            }
            function finalizeEvidence(cam, display, deskLast) { events.push(deskLast < 0 ? ["final", cam, display] : ["final", cam, display, deskLast]) }
        }
    }

    function test_verifiedThenLightReleasesCaptureAndKeys() {
        const a = prepared()
        a.recordingReady(1, 1, 0)
        verify(a.locked && a.withMicrophone)
        a.stop()
        verify(!a.locked && a.camera.drained && a.screen.drained)
        const count = a.events.length
        a.capturePlan = { faceCamera: "Off", microphone: "Off", lockdown: false }
        a.recordScreen = false
        a.prepare()
        verify(a.active && !a.locked && !a.withMicrophone)
        compare(a.requests, 1)
        compare(a.proctoring, 0)
        a.stop()
        compare(a.events.length, count)
    }

    function test_accountOnlyNeedsNoHardware() {
        const a = createTemporaryObject(fixture, this)
        a.recordScreen = false
        a.capturePlan = { faceCamera: "Off", microphone: "Off", lockdown: false }
        a.prepare()
        verify(a.active && !a.locked)
        compare(a.requests, 0)
        compare(a.cameraRecorder.starts, 0)
        compare(a.screenRecorder.starts, 0)
        compare(a.proctoring, 0)
        a.stop()
        compare(a.events, [])
        compare(a.phase, ExamSession.Finished)
    }

    function test_silentRecordingWithoutAnalysis() {
        const a = createTemporaryObject(fixture, this)
        a.recordScreen = false
        a.capturePlan = { faceCamera: "RecordOnly", microphone: "Off", lockdown: false }
        a.prepare()
        a.recordingReady(1, 1, 0)
        verify(a.active && !a.locked && !a.withMicrophone)
        compare(a.cameraRecorder.starts, 1)
        compare(a.screenRecorder.starts, 0)
        compare(a.proctoring, 0)
        a.stop()
        compare(a.events[1], ["final", 1, 0])
    }

    function prepared() {
        const attempt = createTemporaryObject(fixture, this)
        verify(attempt !== null)
        attempt.prepare()
        attempt.prepare()
        compare(attempt.requests, 1)
        return attempt
    }

    function test_extensionWhilePaused_data() {
        return [{tag:"still draining", delayed:true}, {tag:"already paused", delayed:false}]
    }

    function test_extensionWhilePaused(data) {
        const a = createTemporaryObject(fixture, this, {requireDeskCamera:true})
        a.prepare()
        a.recordingReady(2, 3, 4)
        a.deskRecorder.delayed = data.delayed
        a.durationSeconds = 0
        a.pauseAtDeadline()
        verify(!a.active && a.locked)
        compare(a.proctoring, 0)
        a.durationSeconds = 600
        a.resumeAfterExtension()
        if (data.delayed) {
            verify(!a.active)
            a.deskRecorder.finish()
        }
        verify(a.active && a.locked)
        compare(a.proctoring, 1)
        compare(a.events.length, 3)
        compare(a.observations[0][0], "recording_gap")
        compare(a.observations[1][0], "recording_resumed")
        a.deskRecorder.delayed = false
        a.stop()
        compare(a.events[6], ["final",3,4,5])
    }

    function test_noExtensionAfterPause() {
        const a = prepared()
        a.recordingReady(1,1,0)
        a.durationSeconds = 0
        a.pauseAtDeadline()
        compare(a.events.length, 2)
        a.stop()
        a.stop()
        compare(a.events[2], ["final",1,1])
        compare(a.events.length, 3)
        verify(!a.locked && !a.active)
    }

    function test_cameraOnlyNeverOpensScreen() {
        const attempt = createTemporaryObject(fixture, this, {recordScreen:false})
        attempt.prepare()
        attempt.recordingReady(1, 1, 0)
        attempt.rotation.triggered()
        attempt.stop()
        compare(attempt.cameraRecorder.starts, 2)
        compare(attempt.screenRecorder.starts, 0)
        compare(attempt.events[2], ["final", 2, 0])
    }

    function test_deskRotationAndDelayedStop() {
        const a = createTemporaryObject(fixture, this, {requireDeskCamera: true})
        a.prepare()
        a.recordingReady(2, 3, 5)
        compare(a.deskRecorder.starts, 1)
        a.rotation.triggered()
        compare(a.deskRecorder.starts, 2)
        compare(a.events[2], ["desk5", 5, "desk", 7.5, 1.75])
        a.deskRecorder.delayed = true
        a.stop()
        compare(a.events.length, 5)
        a.deskRecorder.finish()
        compare(a.events[6], ["final", 3, 4, 6])
    }

    function test_missingDeskStopsBeforeRecording() {
        const a = createTemporaryObject(fixture, this, {requireDeskCamera: true})
        a.prepare()
        a.recordingReady(1, 1, 0)
        verify(!a.active && !a.locked)
        compare(a.cameraRecorder.starts, 0)
    }

    function test_deskFailureDegradesWithoutStoppingExam() {
        const a = createTemporaryObject(fixture, this, {requireDeskCamera: true})
        a.desk.retryDelayMs = 20
        a.prepare()
        a.recordingReady(1, 1, 1)
        a.deskRecorder.finish()
        verify(a.active && a.locked)
        verify(a.desk.degraded)
        verify(!a.camera.degraded && !a.screen.degraded)
        compare(a.observations[0][0], "recording_gap")
        // Automatic retry recovers desk stream.
        tryCompare(a.desk, "degraded", false, 500)
        compare(a.observations[1], ["recording_resumed", "desk"])
        a.stop()
        verify(!a.active && !a.locked)
        compare(a.events[a.events.length - 1], ["final", 1, 1, 2])
    }

    function test_cancelWhilePreparing() {
        const a = prepared()
        a.stop()
        a.recordingReady(4, 9, 0)
        verify(!a.active && !a.locked)
        compare(a.cameraRecorder.starts, 0)
        compare(a.events, [])
    }

    function test_expiredBeforeReady() {
        const a = prepared()
        a.durationSeconds = 0
        a.recordingReady(1, 1, 0)
        compare(a.proctoring, 0)
        verify(!a.locked)
    }

    function test_rotationAndDelayedFinalClip() {
        const a = prepared()
        a.recordingReady(4, 9, 0)
        a.recordingReady(1, 1, 0)
        verify(a.active && a.locked)
        compare(a.proctoring, 1)
        a.rotation.triggered()
        compare(a.events, [["camera4",4,"camera",7.5,1.75], ["screen9",9,"screen",7.5,1.75]])
        a.cameraRecorder.delayed = true
        a.stop()
        a.stop()
        verify(!a.active && !a.locked)
        compare(a.proctoring, 0)
        compare(a.events.length, 3)
        a.cameraRecorder.finish()
        a.cameraRecorder.recorderStateChanged()
        compare(a.events.length, 5)
        compare(a.events[4], ["final",5,10])
    }

    function test_stopDuringRotation() {
        const a = prepared()
        a.recordingReady(2, 7, 0)
        a.screenRecorder.delayed = true
        a.rotation.triggered()
        a.stop()
        a.screenRecorder.finish()
        compare(a.screenRecorder.starts, 1)
        compare(a.events[3], ["final",3,7])
    }

    function test_diskFullDegradesAndRecoversWithoutInventingChunk() {
        const a = prepared()
        a.camera.retryDelayMs = 20
        a.recordingReady(5, 3, 0)
        a.refuse = "camera6"
        a.rotation.triggered()
        verify(a.active && a.locked)
        verify(a.camera.degraded && !a.screen.degraded)
        compare(a.events.length, 2)
        compare(a.observations[0][0], "recording_gap")
        a.refuse = ""
        tryCompare(a.camera, "degraded", false, 500)
        compare(a.observations[1], ["recording_resumed", "camera"])
        a.stop()
        compare(a.events[a.events.length - 1], ["final", 6, 4])
    }

    function test_unexpectedStopIsolatesStreamAndKeepsExamActive() {
        const a = prepared()
        a.screen.retryDelayMs = 10000
        a.recordingReady(1, 2, 0)
        a.screenRecorder.finish()
        verify(a.active && a.locked)
        verify(a.screen.degraded && !a.camera.degraded)
        compare(a.proctoring, 1)
        compare(a.observations[0][0], "recording_gap")
        a.stop()
        verify(!a.active && !a.locked)
        compare(a.events[a.events.length - 1], ["final", 1, 2])
        compare(a.proctoring, 0)
    }

    function test_errorDuringPendingRotationDoesNotStopOtherStreams() {
        const a = prepared()
        a.camera.retryDelayMs = 10000
        a.recordingReady(2, 3, 0)
        a.cameraRecorder.delayed = true
        a.rotation.triggered()
        a.recordingError("camera failure")
        a.cameraRecorder.finish()
        verify(a.active && a.locked)
        verify(a.camera.degraded && !a.screen.degraded)
        compare(a.cameraRecorder.starts, 1)
        a.stop()
        verify(!a.active && !a.locked)
        compare(a.events[a.events.length - 1], ["final", 2, 4])
    }

    function test_secondStreamCannotStartDoesNotAbortExam() {
        const a = prepared()
        a.screen.retryDelayMs = 10000
        a.refuse = "screen8"
        a.recordingReady(4, 8, 0)
        verify(a.active && a.locked)
        verify(a.screen.degraded && !a.camera.degraded)
        compare(a.observations[0][0], "recording_gap")
        a.stop()
        compare(a.events, [["camera4",4,"camera",7.5,1.75], ["final",4,7]])
    }

    function test_errorWhileDrainedDoesNotBreakNextRotation() {
        const a = prepared()
        a.screen.retryDelayMs = 20
        a.refuse = "screen8"
        a.recordingReady(4, 8, 0)
        verify(a.screen.degraded && a.screen.drained)
        // Error arriving while drained must not leave faultPending set for next recording.
        a.handleStreamError("screen", "late device error")
        a.refuse = ""
        tryCompare(a.screen, "degraded", false, 500)
        verify(!a.screen.faultPending)
        a.rotation.triggered()
        // Both camera (4 -> 5) and screen (8 -> 9) rotate cleanly.
        compare(a.camera.lastIndex, 5)
        compare(a.screen.lastIndex, 9)
        a.stop()
        compare(a.events[a.events.length - 1], ["final", 5, 9])
    }
}
