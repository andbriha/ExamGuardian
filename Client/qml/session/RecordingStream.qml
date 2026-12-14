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
    readonly property bool drained: path === ""
    signal allocationFailed()
    signal closed(bool rotationRequested)

    function reset(nextIndex) {
        lastIndex = nextIndex - 1
        rotating = false
    }

    function openNext() {
        const index = lastIndex + 1
        const start = exam.elapsedSeconds()
        const location = media.beginVideoChunk(name, index, start)
        if (!location) return false
        lastIndex = index
        offset = start
        path = location
        recorder.outputLocation = location
        recorder.record()
        return true
    }

    function rotate() {
        if (drained || rotating) return
        rotating = true
        recorder.stop()
    }

    function stop() {
        rotating = false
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
        const restart = rotating
        rotating = false
        if (restart && !openNext()) allocationFailed()
        closed(restart)
    }

    readonly property Connections events: Connections {
        target: stream.recorder
        function onRecorderStateChanged() {
            if (stream.recorder.recorderState === MediaRecorder.StoppedState)
                stream.complete(stream.recorder.duration / 1000)
        }
    }
}
