import QtQuick
import QtMultimedia

Item {
    id: capture
    required property var targetScreen
    required property bool recording
    property bool recordScreen: true
    property bool useMic: false
    // No audio input object exists for a silent recording.
    Component { id: microphone; AudioInput {} }
    property var mic: null
    onUseMicChanged: {
        if (useMic) mic = microphone.createObject(capture)
        else if (mic) {
            const previous = mic
            mic = null
            previous.destroy()
        }
    }
    property string faceId: ""
    property string deskId: ""
    property bool previewing: false
    readonly property var deskDevice: findDesk(devices.videoInputs, deskId, faceId)
    readonly property bool deskReady: !!deskDevice && deskCamera.active && freshness.running && deskFrames >= 3
    property int deskFrames: 0
    property int deskSequence: 0
    readonly property alias deskRecorder: deskWriter

    function findDesk(inputs, desk, face) {
        if (!desk || !face || desk === face || devices.defaultVideoInput.id.toString() !== face) return null
        for (const device of inputs)
            if (device.id.toString() === desk) return device
        return null
    }

    readonly property alias cameraRecorder: cameraWriter
    readonly property alias screenRecorder: screenWriter
    signal failed(string message)
    signal streamError(string streamName, string message)
    signal streamReady(string streamName)

    function startPreview(output) {
        previewing = true
        camera.active = true
        cameraSession.videoOutput = output
        return devices.defaultVideoInput.description
    }

    function resumePreview() {
        previewing = true
        camera.active = true
    }

    function stopPreview() {
        previewing = false
        camera.active = false
    }

    MediaDevices { id: devices }
    CaptureSession {
        id: cameraSession
        camera: Camera {
            id: camera
            cameraDevice: devices.defaultVideoInput
        }
        audioInput: capture.mic
        recorder: MediaRecorder {
            id: cameraWriter
            videoFrameRate: 15
            encodingMode: MediaRecorder.AverageBitRateEncoding
            videoBitRate: 800000
            videoResolution: Qt.size(1280, 720)
            onErrorOccurred: function(error, errorString) {
                capture.streamError("camera", "Camera recording not confirmed: " + errorString)
            }
        }
    }
    // The desk view has no audio track. Only the face camera owns the microphone.
    CaptureSession {
        camera: Camera {
            id: deskCamera
            cameraDevice: capture.deskDevice || devices.defaultVideoInput
            active: capture.previewing && !!capture.deskDevice
            onActiveChanged: if (!active) {
                freshness.stop()
                capture.deskFrames = 0
            }
            onErrorOccurred: (error, message) => capture.streamError("desk", qsTr("Desk camera unavailable. ") + message)
        }
        videoOutput: deskOutput
        recorder: MediaRecorder {
            id: deskWriter
            videoFrameRate: 10
            videoResolution: Qt.size(1280, 720)
            onErrorOccurred: (error, message) => capture.streamError("desk", qsTr("Desk recording failed. ") + message)
        }
    }
    property Item deskPreview: null
    readonly property alias deskSink: deskOutput.videoSink
    readonly property alias deskContentRect: deskOutput.contentRect
    VideoOutput {
        id: deskOutput
        parent: capture.deskPreview || capture
        visible: !!capture.deskPreview
        anchors.fill: parent
        fillMode: VideoOutput.PreserveAspectFit
    }
    Connections {
        target: deskOutput.videoSink
        function onVideoFrameChanged() {
            if (!deskCamera.active || deskOutput.sourceRect.width <= 0) return
            if (capture.deskFrames < 3) capture.deskFrames++
            if (capture.deskPreview) capture.deskSequence++
            freshness.restart()
        }
    }
    Timer { id: freshness; interval: 5000; onTriggered: capture.deskFrames = 0 }
    onRecordingChanged: {
        if (recording && deskId && !deskReady)
            streamError("desk", qsTr("Desk camera unavailable"))
    }
    onDeskReadyChanged: {
        if (!recording || !deskId) return
        if (!deskReady)
            streamError("desk", qsTr("Desk camera stopped sending frames"))
        else
            streamReady("desk")
    }

    CaptureSession {
        screenCapture: ScreenCapture {
            screen: capture.targetScreen
            active: capture.recording && capture.recordScreen
            onErrorOccurred: function(error, errorString) {
                capture.streamError("screen", "Screen recording unavailable: " + errorString)
            }
        }
        recorder: MediaRecorder {
            id: screenWriter
            videoFrameRate: 5
            encodingMode: MediaRecorder.AverageBitRateEncoding
            videoBitRate: 500000
            videoResolution: {
                if (!capture.targetScreen) return Qt.size(-1, -1)
                const scale = Math.min(1, 1280 / capture.targetScreen.width, 720 / capture.targetScreen.height)
                return Qt.size(2 * Math.floor(capture.targetScreen.width * scale / 2),
                               2 * Math.floor(capture.targetScreen.height * scale / 2))
            }
            onErrorOccurred: function(error, errorString) {
                capture.streamError("screen", "Screen recording not confirmed: " + errorString)
            }
        }
    }
}
