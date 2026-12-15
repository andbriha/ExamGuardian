import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtMultimedia

Dialog {
    id: check
    title: qsTr("Check your cameras")
    modal: true
    anchors.centerIn: parent
    width: Math.min(900, parent.width - 24)
    height: Math.min(570, parent.height - 24)
    standardButtons: Dialog.Close
    required property var isBlocked
    property bool testing: false
    property string checkedDeskId: ""
    property string checkedFaceId: ""
    function forgetPair() {
        checkedDeskId = ""
        checkedFaceId = ""
    }
    function confirmPair() {
        if (!ready) return
        checkedDeskId = inputs[secondary].id.toString()
        checkedFaceId = inputs[primary].id.toString()
        close()
    }
    readonly property var inputs: devices.videoInputs
    readonly property int primary: defaultIndex(inputs, devices.defaultVideoInput.id.toString())
    readonly property int secondary: deskChoice.currentIndex
    readonly property bool usable: validPair(inputs, primary, secondary)
    readonly property bool ready: testing && usable && bothLive(face.item, desk.item)

    function bothLive(first, second) {
        return !!first && !!second && first.ready && second.ready
    }

    function defaultIndex(list, defaultId) {
        // Some Windows drivers leave isDefault false on every enumerated input.
        if (!defaultId) return -1
        return list.findIndex(device => device.id.toString() === defaultId)
    }

    function validPair(list, a, b) {
        if (a < 0 || b < 0 || a >= list.length || b >= list.length || a === b) return false
        return list[a].id.toString() !== list[b].id.toString()
                && !isBlocked(list[a].description) && !isBlocked(list[b].description)
    }

    function resetSelection() {
        testing = false
        deskChoice.currentIndex = -1
        for (let i = 0; i < inputs.length; ++i) {
            if (validPair(inputs, primary, i)) {
                deskChoice.currentIndex = i
                break
            }
        }
    }

    onAboutToShow: { forgetPair(); resetSelection() }
    onAboutToHide: testing = false
    MediaDevices {
        id: devices
        onVideoInputsChanged: {
            check.forgetPair()
            check.testing = false
            if (check.visible) Qt.callLater(check.resetSelection)
        }
    }

    contentItem: ColumnLayout {
        spacing: 10
        Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            text: qsTr("Use your default camera for your face and a second camera for the paper and both hands. Keep private items out of view. This local check does not record, upload or start an exam.")
        }
        RowLayout {
            Layout.fillWidth: true
            Label {
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                elide: Text.ElideRight
                text: qsTr("Face: ") + (check.primary >= 0 ? check.inputs[check.primary].description : qsTr("No default camera"))
            }
            ComboBox {
                id: deskChoice
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                model: check.inputs.map((device, i) => (i + 1) + ". " + device.description)
                displayText: qsTr("Desk: ") + (currentIndex >= 0 ? currentText : qsTr("Select a camera"))
                enabled: !check.testing
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Loader {
                id: face
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: 1
                active: check.visible && check.testing && check.usable
                sourceComponent: CameraPreview { device: check.inputs[check.primary] }
            }
            Loader {
                id: desk
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: 1
                active: check.visible && check.testing && check.usable
                sourceComponent: CameraPreview { device: check.inputs[check.secondary] }
            }
        }
        Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: check.ready ? "#047857" : "#475569"
            text: {
                if (!check.usable) return qsTr("Connect two different physical cameras. Check the default camera in system settings.")
                if (!check.testing) return qsTr("Start the preview to test both cameras at the same time.")
                if (check.ready) return qsTr("Both cameras are sending frames. Check that your face, the whole sheet and your hands are visible.")
                return (face.item && face.item.failure) || (desk.item && desk.item.failure)
                    || qsTr("Waiting for both cameras. If an image is missing, check permissions and close other camera apps.")
            }
        }
        Button {
            visible: check.ready
            text: qsTr("Use these cameras for paper exams")
            onClicked: check.confirmPair()
        }
        Button {
            text: check.testing ? qsTr("Stop preview") : qsTr("Start preview")
            enabled: check.usable || check.testing
            onClicked: check.testing = !check.testing
        }
    }
}
