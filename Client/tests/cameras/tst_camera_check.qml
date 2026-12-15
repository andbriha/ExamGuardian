import QtQuick
import QtTest
import "../../qml/screens"
import "../../qml/session"

TestCase {
    name: "CameraCheck"
    width: 960
    height: 640
    when: windowShown

    CameraCheckDialog {
        id: check
        isBlocked: name => name === "Virtual"
    }

    readonly property var devices: [
        {id: "desk", description: "USB"},
        {id: "face", description: "USB", isDefault: true},
        {id: "face", description: "Alias"},
        {id: "virtual", description: "Virtual"}
    ]

    function test_deviceSelection() {
        compare(check.defaultIndex([], "face"), -1)
        compare(check.defaultIndex(devices, "face"), 1)
        compare(check.defaultIndex(devices, "missing"), -1)
        compare(check.defaultIndex(devices, ""), -1)
        const unmarked = [{id: "usb", isDefault: false}, {id: "built-in", isDefault: false}]
        compare(check.defaultIndex(unmarked, "built-in"), 1)
        verify(check.validPair(devices, 1, 0))
        verify(!check.validPair(devices, 1, 1))
        verify(!check.validPair(devices, 1, 2))
        verify(!check.validPair(devices, 1, 3))
        verify(!check.validPair(devices, 1, -1))
        verify(!check.validPair(devices, 1, 4))
    }

    function test_bothStreamsMustBeFresh() {
        const face = {ready: true}
        const desk = {ready: false}
        verify(!check.bothLive(face, null))
        verify(!check.bothLive(face, desk))
        desk.ready = true
        verify(check.bothLive(face, desk))
        face.ready = false
        verify(!check.bothLive(face, desk))
    }

    Component {
        id: captureFactory
        ExamCapture {
            targetScreen: null
            recording: false
        }
    }

    function test_deskSourceStartsInactive() {
        const capture = createTemporaryObject(captureFactory, this)
        verify(!!capture)
        verify(!capture.deskReady)
        verify(!capture.deskDevice)
        verify(!capture.previewing)
        verify(!!capture.deskRecorder)
    }

    function test_openDoesNotStartCapture() {
        check.open()
        tryCompare(check, "visible", true)
        verify(!check.testing)
        verify(!check.ready)
        check.confirmPair()
        compare(check.checkedDeskId, "")
        compare(check.checkedFaceId, "")
        verify(check.visible)
        check.close()
        tryCompare(check, "visible", false)
    }
}
