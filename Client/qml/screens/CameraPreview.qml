import QtQuick
import QtMultimedia

Rectangle {
    id: pane
    required property cameraDevice device
    readonly property bool ready: camera.active && camera.error === Camera.NoError
                                  && fresh.running && frames >= 3
    readonly property string failure: camera.errorString
    readonly property alias videoSink: output.videoSink
    property int frames: 0
    color: "#102131"
    radius: 6

    CaptureSession {
        camera: Camera {
            id: camera
            cameraDevice: pane.device
            active: true
            onActiveChanged: if (!active) pane.reset()
            onCameraDeviceChanged: pane.reset()
        }
        videoOutput: output
    }
    VideoOutput {
        id: output
        anchors.fill: parent
        fillMode: VideoOutput.PreserveAspectFit
    }
    Connections {
        target: output.videoSink
        function onVideoFrameChanged() {
            if (!camera.active || output.sourceRect.width <= 0 || output.sourceRect.height <= 0) return
            if (pane.frames < 3) pane.frames++
            fresh.restart()
        }
    }
    Timer {
        id: fresh
        interval: 2000
        onTriggered: pane.reset()
    }
    function reset() {
        frames = 0
        fresh.stop()
    }
}
