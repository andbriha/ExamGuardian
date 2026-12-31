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
    // 7: Verified, waiting for a fresh server-approved face check at opening
    // 8: Camera exposure preflight, before verification or optional gaze calibration
    // 9: Local desk preview and framing check for paper exams only
    // 10: Manual examiner check-in prompt and live capture
    // 11: Waiting for examiner check-in decision (or scheduled open after approval)
    readonly property var plan: ExamVM.selectedExam.proctoring || ({})
    readonly property bool accountOnly: plan.checkIn === "AccountOnly"
    readonly property bool directManual: plan.checkIn === "ManualOnly" ||
        (ExamVM.selectedExam.hasReferencePhoto === false && plan.manualFallback === true)
    function proceedAfterPreview() {
        if (accountOnly) {
            updateCountdown()
            step = remaining > 0 ? 7 : 5
            progressHint = qsTr("Camera ready. Account sign-in confirmed.")
            if (step === 5) autoProceedTimer.start()
        } else if (directManual) {
            step = 6
            errorMessage = qsTr("Your examiner can check you in using two live photos.")
            manualFallbackAvailable = true
        } else {
            MediaVM.startVerificationSession(plan.verifySpeech !== false)
        }
    }
    property int failedAttempts: 0
    property bool manualFallbackAvailable: false
    property int manualRequestId: 0
    property string manualPrompt: ""
    property string manualCode: ""
    property string manualNote: ""
    property string manualStatus: ""
    property bool manualBusy: false
    property bool manualApprovedWaiting: false

    function isServiceUnavailable(message) {
        const lower = (message || "").toLowerCase()
        return lower.indexOf("unavailable") >= 0 || lower.indexOf("timeout") >= 0
            || lower.indexOf("503") >= 0 || lower.indexOf("connection") >= 0
            || lower.indexOf("unreachable") >= 0 || lower.indexOf("failed to connect") >= 0
    }
    property string light: "waiting"
    property bool checkingLight: false
    Timer {
        interval: 4000
        running: mediaPage.checkingLight
        onTriggered: {
            mediaPage.checkingLight = false
            mediaPage.overrideLight = true
            mediaPage.light = "unavailable"
        }
    }
    property bool overrideLight: false
    property bool cameraTimeout: false
    Timer { interval: 6000; running: mediaPage.step === 8; onTriggered: mediaPage.cameraTimeout = true }
    property int stableFrames: 0
    property string previousLight: ""
    readonly property bool usesGaze: ExamVM.selectedExam.estimateGaze === true
    readonly property var lightingHints: ({
        waiting: "Waiting for a fresh camera frame…",
        too_dark: "Too dark. Turn on a lamp in front of you and make sure both eyes are visible.",
        too_bright: "Too bright. Move the lamp farther away or reduce glare on your glasses.",
        backlit: "Strong backlight. Face the window or close the blinds behind you.",
        too_blurry: "The image is blurred. Clean the lens and let the camera focus.",
        face_too_small: "Move closer so your face fills the centre of the preview.",
        no_face: "Centre your face in the preview. Check that your eyes are visible.",
        multiple_faces: "Only one person should be in the camera view.",
        ready: "Lighting looks suitable. Keep your face evenly lit.",
        unavailable: "Could not check the face image. Retry or proceed to identity verification."
    })

    function beginVerification() {
        step = 2
        checkingLight = false
        if (usesGaze) {
            mainWindow.showFullScreen()
            calibration.active = true
        } else mediaPage.proceedAfterPreview()
    }
    function checkLighting() {
        if (usesGaze) {
            checkingLight = true
            MediaVM.checkFaceLighting()
        } else beginVerification()
    }
    Timer {
        interval: 400
        repeat: true
        running: mediaPage.step === 8 && !mediaPage.checkingLight && !mediaPage.overrideLight
        onTriggered: {
            const reading = MediaVM.lightingStatus()
            mediaPage.stableFrames = reading === mediaPage.previousLight ? mediaPage.stableFrames+1 : 1
            mediaPage.previousLight = reading
            if (mediaPage.stableFrames < 3) return
            mediaPage.light = reading
            // Account-only exams use a local preview. The student confirms framing.
            if (reading === "ready" && !mediaPage.accountOnly) mediaPage.checkLighting()
        }
    }

    property double remaining: 0
    function updateCountdown() {
        remaining = Math.max(0, Math.ceil((Date.parse(ExamVM.selectedExam.scheduledStartTime) - ExamVM.catalogTimeMs()) / 1000))
        if (accountOnly && step === 7 && remaining <= 0) {
            step = 5
            autoProceedTimer.start()
        }
    }
    Timer { running: step === 7 || (step === 11 && manualApprovedWaiting); interval: 1000; repeat: true; onTriggered: mediaPage.updateCountdown() }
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
            if (mediaPage.StackView.view && mediaPage.StackView.status !== StackView.Active) return
            if (mediaPage.accountOnly && MediaVM.lightingStatus() === "waiting") {
                mediaPage.step = 8
                mediaPage.light = "waiting"
                mediaPage.overrideLight = false
                mediaPage.cameraTimeout = true
                return
            }
            if (ExamVM.selectedExam.requireDeskCamera && !preview?.deskReady) {
                step = 6
                errorMessage = qsTr("No live desk video. Reconnect both checked cameras before continuing.")
                progressHint = ""
                return
            }
            mediaPage.mediaCheckPassed()
        }
    }

    Connections {
        enabled: !mediaPage.StackView.view || mediaPage.StackView.status === StackView.Active || mediaPage.StackView.status === StackView.Activating
        target: MediaVM
        function onLightingChecked(quality) {
            if (step !== 8 || !checkingLight) return
            checkingLight = false
            if (quality === "ready") { mediaPage.beginVerification(); return }
            light = quality === "waiting" ? "unavailable" : quality
            overrideLight = true
        }
        function onSyllablesChanged(value) { syllables = value }
        function onPronunciationPlayingChanged(value) { pronunciationPlaying = value }
        function onVerificationAudioStatus(message) { audioStatus = message }
        function onVerificationProgress(current, total) { actionNumber = current; totalActions = total }

        function onVerificationError(message) {
            autoProceedTimer.stop()
            step = 6
            errorMessage = message
            progressHint = ""
            failedAttempts++
            if (plan.manualFallback !== false && (failedAttempts >= 2 || isServiceUnavailable(message)))
                manualFallbackAvailable = true
        }
        function onManualCheckInPrepared(requestId, promptText, code) {
            manualBusy = false
            manualRequestId = requestId
            manualPrompt = promptText
            manualCode = code
            manualStatus = ""
            manualApprovedWaiting = false
            step = 10
        }
        function onManualCheckInPending(requestId) {
            manualBusy = false
            manualRequestId = requestId
            manualStatus = qsTr("Waiting for examiner approval…")
            step = 11
        }
        function onManualCheckInWaitingRoom(reviewerNotes) {
            manualBusy = false
            manualApprovedWaiting = true
            updateCountdown()
            manualStatus = reviewerNotes
                ? qsTr("Approved by examiner (%1). Waiting for the scheduled start…").arg(reviewerNotes)
                : qsTr("Approved by examiner. Waiting for the scheduled start…")
            step = 11
        }
        function onManualCheckInApproved(reviewerNotes) {
            manualBusy = false
            manualApprovedWaiting = false
            step = 5
            errorMessage = ""
            progressHint = (reviewerNotes ? qsTr("Examiner approved check-in: %1. ").arg(reviewerNotes) : qsTr("Examiner approved check-in. "))
                + qsTr("Proceeding to the exam...")
            autoProceedTimer.start()
        }
        function onManualCheckInDenied(message) {
            manualBusy = false
            manualApprovedWaiting = false
            manualRequestId = 0
            step = 6
            errorMessage = qsTr("Manual check-in denied: %1").arg(message)
            progressHint = ""
            manualFallbackAvailable = true
        }
        function onManualCheckInError(message) {
            manualBusy = false
            if (step === 11 && remaining <= 0) manualApprovedWaiting = false
            if (step === 10 || step === 11) {
                manualStatus = message
            } else {
                step = 6
                errorMessage = message
                progressHint = ""
            }
        }
        function onVerificationPhaseChanged(phase) {
            verificationPhase = phase
            if (phase === "lobby") {
                updateCountdown()
                step = 7
            }
        }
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

    Component.onDestruction: {
        MediaVM.stopVerificationSession()
        MediaVM.cancelManualCheckIn()
    }

    Component.onCompleted: {
        const camName = preview.startPreview(videoOutput)
        if (plan.checkEnvironment !== false && MediaVM.isVirtualCamera(camName) && ExamVM.environmentOverrides.indexOf("camera") < 0) {
            step = 1
        } else {
            MediaVM.setVideoSink(videoOutput.videoSink)
            mainWindow.gazeModel = null
            step = ExamVM.selectedExam.requireDeskCamera ? 9 : 8
        }
    }

    Loader {
        id: calibration
        anchors.fill: parent
        z: 100
        active: false
        sourceComponent: GazeCalibration {
            onCompleted: model => {
                mainWindow.gazeModel = model
                calibration.active = false
                mainWindow.showNormal()
                mediaPage.proceedAfterPreview()
            }
        }
    }

    Loader {
        id: deskCheck
        anchors.fill: parent
        active: mediaPage.step === 9
        sourceComponent: DeskCheck {
            capture: mediaPage.preview
            requestedHands: ExamVM.selectedExam.deskCheckHands || 0
            onConfirmed: mediaPage.step = 8
        }
    }

    ColumnLayout {
        anchors.centerIn: parent
        visible: mediaPage.step !== 9
        width: Math.min(640, parent.width - 40)
        spacing: 15

        StageHeading { step: 4; title: mediaPage.step === 8 ? "Camera lighting" : mediaPage.step === 7 ? qsTr("Waiting room") : (mediaPage.step === 10 || mediaPage.step === 11) ? qsTr("Examiner check-in") : mediaPage.accountOnly ? qsTr("Camera setup") : mediaPage.directManual ? qsTr("Examiner check-in") : qsTr("Identity verification"); symbol: "camera" }

        Label {
            visible: mediaPage.step === 7
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            font.pixelSize: 22
            font.bold: true
            color: "#102b43"
            text: remaining > 0 ? qsTr("Exam starts in %1:%2")
                  .arg(Math.floor(remaining / 60)).arg(String(remaining % 60).padStart(2, "0"))
                  : mediaPage.accountOnly ? qsTr("Opening exam…") : qsTr("Final identity check · Look at the camera")
        }
        Label {
            visible: mediaPage.step === 7
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            text: mediaPage.accountOnly ? qsTr("Keep the app open. Your exam will start at the scheduled time.") : qsTr("The camera checks your presence periodically. Questions will open automatically after the final check. Closing the app requires verification again.")
        }

        // Video block
        Rectangle {
            id: mainFacePanel
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(300, mediaPage.height * 0.34)
            color: "#122f4d"
            radius: 8
            clip: true

            VideoOutput {
                id: videoOutput
                parent: deskCheck.item ? deskCheck.item.facePanel : mainFacePanel
                anchors.fill: parent
                fillMode: VideoOutput.PreserveAspectFit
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

        ColumnLayout {
            visible: step === 8
            Layout.fillWidth: true
            spacing: 10
            Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: "Use soft light from the front. Both eyes and the outline of your face should be clear, without glare or deep shadows."
                color: "#334e68"
                font.pixelSize: 15
            }
            Label {
                Layout.fillWidth: true
                padding: 12
                wrapMode: Text.WordWrap
                text: checkingLight ? "Checking exposure on your face…" : lightingHints[light] || lightingHints.unavailable
                color: light === "ready" ? "#11665e" : light === "waiting" || checkingLight ? "#234460" : "#89430b"
                background: Rectangle { radius: 10; color: light === "waiting" || checkingLight ? "#e4eff7" : "#fff1dc" }
            }
            RowLayout {
                visible: !checkingLight && (light !== "waiting" || cameraTimeout)
                AppButton {
                    highlighted: true
                    text: "Check again"
                    onClicked: { if (overrideLight) mediaPage.checkLighting(); else { stableFrames = 0; light = "waiting" } }
                }
                AppButton {
                    enabled: mediaPage.previousLight !== "waiting" && mediaPage.light !== "waiting"
                    text: mediaPage.accountOnly ? qsTr("My face is visible") : qsTr("Continue anyway")
                    onClicked: {
                        if (MediaVM.lightingStatus() === "waiting") { mediaPage.light = "waiting"; return }
                        if (mediaPage.accountOnly && mediaPage.usesGaze && !mediaPage.overrideLight)
                            mediaPage.checkLighting()
                        else mediaPage.beginVerification()
                    }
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
            color: mediaPage.directManual ? "#e4eff7" : "#FFEBEE"
            border.color: mediaPage.directManual ? "#bdd5e6" : "#EF9A9A"
            radius: 8
            clip: true

            RowLayout {
                anchors.fill: parent
                anchors.margins: 12
                spacing: 10

                Text {
                    visible: !mediaPage.directManual
                    text: "✕"
                    font.pixelSize: 18
                    font.bold: true
                    color: "#C62828"
                }

                Text {
                    id: errorDetails
                    Layout.fillWidth: true
                    text: errorMessage
                    color: mediaPage.directManual ? "#234460" : "#B71C1C"
                    font.pixelSize: 14
                    wrapMode: Text.WordWrap
                }

                AppButton {
                    visible: !mediaPage.directManual || (ExamVM.selectedExam.requireDeskCamera && !preview?.deskReady)
                    text: qsTr("Try again")
                    symbol: "refresh"
                    onClicked: {
                        if (ExamVM.selectedExam.requireDeskCamera && !preview?.deskReady) {
                            step = 9
                            return
                        }
                        step = 2
                        progressHint = ""
                        actionNumber = 0
                        errorMessage = ""
                        mediaPage.proceedAfterPreview()
                    }
                }

                AppButton {
                    objectName: "manualCheckInBtn"
                    visible: mediaPage.manualFallbackAvailable
                    enabled: !mediaPage.manualBusy
                    text: mediaPage.manualBusy ? qsTr("Preparing…") : qsTr("Face camera & request examiner check-in")
                    onClicked: {
                        mediaPage.manualBusy = true
                        mediaPage.manualStatus = ""
                        MediaVM.prepareManualCheckIn(ExamVM.selectedExam.policyVersion || 1)
                    }
                }
            }
        }

        ColumnLayout {
            visible: step === 10
            Layout.fillWidth: true
            spacing: 10

            Label {
                Layout.fillWidth: true
                padding: 12
                wrapMode: Text.WordWrap
                font.pixelSize: 15
                font.bold: true
                color: "#122f4d"
                text: mediaPage.manualPrompt
                background: Rectangle { radius: 10; color: "#e4eff7"; border.color: "#94b8d7" }
            }

            Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: "#475569"
                font.pixelSize: 13
                text: qsTr("Your front-facing photo is ready. Follow the prompt and send both photos. At opening, the app may send one more camera frame. Keep documents out of view.")
            }

            TextField {
                objectName: "manualCheckInNote"
                Layout.fillWidth: true
                maximumLength: 500
                text: mediaPage.manualNote
                onTextChanged: mediaPage.manualNote = text
                placeholderText: qsTr("Optional note for examiner (e.g. glasses glare, dim lighting, webcam focus)")
                enabled: !mediaPage.manualBusy
            }

            Label {
                visible: mediaPage.manualStatus.length > 0
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: "#b91c1c"
                text: mediaPage.manualStatus
            }

            RowLayout {
                spacing: 10
                AppButton {
                    objectName: "submitManualCheckInBtn"
                    highlighted: true
                    enabled: !mediaPage.manualBusy && mediaPage.manualRequestId > 0
                    text: mediaPage.manualBusy ? qsTr("Sending…") : qsTr("Capture prompt & send both photos")
                    onClicked: {
                        mediaPage.manualBusy = true
                        mediaPage.manualStatus = ""
                        MediaVM.submitManualCheckIn(mediaPage.manualRequestId, mediaPage.errorMessage, mediaPage.manualNote)
                    }
                }
                AppButton {
                    text: qsTr("Back")
                    enabled: !mediaPage.manualBusy
                    onClicked: {
                        MediaVM.cancelManualCheckIn()
                        mediaPage.manualRequestId = 0
                        mediaPage.step = 6
                    }
                }
            }
        }

        ColumnLayout {
            visible: step === 11
            Layout.fillWidth: true
            spacing: 10

            Label {
                Layout.fillWidth: true
                padding: 12
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                font.pixelSize: 15
                font.bold: true
                color: mediaPage.manualApprovedWaiting ? "#166534" : "#122f4d"
                text: mediaPage.manualStatus.length > 0 ? mediaPage.manualStatus : qsTr("Waiting for examiner approval…")
                background: Rectangle {
                    radius: 10
                    color: mediaPage.manualApprovedWaiting ? "#dcfce7" : "#e4eff7"
                    border.color: mediaPage.manualApprovedWaiting ? "#86efac" : "#94b8d7"
                }
            }

            Label {
                visible: mediaPage.manualApprovedWaiting && mediaPage.remaining > 0
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                font.pixelSize: 20
                font.bold: true
                color: "#102b43"
                text: qsTr("Exam opens in %1:%2")
                      .arg(Math.floor(mediaPage.remaining / 60))
                      .arg(String(mediaPage.remaining % 60).padStart(2, "0"))
            }

            Label {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                color: "#475569"
                text: qsTr("Check-in code: %1 · Keep this window open. Keep your face visible. At opening, your new photo may need examiner review.").arg(mediaPage.manualCode)
            }

            AppButton {
                objectName: "cancelManualCheckInBtn"
                Layout.alignment: Qt.AlignHCenter
                text: qsTr("Cancel request")
                onClicked: {
                    MediaVM.cancelManualCheckIn()
                    mediaPage.manualRequestId = 0
                    mediaPage.manualApprovedWaiting = false
                    mediaPage.step = 6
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
            visible: progressHint.length > 0 && step !== 1 && step !== 6 && step !== 8 && step !== 10 && step !== 11
            color: (step === 5 || step === 7) ? "#E8F5E9" : "#FFF8E1"
            border.color: (step === 5 || step === 7) ? "#81C784" : "#FFD54F"
            radius: 8
            clip: true

            Label {
                id: progressLabel
                anchors.centerIn: parent
                width: parent.width - 24
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                text: (step === 5 ? "" : "💡 ") + progressHint
                color: (step === 5 || step === 7) ? "#2E7D32" : "#F57F17"
                font.pixelSize: 14
                font.bold: true
            }
        }

        Label {
            Layout.fillWidth: true
            text: step === 2 ? "Connecting verification…" : plan.verifySpeech === false ? qsTr("Follow the camera prompts. The microphone is off during check-in.") : "Frames and audio are analyzed automatically. No button presses are needed."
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
            visible: step === 3 && plan.verifySpeech !== false
        }
    }
}
