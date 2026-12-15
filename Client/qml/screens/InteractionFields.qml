import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ScrollView {
    id: panel
    required property var task
    required property var response
    required property var draft
    signal edited(var values)
    readonly property bool matching: task?.kind === "matching"
    clip: true
    contentWidth: availableWidth

    function change(row, value) {
        const next = Array.from(task.prompts, (_, i) => response?.[i] || "")
        next[row] = value
        edited(next)
    }

    ColumnLayout {
        width: panel.availableWidth
        spacing: 10
        Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            text: panel.matching ? qsTr("Match each item to a different option. All pairs must be correct.")
                                 : qsTr("Use up to 160 characters per answer. Case and extra spaces are ignored.")
        }
        RowLayout {
            visible: panel.draft !== undefined
            Button {
                text: qsTr("Use local draft")
                onClicked: panel.edited(panel.draft)
            }
            Button {
                text: qsTr("Keep server answers")
                onClicked: panel.edited(Array.from(panel.task.prompts, (_, i) => panel.response?.[i] || ""))
            }
        }
        Repeater {
            model: panel.task?.prompts || []
            delegate: ColumnLayout {
                id: row
                required property int index
                required property string modelData
                readonly property string value: panel.response?.[index] || ""
                Layout.fillWidth: true
                Label {
                    Layout.fillWidth: true
                    text: row.modelData
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                }
                Label {
                    Layout.fillWidth: true
                    visible: panel.draft !== undefined
                    text: qsTr("Local draft: %1").arg(panel.draft?.[row.index] || "")
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                }
                TextField {
                    objectName: "answerField" + row.index
                    Layout.fillWidth: true
                    visible: !panel.matching
                    maximumLength: 160
                    text: row.value
                    Accessible.name: row.modelData
                    onTextEdited: panel.change(row.index, text)
                }
                ComboBox {
                    objectName: "matchField" + row.index
                    Layout.fillWidth: true
                    visible: panel.matching
                    Accessible.name: row.modelData
                    model: [qsTr("Choose a match")].concat(Array.from(panel.task?.choices || []))
                    currentIndex: row.value ? model.indexOf(row.value, 1) : 0
                    onActivated: index => panel.change(row.index, index ? model[index] : "")
                }
            }
        }
    }
}
