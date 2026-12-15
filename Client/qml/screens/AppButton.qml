import QtQuick
import QtQuick.Controls.Basic as Basic
import QtQuick.Layouts

Basic.Button {
    id: control
    property string symbol: ""
    property bool destructive: false
    readonly property bool filled: highlighted || checked
    readonly property color ink: !enabled ? "#596b80" : filled ? "white"
                                 : destructive ? "#b42336" : "#163655"
    implicitHeight: 42
    leftPadding: 16
    rightPadding: 16
    font.pixelSize: 14
    font.weight: Font.DemiBold
    background: Rectangle {
        radius: 9
        color: !control.enabled ? "#e3eaf1"
             : control.filled ? (control.down ? "#064f4b" : control.hovered ? "#07665f" : "#08766d")
             : control.down ? "#dae7f2" : control.hovered ? "#edf4fa" : "white"
        border.width: control.visualFocus ? 2 : 1
        border.color: control.visualFocus ? "#3299f4" : control.filled ? color
                     : control.destructive ? "#eabfc5" : "#cbd8e5"
    }
    contentItem: RowLayout {
        spacing: 8
        Item { Layout.fillWidth: true }
        AppIcon {
            visible: control.symbol !== ""
            symbol: control.symbol
            tint: control.ink
            size: 18
        }
        Text {
            text: control.text
            textFormat: Text.PlainText
            font: control.font
            color: control.ink
            elide: Text.ElideRight
        }
        Item { Layout.fillWidth: true }
    }
}
