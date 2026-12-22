import QtQuick
import QtMultimedia

QtObject {
    id: stream

    required property string name
    required property var recorder
    required property var media
    required property var exam
    property int lastIndex: 0
    property string path: ""
    property real offset: 0
    property bool rotating: false
    property bool activeStream: false
    property bool degraded: false
    property bool faultPending: false
    property int retryAttempts: 0
    property int retryDelayMs: 2000
    property int maxRetryDelayMs: 15000
    readonly property bool drained: path === ""
    signal allocationFailed()
    signal faulted(string reason)
    signal recovered()
    signal closed(bool rotationRequested, bool wasFault)

    readonly property Timer retryTimer: Timer {
        repeat: false
        onTriggered: stream.attemptRecovery()
    }

    function reset(nextIndex) {
        lastIndex = nextIndex - 1
        rotating = false
        degraded = false
        faultPending = false
        retryAttempts = 0
        retryTimer.stop()
    }

    function openNext() {
        const index = lastIndex + 1
        const start = exam.elapsedSeconds()
        const location = media.beginVideoChunk(name, index, start)
        if (!location) return false
        lastIndex = index
        offset = start
        path = location
        faultPending = false
        recorder.outputLocation = location
        recorder.record()
        if (degraded) {
            degraded = false
            retryAttempts = 0
            retryTimer.stop()
            recovered()
        }
        return true
    }

    function markDegraded(reason) {
        rotating = false
        const wasDegraded = degraded
        degraded = true
        if (!wasDegraded)
            faulted(reason)
        if (activeStream && !retryTimer.running) {
            retryAttempts++
            retryTimer.interval = Math.min(maxRetryDelayMs, retryDelayMs * Math.pow(2, Math.min(retryAttempts - 1, 4)))
            retryTimer.start()
        }
    }

    function attemptRecovery() {
        if (!activeStream || !drained) return
        if (!openNext())
            markDegraded("Retry pending")
    }

    function retryNow() {
        if (!activeStream || !degraded || !drained) return
        retryTimer.stop()
        attemptRecovery()
    }

    function handleError(message) {
        rotating = false
        if (!drained) {
            faultPending = true
            if (recorder.recorderState === MediaRecorder.StoppedState)
                complete(0)
            else
                recorder.stop()
        }
        markDegraded(message)
    }

    function rotate() {
        if (!activeStream || drained || rotating) return
        rotating = true
        recorder.stop()
    }

    function stop() {
        activeStream = false
        rotating = false
        faultPending = false
        retryTimer.stop()
        if (drained) return
        if (recorder.recorderState === MediaRecorder.StoppedState)
            complete(0)
        else
            recorder.stop()
    }

    function complete(seconds) {
        if (drained) return
        const completed = path
        path = ""
        media.uploadExamVideoChunk(completed, lastIndex, name, offset, seconds)
        const restart = rotating && !faultPending && activeStream
        const wasFault = faultPending
        rotating = false
        faultPending = false
        if (restart && !openNext()) allocationFailed()
        closed(restart, wasFault)
    }

    readonly property Connections events: Connections {
        target: stream.recorder
        function onRecorderStateChanged() {
            if (stream.recorder.recorderState === MediaRecorder.StoppedState)
                stream.complete(stream.recorder.duration / 1000)
        }
    }
}
