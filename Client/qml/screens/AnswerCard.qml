import QtQuick
import QtQuick.Controls.Basic as Basic

Basic.CheckDelegate {
    id: card
    required property bool multiple
    checkable: true
    // The answer model owns selection, including restored drafts and rejected edits.
    indicator: null
    nextCheckState: function() { return card.checkState }
    Accessible.role: multiple ? Accessible.CheckBox : Accessible.RadioButton
    padding: 16
    leftPadding: 54
    implicitHeight: Math.max(58, implicitContentHeight + topPadding + bottomPadding)
    background: Rectangle {
        radius: 11
        color: card.checked ? "#e2f6f0" : card.hovered ? "#f8fbfe" : "#ffffff"
        border.width: card.checked || card.visualFocus ? 2 : 1
        border.color: card.visualFocus ? "#2587d4" : card.checked ? "#08766d" : "#d5e0eb"
        Rectangle {
            x: 16
            anchors.verticalCenter: parent.verticalCenter
            width: 22
            height: 22
            radius: card.multiple ? 6 : 11
            color: card.checked ? "#08766d" : "white"
            border.color: card.checked ? color : "#94a7bb"
            AppIcon { anchors.centerIn: parent; visible: card.checked; symbol: "check"; tint: "white"; size: 16 }
        }
    }
    contentItem: Text {
        text: card.text
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.pixelSize: 16
        color: "#183550"
        verticalAlignment: Text.AlignVCenter
    }
}
