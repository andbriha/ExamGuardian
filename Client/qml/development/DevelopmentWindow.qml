import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Client

Item {
    id: panel
    anchors.fill: parent
    z: 10000
    readonly property bool paperExam: ExamVM.selectedExam.requireDeskCamera === true
    readonly property bool deskLive: Window.window?.deskCameraLive === true
    readonly property bool editable: DevVM.available && !DevVM.frozen
    readonly property var labels: ({
        vmGate: ["cube", "Disable VM check"],
        processGate: ["process", "Disable process blocking"],
        displayGate: ["display", "Disable display check"],
        virtualDeviceGate: ["camera", "Ignore virtual cameras in the environment scan only"],
        keyboardHooks: ["keyboard", "Disable keyboard restrictions"],
        focusEnforcement: ["focus", "Disable focus restrictions"],
        biometricAdmission: ["user", "Skip AI identity and liveness verification (DEV only)"]
    })
    function toggle() { if (tools.visible) tools.close(); else tools.open() }
    Shortcut { sequence: "Ctrl+Shift+D"; onActivated: panel.toggle() }

    component ActionButton: Button {
        property bool primary: false
        property string symbol: ""
        implicitHeight: 36
        horizontalPadding: 12
        hoverEnabled: true
        opacity: enabled ? 1 : 0.5
        background: Rectangle {
            radius: 7
            color: parent.primary ? (parent.hovered ? "#065d56" : "#08766d")
                                  : (parent.hovered ? "#e7f5f3" : "#ffffff")
            border.color: parent.visualFocus ? "#399ded" : parent.primary ? color : "#cddbe5"
            border.width: parent.visualFocus ? 2 : 1
        }
        contentItem: RowLayout {
            spacing: 6
            AppIcon {
                visible: symbol !== ""
                symbol: parent.parent.symbol
                tint: caption.color
                size: 16
            }
            Text {
                id: caption
                text: parent.parent.text
                color: parent.parent.primary ? "white" : "#16344a"
                font.pixelSize: 13
                font.weight: Font.DemiBold
                horizontalAlignment: Text.AlignHCenter
                Layout.fillWidth: true
            }
        }
    }

    ActionButton {
        anchors.right: parent.right
        anchors.top: parent.top
        height: 23
        verticalPadding: 0
        horizontalPadding: 8
        symbol: DevVM.frozen ? "lock" : "sliders"
        text: "DEV · " + DevVM.active.length
        primary: DevVM.active.length > 0
        onClicked: panel.toggle()
        ToolTip.visible: hovered
        ToolTip.text: "Development controls (Ctrl+Shift+D)"
    }

    Popup {
        id: tools
        x: Math.round((panel.width - width) / 2)
        y: Math.round((panel.height - height) / 2)
        width: Math.min(510, panel.width - 20)
        height: Math.min(620, panel.height - 24)
        padding: 18
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        Overlay.modal: Rectangle { color: "#60112438" }
        background: Rectangle { color: "#ffffff"; radius: 14; border.color: "#cad8e4" }

        ColumnLayout {
            anchors.fill: parent
            spacing: 12
            RowLayout {
                AppIcon { symbol: DevVM.frozen ? "lock" : "sliders"; size: 22 }
                Label {
                    text: "DEV controls"
                    font.pixelSize: 19
                    font.bold: true
                    color: "#11283c"
                    Layout.fillWidth: true
                }
                Label {
                    text: DevVM.active.length + " / " + DevVM.controls.length + " active"
                    color: "#08766d"
                    font.bold: true
                }
            }
            ScrollView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: availableWidth
                clip: true
                ColumnLayout {
                    width: tools.availableWidth - 12
                    spacing: 6
                    Label {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        text: DevVM.status
                        color: "#455f74"
                        font.pixelSize: 13
                    }
                    Repeater {
                        model: DevVM.controls
                        Switch {
                            id: control
                            required property string modelData
                            readonly property var description: panel.labels[modelData]
                            Layout.fillWidth: true
                            implicitHeight: Math.max(44, title.implicitHeight + 16)
                            enabled: panel.editable
                            hoverEnabled: true
                            text: description[1]
                            checked: DevVM.active.indexOf(modelData) >= 0
                            onClicked: DevVM.setOverride(modelData, checked)
                            background: Rectangle {
                                radius: 8
                                color: control.checked ? "#e1f5f1" : control.hovered ? "#eaf0f6" : "#f5f8fb"
                                border.color: control.visualFocus ? "#2480b4" : "transparent"
                            }
                            indicator: Rectangle {
                                x: control.width - width - 12
                                anchors.verticalCenter: parent.verticalCenter
                                width: 36
                                height: 20
                                radius: 10
                                color: control.checked ? "#08766d" : "#8699aa"
                                Rectangle {
                                    x: control.checked ? 18 : 2
                                    y: 2
                                    width: 16
                                    height: 16
                                    radius: 8
                                    color: "white"
                                }
                            }
                            contentItem: Item {
                                AppIcon {
                                    x: 6
                                    anchors.verticalCenter: parent.verticalCenter
                                    symbol: control.description[0]
                                    tint: control.checked ? "#08766d" : "#49647a"
                                }
                                Text {
                                    id: title
                                    x: 38
                                    width: parent.width - 96
                                    anchors.verticalCenter: parent.verticalCenter
                                    wrapMode: Text.Wrap
                                    text: control.text
                                    color: "#16344a"
                                    font.pixelSize: 14
                                }
                            }
                        }
                    }
                    Label {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        color: "#805017"
                        font.pixelSize: 13
                        text: "Skipping identity requires DEV server approval and marks the attempt as unverified. Login, recording and monitoring stay active."
                    }
                    Label {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        color: deskLive ? "#08766d" : "#455f74"
                        font.pixelSize: 13
                        text: deskLive ? "Desk camera live. Check recording delivery separately."
                            : paperExam ? "Desk camera required. Live status starts during verification."
                            : "Paper exams still require two distinct camera inputs."
                    }
                }
            }
            RowLayout {
                ActionButton {
                    text: "Reset"
                    symbol: "refresh"
                    enabled: panel.editable && DevVM.active.length > 0
                    onClicked: DevVM.reset()
                }
                ActionButton {
                    text: "Enable all"
                    enabled: panel.editable && DevVM.active.length < DevVM.controls.length
                    onClicked: DevVM.enableAll()
                }
                Item { Layout.fillWidth: true }
                ActionButton { text: "Close"; primary: true; onClicked: tools.close() }
            }
        }
    }
}
