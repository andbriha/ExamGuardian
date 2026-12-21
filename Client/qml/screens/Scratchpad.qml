import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: panel
    required property bool editable
    required property int attemptId
    signal closeRequested()
    readonly property int limit: 8000
    color: "#ffffff"
    radius: 10
    border.color: "#cbd5e1"

    function focusEditor() { editor.forceActiveFocus() }

    // Reset the document if the view is reused for another attempt.
    onAttemptIdChanged: if (editor) editor.text = ""

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 14
        spacing: 12
        RowLayout {
            Layout.fillWidth: true
            Label {
                text: qsTr("Scratchpad")
                font.bold: true
                font.pixelSize: 17
                color: "#163047"
                Layout.fillWidth: true
            }
            ToolButton {
                text: qsTr("Hide")
                onClicked: panel.closeRequested()
            }
        }
        Label {
            text: qsTr("Visible if screen recording is enabled. Notes are not submitted and disappear when the app closes or the attempt ends.")
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
            color: "#475569"
        }
        ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            TextArea {
                id: editor
                objectName: "scratchpadEditor"
                textFormat: TextEdit.PlainText
                wrapMode: TextEdit.Wrap
                readOnly: !panel.editable
                placeholderText: qsTr("Type your calculations here")
                selectByMouse: true
                font.pixelSize: 16
                inputMethodHints: Qt.ImhNoPredictiveText
                ContextMenu.menu: null
                Keys.priority: Keys.BeforeItem
                Keys.onPressed: event => {
                    if (event.matches(StandardKey.Paste) || event.matches(StandardKey.Copy)
                            || event.matches(StandardKey.Cut)) event.accepted = true
                }
                onTextChanged: {
                    if (length > panel.limit) {
                        const end = Math.max(cursorPosition, length - panel.limit)
                        remove(end - (length - panel.limit), end)
                    }
                }
            }
        }
        Label {
            text: editor.length + " / " + panel.limit
            color: editor.length >= panel.limit ? "#b45309" : "#475569"
            Layout.alignment: Qt.AlignRight
        }
    }
}
