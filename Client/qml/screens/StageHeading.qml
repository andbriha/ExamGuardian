import QtQuick
import QtQuick.Layouts

RowLayout {
    id: heading
    required property int step
    required property string title
    required property string symbol
    Layout.fillWidth: true
    spacing: 14
    Rectangle {
        implicitWidth: 50
        implicitHeight: 50
        radius: 15
        color: "#d6f3eb"
        AppIcon { anchors.centerIn: parent; symbol: heading.symbol; size: 26 }
    }
    ColumnLayout {
        Layout.fillWidth: true
        spacing: 3
        Text {
            text: qsTr("EXAM SETUP   /   %1 OF 4").arg(heading.step)
            font.pixelSize: 11
            font.letterSpacing: 1.2
            font.bold: true
            color: "#08766d"
        }
        Text {
            text: heading.title
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            font.pixelSize: 24
            font.bold: true
            color: "#122f4d"
        }
    }
}
