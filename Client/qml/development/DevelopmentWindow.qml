import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    anchors.fill: parent
    z: 10000
    readonly property bool paperExam: ExamVM.selectedExam.requireDeskCamera === true
    readonly property bool deskLive: Window.window?.deskCameraLive === true
    Component.onCompleted: Qt.callLater(function() { tools.open() })
    Column {
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: 4
        Label {
            padding: 8
            text: "DEV  ·  " + DevVM.active.length + " overrides"
            wrapMode: Text.WordWrap
            color: "#7c2d12"
            background: Rectangle {color: "#ffedd5"}
        }
        Button {
            text: "DEV controls"
            onClicked: tools.open()
            ToolTip.visible: hovered
            ToolTip.text: "Ctrl+Shift+D"
        }
    }
    Shortcut {sequence: "Ctrl+Shift+D"; onActivated: tools.open()}
    Popup {
        id: tools
        x: Math.max(0,(parent.width-width)/2)
        y: Math.max(0, (parent.height - height) / 2)
        width: Math.min(520,parent.width)
        height: Math.min(680, parent.height - 24)
        modal: false
        closePolicy: Popup.CloseOnEscape
        ScrollView {
            anchors.fill: parent
            contentWidth: availableWidth
            ColumnLayout {
                width: tools.availableWidth
                Label {text:"DEV controls"; font.bold:true;font.pixelSize:20}
                Label {text:DevVM.status;wrapMode:Text.WordWrap;Layout.fillWidth:true}
                Label {text:"Identity bypass requires a DEV server and marks the attempt as unverified. Login, recording and monitoring remain active.";wrapMode:Text.WordWrap;Layout.fillWidth:true}
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: cameraInfo.implicitHeight + 24
                    radius: 8
                    color: deskLive ? "#dcfce7" : "#eaf2ff"
                    Label {
                        id: cameraInfo
                        anchors.centerIn: parent
                        width: parent.width - 24
                        wrapMode: Text.WordWrap
                        color: deskLive ? "#14532d" : "#1e3a5f"
                        text: !paperExam ? "Paper exams still require two distinct camera inputs."
                            : deskLive ? "Desk camera live. Recording delivery is checked separately."
                            : "Desk camera required. Live status starts during identity verification."
                    }
                }
                Repeater {
                    model: DevVM.controls
                    CheckBox {
                        required property string modelData
                        text: ({vmGate: "Disable VM check", processGate: "Disable process blocking", displayGate: "Disable display check", virtualDeviceGate: "Ignore virtual cameras in the environment scan only", keyboardHooks: "Disable keyboard restrictions", focusEnforcement: "Disable focus restrictions", biometricAdmission: "Skip AI identity and liveness verification (DEV only)"})[modelData]
                        checked: DevVM.active.indexOf(modelData)>=0
                        enabled: DevVM.available && !DevVM.frozen
                        onClicked: DevVM.setOverride(modelData,checked)
                    }
                }
                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: "Camera selection still checks both devices. Enable all does not skip the desk camera requirement."
                }
                RowLayout {
                    Button {text:"Reset overrides";enabled:!DevVM.frozen;onClicked:DevVM.reset()}
                    Button {text:"Enable all";enabled:DevVM.available&&!DevVM.frozen;onClicked:DevVM.enableAll()}
                    Button {text:"Close";onClicked:tools.close()}
                }
            }
        }
    }
}
