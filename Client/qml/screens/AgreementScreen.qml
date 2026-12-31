import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Controls.Basic as Basic

Page {
    id: agreementPage
    readonly property string policyVersion: "modular-v1"
    readonly property var plan: ExamVM.selectedExam.proctoring || ({})
    readonly property bool camera: plan.faceCamera !== "Off"
    readonly property bool audio: plan.microphone !== "Off"
    readonly property bool accountOnly: plan.checkIn === "AccountOnly"
    readonly property string checkInText: accountOnly
        ? qsTr("Sign in with your account. No profile photo or face matching is required.")
        : (plan.checkIn === "ManualOnly" ? qsTr("Your examiner will check you in.") :
           qsTr("The server compares your face with your profile photo and checks live movements. ")
           + (plan.verifySpeech !== false ? qsTr("You may be asked to repeat a phrase. ") : ""))
          + (plan.manualFallback !== false || plan.checkIn === "ManualOnly"
             ? qsTr(" Examiner check-in uses two live photos and may require a fresh photo when the exam opens.") : "")
          + (plan.identity === "VerifiedProfile" ? qsTr(" Your face is checked periodically during the attempt.") : "")
    readonly property string mediaText: [
        !camera ? qsTr("No webcam.") : plan.faceCamera === "RecordOnly" ? qsTr("Camera recording only.") : qsTr("Camera recording and automated review of face presence and objects."),
        !audio ? qsTr("Microphone off.") : plan.microphone === "RecordOnly" ? qsTr("Sound is recorded without speech alerts.") : qsTr("Sound is recorded and speech may be flagged."),
        ExamVM.selectedExam.recordScreen === false ? qsTr("Screen recording off.") : qsTr("Your screen is recorded."),
        plan.deskCamera === "RecordOnly" ? qsTr("Desk recording only.") : plan.deskCamera === "RecordAndAnalyzePaper" ? qsTr("Desk recording with review of paper changes and phones.") : "",
    ].join(" ")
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
                Label { text: "Speech: " + (ExamVM.selectedExam.allowSpeech ? "allowed" : "not allowed") + ". Paper: " + (plan.allowPaper ? "allowed" : "not allowed"); wrapMode: Text.WordWrap; Layout.fillWidth: true }
                Label { text: "Books: " + ((ExamVM.selectedExam.allowedObjects || []).indexOf("book") >= 0 ? "allowed" : "not allowed") + ". Additional laptop: " + ((ExamVM.selectedExam.allowedObjects || []).indexOf("laptop") >= 0 ? "allowed" : "not allowed"); wrapMode: Text.WordWrap; Layout.fillWidth: true }
                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    font.bold: true
                    color: "#122f4d"
                    visible: agreementPage.camera
                    text: ExamVM.selectedExam.correctiveGlassesAllowed === true
                        ? qsTr("You may wear ordinary corrective glasses. Smart glasses and frames with cameras, displays or audio devices are prohibited.")
                        : qsTr("Glasses are prohibited. If you need corrective glasses, contact your examiner before starting. Smart glasses are never allowed.")
                }
                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    visible: agreementPage.camera
                    text: qsTr("Remove or cover all mirrors in your exam area, including those behind you and beside the screen.")
                }
                Label { text: "Phone: " + ((ExamVM.selectedExam.allowedObjects || []).indexOf("cell_phone") >= 0 ? "allowed by this exam’s rules" : "put away before the exam"); wrapMode: Text.WordWrap; Layout.fillWidth: true }
                Label {
                    text: qsTr("Ask your teacher about any materials you are unsure about before starting.")
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                }
                Label {
                    visible: ExamVM.selectedExam.requireDeskCamera === true
                    text: (plan.allowPaper ? qsTr("Keep the full sheet and both hands in view.") : qsTr("Keep the desk in view."))
                          + qsTr(" Check both camera views before starting.")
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
                    text: "<b>Check-in</b><br>" + agreementPage.checkInText +
                          "<br><br><b>Recording and review</b><br>" + agreementPage.mediaText +
                          (ExamVM.selectedExam.recordQuestionActivity ? "<br>Question visits, edits and save times are logged. The activity log excludes keystrokes and answer text." : "") +
                          (ExamVM.selectedExam.estimateGaze ? "<br>Optional gaze calibration estimates where you look. You can skip it." : "") +
                          (plan.checkEnvironment !== false ? "<br><br><b>Device checks</b><br>Apps, displays, virtual environments and focus changes are checked." : "") +
                          (plan.lockdown !== false ? " The exam runs full screen and restricts shortcuts." : "") +
                          "<br><br><b>Your data</b><br>Answers and your agreement are saved on your institution’s server. Your teacher reviews observations separately from grades. " +
                          (agreementPage.camera || ExamVM.selectedExam.recordScreen ? "Recordings may continue for up to five minutes while the server confirms the deadline. Pending uploads are stored on this device until delivery. " : "") +
                          "Ask your examiner about access to your data or alternative arrangements before starting."
                }
            }
        }
        CheckBox {
            id: roomReady
            visible: agreementPage.camera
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
                text: agreementPage.accountOnly ? (agreementPage.camera ? qsTr("Check camera") : qsTr("Continue to exam")) : qsTr("Start verification")
                symbol: "camera"
                enabled: checkAgree.checked && (!agreementPage.camera || roomReady.checked)
                Layout.fillWidth: true
                Layout.preferredHeight: 48
                highlighted: true
                onClicked: agreementPage.accepted(agreementPage.policyVersion)
            }

        }
    }
}
