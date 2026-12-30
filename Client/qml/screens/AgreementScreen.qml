import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Controls.Basic as Basic

Page {
    id: agreementPage
    readonly property string policyVersion: "2026-12-v2"
    signal accepted(string policyVersion)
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
                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    font.bold: true
                    color: "#122f4d"
                    text: ExamVM.selectedExam.correctiveGlassesAllowed === true
                        ? qsTr("You may wear ordinary corrective glasses. Smart glasses and frames with cameras, displays or audio devices are prohibited.")
                        : qsTr("Glasses are prohibited. If you need corrective glasses, contact your examiner before starting. Smart glasses are never allowed.")
                }
                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: qsTr("Remove or cover all mirrors in your exam area, including those behind you and beside the screen.")
                }
                Label { text: "Phone: " + ((ExamVM.selectedExam.allowedObjects || []).indexOf("cell_phone") >= 0 ? "allowed by this exam’s rules" : "put away before the exam"); wrapMode: Text.WordWrap; Layout.fillWidth: true }
                Label {
                    text: qsTr("Confirm allowed materials with your teacher. Check the camera and microphone and close any programs listed during system checks.")
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                }
                Label {
                    visible: ExamVM.selectedExam.requireDeskCamera === true
                    text: qsTr("Paper is allowed. Keep both hands and the entire sheet in the desk recording. Remove phones and private items. During setup you can check hand movement in both previews. If recording analysis is enabled, the server checks samples for phones and new marks. Your teacher can compare head, shoulder and hand movements with paper changes, question numbers and timed actions, even without gaze tracking. These movement cues do not affect your score. The activity log excludes answer and note text.")
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
                Label {
                    visible: ExamVM.selectedExam.allowDigitalScratchpad === true
                    text: qsTr("You can use the built-in scratchpad. Notes are visible if screen recording is enabled. They are not answers and are lost when the app closes or the attempt ends. Enter your answers separately.")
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
                          "After you agree, the client sends camera frames to the server for an identity check and a head-movement challenge. If you request examiner check-in, the examiner receives a front-facing photo and a prompt photo. After early approval, a new photo at opening is compared with the reviewed reference. If the match cannot be confirmed, your examiner reviews the new photo. Recording continues for up to five minutes while the app checks a timeout. It pauses after that and resumes if the server confirms extra time.<br><br>" +
                          "<b>2. Recording</b><br>" +
                          (ExamVM.selectedExam.recordScreen === false ? "Your camera and microphone are used. Screen recording is off. " :
                           "Your camera, microphone and screen are used. ") +
                          (ExamVM.selectedExam.recordQuestionActivity ? "<br><b>Question activity is on.</b> Your teacher can see which question is open, when you edit an answer, request audio or use the scratchpad, and when the server saves a change. This works without gaze calibration or screen recording. The log excludes keystrokes, answer text and note contents. Answers are saved separately.<br>" :
                           ExamVM.selectedExam.requireDeskCamera ? "The desk recording includes question and edit times to help review paper changes. " : "") +
                          (ExamVM.selectedExam.estimateGaze ? "Optional gaze tracking uses camera frames and records approximate gaze and question activity. You may skip calibration. Estimates do not determine your grade. " : "") +
                          "Your teacher can review the evidence and observations. You will see technical messages if a device needs attention.<br><br>" +
                          "<b>3. Device checks</b><br>" +
                          "The client checks running programs, cameras, displays and signs of a virtual environment. It restricts some keyboard shortcuts and records when the exam window loses focus.<br><br>" +
                          "<b>4. Review</b><br>" +
                          "Your teacher reviews automated observations in context. Your answers are scored separately. Automated checks never fail or grade you automatically.<br><br>" +
                          "<b>5. Data protection (GDPR / DSGVO · policy " + agreementPage.policyVersion + ")</b><br>" +
                          "The app temporarily stores pending uploads on this device. Recordings go to your institution’s server for review. Some checks run on this device. When your attempt starts, the server records your agreement and this policy version. You may request an export of your personal data or ask your examiner about a non-proctored alternative before starting."
                }
            }
        }
        CheckBox {
            id: roomReady
            text: qsTr("I have removed or covered mirrors and meet the eyewear rules.")
            font.pixelSize: 14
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
                enabled: checkAgree.checked && roomReady.checked
                Layout.fillWidth: true
                Layout.preferredHeight: 48
                highlighted: true
                onClicked: agreementPage.accepted(agreementPage.policyVersion)
            }

        }
    }
}
