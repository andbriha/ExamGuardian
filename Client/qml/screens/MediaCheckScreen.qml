import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtMultimedia

Page {
    id: mediaPage
    required property var preview
    signal mediaCheckPassed()

    background: Rectangle { color: "#f3f6fa" }

    // Screen states
    // 0: Initialization
    // 1: Virtual camera error
    // 2: Waiting for server / Fetching task
    // 3: Executing task
    // 5: Success
    // 6: Error state (requires retry)
    property string audioStatus: "Microphone: waiting"
    property string syllables: ""
    property bool pronunciationPlaying: false
    property int step: 0
    property int actionNumber: 0
    property int totalActions: 3
    property string serverInstruction: ""
    property string verificationPhase: "prepare"
    property string errorMessage: ""
    property string progressHint: "Look straight at the camera"

    Timer {
        id: autoProceedTimer
        interval: 1200
        repeat: false
        running: false
        onTriggered: {
            if (mediaPage.StackView.status !== StackView.Active) return
            if (ExamVM.selectedExam.requireDeskCamera && !preview.deskReady) {
                step = 6
                errorMessage = qsTr("No live desk video. Reconnect both checked cameras before continuing.")
                progressHint = ""
                return
            }
            mediaPage.mediaCheckPassed()
        }
    }

    Connections {
        enabled: mediaPage.StackView.status === StackView.Active || mediaPage.StackView.status === StackView.Activating
        target: MediaVM
        function onSyllablesChanged(value) { syllables = value }
        function onPronunciationPlayingChanged(value) { pronunciationPlaying = value }
        function onVerificationAudioStatus(message) { audioStatus = message }
        function onVerificationProgress(current, total) { actionNumber = current; totalActions = total }

        function onVerificationError(message) { step = 6; errorMessage = message; progressHint = "" }
        function onVerificationPhaseChanged(phase) { verificationPhase = phase }
        function onInstructionReceived(instruction) {
            verificationPhase = "prepare"
            serverInstruction = instruction
            errorMessage = ""
            progressHint = "First look straight ahead and relax your face. Wait for the prompt."
            step = 3 // Challenge mode
        }

        function onCheckResult(passed, message) {
            if (passed) {
                step = 5 // Success
                errorMessage = ""
                progressHint = message + " Proceeding to the exam..."
                autoProceedTimer.start()
            } else {
                progressHint = message
            }
        }

        function onProgressUpdated(hint) {
            progressHint = hint
        }
    }

    Component.onDestruction: MediaVM.stopVerificationSession()

    Component.onCompleted: {
        const camName = preview.startPreview(videoOutput)
        if (MediaVM.isVirtualCamera(camName)) {
            step = 1
        } else {
            step = 2
            MediaVM.setVideoSink(videoOutput.videoSink)
            MediaVM.startVerificationSession()
        }
    }

    ColumnLayout {
        anchors.centerIn: parent
        width: Math.min(640, parent.width - 40)
        spacing: 15

        StageHeading { step: 4; title: qsTr("Identity verification"); symbol: "camera" }

        // Video block
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(300, mediaPage.height * 0.34)
            color: "#122f4d"
            radius: 8
            clip: true

            VideoOutput {
                id: videoOutput
                anchors.fill: parent
                fillMode: VideoOutput.PreserveAspectCrop
                visible: step !== 1 // Hide if a virtual camera is detected
            }

            // Instruction or status overlay
            Rectangle {
                anchors.bottom: parent.bottom
                anchors.left: parent.left
                anchors.right: parent.right
                height: 60
                color: "#da122f4d"
                visible: step === 3

                Label {
                    anchors.centerIn: parent
                    width: parent.width - 24
                    wrapMode: Text.WordWrap
                    horizontalAlignment: Text.AlignHCenter
                    text: "Step " + actionNumber + " of " + totalActions + " · " + (verificationPhase === "prepare" ? "Calibration: look straight ahead" : verificationPhase === "return" ? "Finishing: face forward again" : verificationPhase === "hold" ? "Movement detected: hold for a moment longer" : "Complete the challenge below")
                    color: "#FFEB3B"
                    font.pixelSize: 16
                    font.bold: true
                }
            }
        }

        ProgressBar {
            Layout.fillWidth: true
            from: 0; to: totalActions
            value: step === 5 ? totalActions : Math.max(0, actionNumber - 1)
            visible: step === 3 || step === 5
        }
        Label {
            Layout.fillWidth: true
            text: serverInstruction
            visible: step === 3
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            font.pixelSize: 19
            font.bold: true
            color: "#164E63"
        }

        AppButton {
            symbol: "play"
            Layout.alignment: Qt.AlignHCenter
            visible: step === 3 && syllables.length > 0
            enabled: !pronunciationPlaying
            text: pronunciationPlaying ? "Listen…" : "Listen to pronunciation · " + syllables
            onClicked: MediaVM.playPronunciation()
        }
        Label {
            Layout.fillWidth: true
            visible: step === 3 && syllables.length > 0
            text: "MA /ma/ · MI /mi/ · MU /mu/ — sounds, not letter names. Repeat after the sample and pause."
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            color: "#546E7A"
        }

        // Verification error banner
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: visible ? Math.max(76, errorDetails.implicitHeight + 24) : 0
            visible: step === 6
            color: "#FFEBEE"
            border.color: "#EF9A9A"
            radius: 8
            clip: true

            RowLayout {
                anchors.fill: parent
                anchors.margins: 12
                spacing: 10

                Text {
                    text: "✕"
                    font.pixelSize: 18
                    font.bold: true
                    color: "#C62828"
                }

                Text {
                    id: errorDetails
                    Layout.fillWidth: true
                    text: errorMessage
                    color: "#B71C1C"
                    font.pixelSize: 14
                    wrapMode: Text.WordWrap
                }

                AppButton {
                    text: qsTr("Try again")
                    symbol: "refresh"
                    onClicked: {
                        step = 2
                        actionNumber = 0
                        errorMessage = ""
                        MediaVM.startVerificationSession()
                    }
                }
            }
        }

        // Virtual camera warning
        Label {
            visible: step === 1
            text: "Select a physical camera to continue."
            color: "#D32F2F"
            font.bold: true
            Layout.alignment: Qt.AlignHCenter
        }

        // Hint banner (progress hint)
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: visible ? Math.max(76, progressLabel.implicitHeight + 24) : 0
            visible: progressHint.length > 0 && step !== 1
            color: step === 5 ? "#E8F5E9" : "#FFF8E1"
            border.color: step === 5 ? "#81C784" : "#FFD54F"
            radius: 8
            clip: true

            Label {
                id: progressLabel
                anchors.centerIn: parent
                width: parent.width - 24
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                text: (step === 5 ? "" : "💡 ") + progressHint
                color: step === 5 ? "#2E7D32" : "#F57F17"
                font.pixelSize: 14
                font.bold: true
            }
        }

        Label {
            Layout.fillWidth: true
            text: step === 2 ? "Connecting verification…" : "Frames and audio are analyzed automatically. No button presses are needed."
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            color: "#546E7A"
            visible: step === 2 || step === 3
        }
        Label {
            Layout.fillWidth: true
            text: mediaPage.audioStatus
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            color: "#546E7A"
            visible: step === 3
        }
    }
}
