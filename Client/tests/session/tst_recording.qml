import QtQuick
import QtMultimedia
import QtTest
import "../../qml/session"

TestCase {
    name: "ExamRecording"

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
            property int requests: 0
            property bool locked: false
            property int proctoring: 0
            property string refuse: ""
            property var events: []
            property int durationSeconds: 90
            property bool requireDeskCamera: false
            property bool recordScreen: true
            signal recordingReady(int cameraIndex, int screenIndex, int deskIndex)
            deskRecorder: Recorder {}
            cameraRecorder: Recorder {}
            screenRecorder: Recorder {}
            exam: attempt
            media: attempt
            processes: attempt
            function elapsedSeconds() { return 7.5 }
            function prepareRecording() { requests++ }
            function runFullScan() {}
            function setKeyBlock(enabled) { locked = enabled; return true }
            function startContinuousProctoring(offset) { proctoring++ }
            function stopContinuousProctoring() { proctoring-- }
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

    function prepared() {
        const attempt = createTemporaryObject(fixture, this)
        verify(attempt !== null)
        attempt.prepare()
        attempt.prepare()
        compare(attempt.requests, 1)
        return attempt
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

    function test_deskFailureStopsAllRecorders() {
        const a = createTemporaryObject(fixture, this, {requireDeskCamera: true})
        a.prepare()
        a.recordingReady(1, 1, 1)
        a.deskRecorder.finish()
        verify(!a.active)
        tryCompare(a, "locked", false)
        compare(a.events[3], ["final", 1, 1, 1])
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

    function test_diskFullDoesNotInventChunk() {
        const a = prepared()
        a.recordingReady(5, 3, 0)
        a.refuse = "camera6"
        a.rotation.triggered()
        verify(!a.active && !a.locked)
        compare(a.events.length, 3)
        compare(a.events[2], ["final",5,3])
    }

    function test_unexpectedStopEndsBothStreams() {
        const a = prepared()
        a.recordingReady(1, 2, 0)
        a.screenRecorder.finish()
        verify(!a.active)
        tryCompare(a, "locked", false)
        compare(a.events.length, 3)
        compare(a.events[2], ["final",1,2])
        compare(a.proctoring, 0)
    }

    function test_errorDuringPendingRotation() {
        const a = prepared()
        a.recordingReady(2, 3, 0)
        a.cameraRecorder.delayed = true
        a.rotation.triggered()
        a.recordingError("camera failure")
        a.cameraRecorder.finish()
        tryCompare(a, "locked", false)
        compare(a.cameraRecorder.starts, 1)
        compare(a.events[3], ["final",2,4])
    }

    function test_secondStreamCannotStart() {
        const a = prepared()
        a.refuse = "screen8"
        a.recordingReady(4, 8, 0)
        verify(!a.active && !a.locked)
        compare(a.events, [["camera4",4,"camera",7.5,1.75], ["final",4,7]])
    }
}
