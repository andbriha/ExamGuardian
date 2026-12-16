import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Controls.Basic as Basic

Page {
    id: agreementPage
    signal accepted()
    palette.windowText: "#233f59"

    background: Rectangle { color: "#f3f6fa" }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 24
        spacing: 16
        StageHeading { step: 3; title: qsTr("Exam rules and consent"); symbol: "notes" }

        Basic.ScrollView {
            id: agreementScroll
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: availableWidth
            clip: true
            Basic.ScrollBar.vertical.policy: Basic.ScrollBar.AsNeeded

            ColumnLayout {
                width: agreementScroll.availableWidth - 16
                spacing: 12

                Label {
                    Layout.fillWidth: true
                    text: qsTr("Server: %1").arg(ExamVM.serverUrl)
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    color: "#526b83"
                }
                Label {
                    text: qsTr("Rules for this exam")
                    font.pixelSize: 18
                    font.bold: true
                    color: "#122f4d"
                }
                Label { text: "Speech: " + (ExamVM.selectedExam.allowSpeech ? "allowed" : "flagged for review") + ". Head movements: " + (ExamVM.selectedExam.flagHeadMovement ? "flagged" : "not flagged"); wrapMode: Text.WordWrap; Layout.fillWidth: true }
                Label { text: "Books: " + ((ExamVM.selectedExam.allowedObjects || []).indexOf("book") >= 0 ? "allowed" : "flagged") + ". Additional laptop: " + ((ExamVM.selectedExam.allowedObjects || []).indexOf("laptop") >= 0 ? "allowed" : "flagged"); wrapMode: Text.WordWrap; Layout.fillWidth: true }
                Label { text: "Phone: " + ((ExamVM.selectedExam.allowedObjects || []).indexOf("cell_phone") >= 0 ? "allowed by this exam’s rules" : "put away before the exam"); wrapMode: Text.WordWrap; Layout.fillWidth: true }
                Label {
                    text: qsTr("Confirm allowed materials with your teacher. Check the camera and microphone and close any programs listed during system checks.")
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                }
                Label {
                    visible: ExamVM.selectedExam.requireDeskCamera === true
                    text: qsTr("Paper is allowed. Your second camera records your desk during the exam. Keep both hands and the entire sheet visible. Remove phones and private items. Your instructor can review the desk video.")
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
                Label {
                    visible: ExamVM.selectedExam.allowDigitalScratchpad === true
                    text: qsTr("You can use the built-in scratchpad. Notes are visible on the screen recording. They are not answers and are lost when the app closes or the attempt ends. Enter your answers separately.")
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
                Label {
                    Layout.fillWidth: true
                    background: Rectangle { color: "white"; radius: 12; border.color: "#ccdae7" }
                    padding: 18
                    color: "#233f59"
                    font.pixelSize: 14
                    wrapMode: Text.Wrap
                    textFormat: Text.RichText
                    text: "<b>1. Identity verification</b><br>" +
                          "After you agree, the client sends camera frames to the server for an identity check and a head-movement challenge.<br><br>" +
                          "<b>2. Recording</b><br>" +
                          "The client records your camera, microphone and screen during the exam. Your teacher can review the evidence and observations. You will see technical messages if a device needs attention.<br><br>" +
                          "<b>3. Device checks</b><br>" +
                          "The client checks running programs, cameras, displays and signs of a virtual environment. It restricts some keyboard shortcuts and records when the exam window loses focus.<br><br>" +
                          "<b>4. Review</b><br>" +
                          "Your teacher reviews automated observations in context. Your answers are scored separately."
                }
            }
        }
        CheckBox {
            id: checkAgree
            text: "I understand the terms, grant permissions and agree"
            font.pixelSize: 14
        }

        RowLayout {
            Layout.fillWidth: true
            AppButton {
                text: "Decline and exit"
                Layout.preferredHeight: 48
                destructive: true
                onClicked: Qt.quit()
            }
            AppButton {
                text: qsTr("Start verification")
                symbol: "camera"
                enabled: checkAgree.checked
                Layout.fillWidth: true
                Layout.preferredHeight: 48
                highlighted: true
                onClicked: agreementPage.accepted()
            }

        }
    }
}
