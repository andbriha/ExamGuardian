import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtMultimedia

Dialog {
    id: check
    title: qsTr("Check your cameras")
    padding: 20
    background: Rectangle { radius: 16; color: "#f8fafc"; border.color: "#cbd5e1" }
    header: Label {
        text: check.title
        color: "#152b40"
        font.pixelSize: 23
        font.bold: true
        leftPadding: 20
        topPadding: 16
    }
    modal: true
    anchors.centerIn: parent
    width: Math.min(900, parent.width - 24)
    height: Math.min(570, parent.height - 24)
    font.pixelSize: 14
    footer: RowLayout {
        spacing: 10
        Item { Layout.fillWidth: true }
        Button {
            text: qsTr("Close")
            Layout.bottomMargin: 16
            onClicked: check.close()
        }
        Button {
            Layout.bottomMargin: 16
            Layout.rightMargin: check.ready ? 0 : 20
            text: check.testing ? qsTr("Stop preview") : qsTr("Start preview")
            enabled: check.usable || check.testing
            highlighted: !check.testing
            onClicked: check.testing = !check.testing
        }
        Button {
            Layout.bottomMargin: 16
            Layout.rightMargin: 20
            visible: check.ready
            highlighted: true
            text: qsTr("Use these cameras for paper exams")
            onClicked: check.confirmPair()
        }
    }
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
    readonly property bool ready: testing && usable && bothLive(face, desk)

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

    component CameraPane: Rectangle {
        id: pane
        required property bool isDesk
        required property var source
        readonly property bool ready: preview.item?.ready === true
        readonly property string failure: preview.item?.failure || ""
        readonly property string caption: isDesk ? qsTr("Desk camera") : qsTr("Face camera")
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.preferredWidth: 1
        radius: 12
        color: "#e8eff7"
        border.color: ready ? "#15803d" : "#cbd5e1"
        border.width: ready ? 2 : 1

        RowLayout {
            id: heading
            anchors { top: parent.top; left: parent.left; right: parent.right; margins: 12 }
            Label {
                Layout.fillWidth: true
                text: pane.caption
                elide: Text.ElideRight
                color: "#152b40"
                font.bold: true
            }
            Rectangle {
                radius: 10
                implicitWidth: stateLabel.implicitWidth + 20
                implicitHeight: stateLabel.implicitHeight + 6
                color: pane.ready ? "#dcfce7" : "#ffffff"
                Label {
                    id: stateLabel
                    anchors.centerIn: parent
                    color: pane.ready ? "#166534" : "#475569"
                    text: pane.ready ? qsTr("Live") : pane.failure ? qsTr("Error")
                          : preview.active ? qsTr("Waiting") : qsTr("Off")
                    Accessible.name: pane.caption + " " + text
                }
            }
        }

        Item {
            anchors { top: heading.bottom; bottom: parent.bottom; left: parent.left; right: parent.right; margins: 8 }
            Column {
                anchors.centerIn: parent
                width: parent.width
                spacing: 10
                visible: !preview.active
                // Simple line icons stay sharp without an external font or image plugin.
                Rectangle {
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: pane.isDesk ? 34 : 46
                    height: pane.isDesk ? 44 : 34
                    radius: 6
                    border.width: 3
                    border.color: "#366390"
                    color: "transparent"
                    Rectangle {
                        visible: !pane.isDesk
                        anchors.centerIn: parent
                        width: 18; height: 18; radius: 9
                        color: "transparent"
                        border.width: 3
                        border.color: parent.border.color
                    }
                    Column {
                        visible: pane.isDesk
                        anchors.centerIn: parent
                        spacing: 5
                        Repeater {
                            model: 3
                            Rectangle { width: 18; height: 3; radius: 1; color: "#366390" }
                        }
                    }
                }
                Label {
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    color: "#334e68"
                    text: pane.isDesk ? qsTr("Mount above the side opposite your writing hand. Show all four corners, both hands and the keyboard edge.") : qsTr("At eye level, show your full face, eyes and shoulders. Avoid glare.")
                }
            }
            Loader {
                id: preview
                anchors.fill: parent
                active: check.visible && check.testing && check.usable
                sourceComponent: CameraPreview { device: pane.source }
            }
        }
    }

    contentItem: ColumnLayout {
        spacing: 10
        Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: "#475569"
            text: qsTr("Keep private items out of view. This preview stays on your device. It does not record video or start an exam.")
        }
        RowLayout {
            Layout.fillWidth: true
            Label {
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                elide: Text.ElideRight
                color: "#152b40"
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
            CameraPane {
                id: face
                isDesk: false
                source: check.inputs[check.primary]
            }
            CameraPane {
                id: desk
                isDesk: true
                source: check.inputs[check.secondary]
            }
        }
        Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: check.ready ? "#047857" : "#475569"
            text: {
                if (!check.usable) return qsTr("Connect two different physical cameras. Check the default camera in system settings.")
                if (!check.testing) return qsTr("Start the preview to test both cameras at the same time.")
                if (check.ready) return qsTr("Both streams are live. Try writing and reaching for the keyboard. Keep both hands and all four corners in view.")
                return face.failure || desk.failure
                    || qsTr("Waiting for both cameras. If an image is missing, check permissions and close other camera apps.")
            }
        }
    }
}
