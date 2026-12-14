import QtQuick
import QtMultimedia

Item {
    id: capture
    required property var targetScreen
    required property bool recording
    readonly property alias cameraRecorder: cameraWriter
    readonly property alias screenRecorder: screenWriter
    signal failed(string message)

    function startPreview(output) {
        camera.active = true
        cameraSession.videoOutput = output
        return devices.defaultVideoInput.description
    }

    function stopPreview() {
        camera.active = false
    }

    MediaDevices { id: devices }
    CaptureSession {
        id: cameraSession
        camera: Camera {
            id: camera
            cameraDevice: devices.defaultVideoInput
        }
        audioInput: AudioInput { device: devices.defaultAudioInput; muted: false }
        recorder: MediaRecorder {
            id: cameraWriter
            onErrorOccurred: function(error, errorString) {
                capture.failed("Запис камери не підтверджено: " + errorString)
            }
        }
    }
    CaptureSession {
        screenCapture: ScreenCapture {
            screen: capture.targetScreen
            active: capture.recording
            onErrorOccurred: function(error, errorString) {
                capture.failed("Запис екрана недоступний: " + errorString)
            }
        }
        recorder: MediaRecorder {
            id: screenWriter
            videoFrameRate: 5
            onErrorOccurred: function(error, errorString) {
                capture.failed("Запис екрана не підтверджено: " + errorString)
            }
        }
    }
}
