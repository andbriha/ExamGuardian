import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtMultimedia

Dialog {
    id: dialog
    title: qsTr("Check my setup")
    padding: 20
    modal: true
    anchors.centerIn: parent
    width: Math.min(880, parent.width - 24)
    height: Math.min(690, parent.height - 24)
    font.pixelSize: 14
    background: Rectangle { radius: 16; color: "#f8fafc"; border.color: "#cbd5e1" }
    header: Label {
        text: dialog.title
        color: "#152b40"
        font.pixelSize: 23
        font.bold: true
        leftPadding: 20
        topPadding: 16
    }

    property var isBlocked: function(name) { return false }
    property var environmentOverrides: []
    property var mediaDevicesOverride: null
    property string simulatedLighting: ""
    property bool checkMic: true
    property bool checkCamera: true
    property bool checkEnvironment: true
    property bool checkScreen: false
    property bool needsDesk: false
    property bool deskReady: false
    signal checkPair()
    readonly property var probe: mediaDevicesOverride ? mediaDevicesOverride : MediaVM.setupProbe
    readonly property bool screenReady: !checkScreen || probe?.screenReady === true
    property bool previewActive: false

    property bool connectionBusy: false
    property bool connectionOk: false
    property int connectionLatencyMs: 0
    property string connectionMessage: qsTr("Not tested yet.")
    property string lightingQuality: "waiting"
    property bool scanFinishedOnce: false

    readonly property var videoList: mediaDevicesOverride ? (mediaDevicesOverride.videoInputs || []) : devices.videoInputs
    readonly property var audioList: mediaDevicesOverride ? (mediaDevicesOverride.audioInputs || []) : devices.audioInputs
    readonly property string defaultVideoId: mediaDevicesOverride
        ? (mediaDevicesOverride.defaultVideoId || "")
        : devices.defaultVideoInput.id.toString()
    readonly property int primaryVideoIndex: {
        if (!videoList || videoList.length === 0) return -1
        if (defaultVideoId) {
            const idx = videoList.findIndex(d => d.id.toString() === defaultVideoId)
            if (idx >= 0) return idx
        }
        return 0
    }
    readonly property string primaryCameraName: primaryVideoIndex >= 0 ? videoList[primaryVideoIndex].description : ""
    readonly property bool cameraBlocked: primaryVideoIndex >= 0 && isBlocked(primaryCameraName)
    readonly property bool cameraLive: simulatedLighting !== "" || (facePreview.item?.ready === true)
    readonly property bool cameraReady: primaryVideoIndex >= 0 && !cameraBlocked && cameraLive && lightingQuality === "ready"

    readonly property string primaryMicName: {
        if (!audioList || audioList.length === 0) return ""
        if (mediaDevicesOverride) return audioList[0].description || ""
        const defName = devices.defaultAudioInput.description
        return defName || audioList[0].description
    }
    readonly property bool micReady: probe?.microphoneReady === true
    readonly property bool envReady: scanFinishedOnce && !ProcessVM.scanning && ProcessVM.isEnvironmentSafe
    readonly property bool allReady: (!checkEnvironment || envReady) && (!checkCamera || cameraReady) && (!checkMic || micReady) && screenReady && (!needsDesk || deskReady) && !connectionBusy && connectionOk

    function lightingAdvice(code) {
        switch (code) {
        case "ready": return qsTr("Camera stream is live and face lighting is balanced.")
        case "too_dark": return qsTr("Too dark — turn on a front light so your face is clearly visible.")
        case "too_bright": return qsTr("Too bright — reduce direct lamp glare on your face.")
        case "backlit": return qsTr("Strong backlight — move away from a bright window or lamp behind you.")
        default: return qsTr("Waiting for live camera frames…")
        }
    }

    function runAllChecks() {
        ProcessVM.setCameraChecks(checkCamera, "")
        ProcessVM.setTeacherOverrides(dialog.environmentOverrides || [])
        scanFinishedOnce = false
        if (checkEnvironment) ProcessVM.runFullScan()
        connectionBusy = true
        connectionOk = false
        connectionMessage = qsTr("Testing authenticated upload to exam server…")
        if (!mediaDevicesOverride) probe.start(checkScreen, checkMic)
        ExamVM.runConnectionPreflight()
        if (simulatedLighting !== "") lightingQuality = simulatedLighting
    }

    onSimulatedLightingChanged: if (simulatedLighting !== "") lightingQuality = simulatedLighting
    onAboutToShow: {
        previewActive = checkCamera && simulatedLighting === ""
        lightingQuality = simulatedLighting !== "" ? simulatedLighting : "waiting"
        runAllChecks()
    }
    onAboutToHide: { previewActive = false; if (!mediaDevicesOverride) probe.stop() }

    MediaDevices { id: devices }

    Connections {
        target: ProcessVM
        function onScanCompleted() {
            if (dialog.visible) dialog.scanFinishedOnce = true
        }
    }

    Connections {
        target: ExamVM
        function onPreflightFinished(ok, latencyMs, message) {
            dialog.connectionBusy = false
            dialog.connectionOk = ok
            dialog.connectionLatencyMs = latencyMs
            dialog.connectionMessage = message
        }
    }

    Timer {
        interval: 750
        repeat: true
        running: dialog.visible && dialog.previewActive && dialog.simulatedLighting === ""
        onTriggered: {
            if (facePreview.item && facePreview.item.videoSink)
                dialog.lightingQuality = MediaVM.frameLighting(facePreview.item.videoSink)
        }
    }

    component CheckCard: Rectangle {
        id: checkCard
        required property string heading
        required property string detail
        required property string state // "ok" | "busy" | "warn"
        required property string iconName
        Layout.fillWidth: true
        implicitHeight: cardCol.implicitHeight + 22
        radius: 11
        color: state === "ok" ? "#f0fdf4" : state === "warn" ? "#fffbeb" : "#ffffff"
        border.color: state === "ok" ? "#86efac" : state === "warn" ? "#fcd34d" : "#cbd5e1"
        border.width: 1
        Accessible.role: Accessible.StaticText
        Accessible.name: checkCard.heading + " — " + checkCard.detail

        RowLayout {
            id: cardCol
            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 12 }
            spacing: 10
            AppIcon {
                symbol: checkCard.iconName
                size: 20
                tint: checkCard.state === "ok" ? "#15803d" : checkCard.state === "warn" ? "#b45309" : "#366390"
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Label {
                    Layout.fillWidth: true
                    text: checkCard.heading
                    font.bold: true
                    color: "#152b40"
                    wrapMode: Text.WordWrap
                }
                Label {
                    Layout.fillWidth: true
                    text: checkCard.detail
                    color: checkCard.state === "ok" ? "#166534" : checkCard.state === "warn" ? "#92400e" : "#475569"
                    font.pixelSize: 13
                    wrapMode: Text.WordWrap
                }
            }
            Rectangle {
                radius: 10
                color: checkCard.state === "ok" ? "#dcfce7" : checkCard.state === "warn" ? "#fef3c7" : "#e2e8f0"
                implicitWidth: badgeText.implicitWidth + 16
                implicitHeight: badgeText.implicitHeight + 6
                Label {
                    id: badgeText
                    anchors.centerIn: parent
                    font.pixelSize: 12
                    font.bold: true
                    color: checkCard.state === "ok" ? "#166534" : checkCard.state === "warn" ? "#92400e" : "#334155"
                    text: checkCard.state === "ok" ? qsTr("Ready") : checkCard.state === "warn" ? qsTr("Action needed") : qsTr("Checking")
                }
            }
        }
    }

    footer: RowLayout {
        spacing: 10
        Item { Layout.fillWidth: true }
        Button {
            objectName: "rerunSetupChecksBtn"
            text: qsTr("Run checks again")
            enabled: !ProcessVM.scanning && !dialog.connectionBusy
            Layout.bottomMargin: 16
            onClicked: dialog.runAllChecks()
        }
        Button {
            objectName: "closeSetupChecksBtn"
            text: qsTr("Done")
            highlighted: true
            Layout.bottomMargin: 16
            Layout.rightMargin: 20
            onClicked: dialog.close()
        }
    }

    contentItem: ColumnLayout {
        spacing: 12
        Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: "#475569"
            text: qsTr("Device checks stay on this computer. Only test data is sent to measure upload speed. This does not start an attempt.")
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 14

            ColumnLayout {
                Layout.fillWidth: true
                Layout.preferredWidth: 3
                spacing: 8

                CheckCard {
                    visible: dialog.checkEnvironment
                    objectName: "envCheckCard"
                    iconName: "shield"
                    heading: qsTr("Computer environment & displays")
                    state: (!dialog.scanFinishedOnce || ProcessVM.scanning) ? "busy" : (dialog.envReady ? "ok" : "warn")
                    detail: {
                        if (!dialog.scanFinishedOnce || ProcessVM.scanning)
                            return qsTr("Checking running apps, extra monitors and virtual machine settings…")
                        if (dialog.envReady)
                            return qsTr("No restricted background apps, extra monitors or blocked virtual environments detected.")
                        const apps = ProcessVM.suspiciousApps || []
                        if (apps.length > 0)
                            return qsTr("Close restricted apps (including from system tray): %1").arg(apps.join(", "))
                        return ProcessVM.pauseReason || ProcessVM.advice || qsTr("Environment requires attention before starting an exam.")
                    }
                }

                CheckCard {
                    visible: dialog.checkCamera
                    objectName: "cameraCheckCard"
                    iconName: "camera"
                    heading: qsTr("Face camera & lighting")
                    state: {
                        if (dialog.primaryVideoIndex < 0 || dialog.cameraBlocked) return "warn"
                        if (!dialog.cameraLive) return "busy"
                        return dialog.lightingQuality === "ready" ? "ok" : "warn"
                    }
                    detail: {
                        if (dialog.primaryVideoIndex < 0)
                            return qsTr("No webcam detected. Connect a camera and allow camera access in Windows Privacy settings.")
                        if (dialog.cameraBlocked)
                            return qsTr("Virtual camera blocked (%1). Select a physical webcam as your default camera.").arg(dialog.primaryCameraName)
                        return dialog.primaryCameraName + " · " + dialog.lightingAdvice(dialog.lightingQuality)
                    }
                }

                CheckCard {
                    visible: dialog.checkMic
                    objectName: "micCheckCard"
                    iconName: "process"
                    heading: qsTr("Microphone")
                    state: dialog.micReady ? "ok" : "warn"
                    detail: dialog.probe?.microphoneError
                        ? qsTr("Cannot open microphone. Check the default input and microphone permissions.")
                        : dialog.micReady ? qsTr("Sound detected on %1").arg(dialog.primaryMicName)
                        : qsTr("Say a few words. If the level stays low, check mute and permissions.")
                }
                ProgressBar {
                    visible: dialog.checkMic
                    Layout.fillWidth: true
                    value: Math.min(1, (dialog.probe?.peakLevel || 0) * 3)
                    Accessible.name: qsTr("Microphone input level")
                }
                CheckCard {
                    visible: dialog.checkScreen
                    iconName: "shield"
                    heading: qsTr("Screen capture")
                    state: dialog.screenReady ? "ok" : "warn"
                    detail: dialog.screenReady ? qsTr("Local display capture succeeded.")
                        : qsTr("Blank or unavailable. Allow screen capture and retry.")
                }

                CheckCard {
                    objectName: "networkCheckCard"
                    iconName: "server"
                    heading: qsTr("Exam server connection")
                    state: dialog.connectionBusy ? "busy" : (dialog.connectionOk ? "ok" : "warn")
                    detail: dialog.connectionMessage
                }
            }

            Rectangle {
                Layout.fillHeight: true
                visible: dialog.checkCamera
                Layout.preferredWidth: 2
                Layout.fillWidth: true
                radius: 12
                color: "#e8eff7"
                border.color: dialog.cameraReady ? "#15803d" : "#cbd5e1"
                border.width: dialog.cameraReady ? 2 : 1

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 8
                    RowLayout {
                        Layout.fillWidth: true
                        Label {
                            Layout.fillWidth: true
                            text: qsTr("Live face preview")
                            font.bold: true
                            color: "#152b40"
                        }
                        Label {
                            text: dialog.cameraReady ? qsTr("Lighting OK") : (dialog.cameraLive ? qsTr("Adjust light") : qsTr("Preview"))
                            font.pixelSize: 12
                            color: dialog.cameraReady ? "#166534" : "#475569"
                        }
                    }
                    Item {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Label {
                            anchors.centerIn: parent
                            width: parent.width - 16
                            visible: !facePreview.active
                            horizontalAlignment: Text.AlignHCenter
                            wrapMode: Text.WordWrap
                            color: "#334e68"
                            text: dialog.primaryVideoIndex < 0
                                ? qsTr("Connect a physical webcam to preview your framing and lighting.")
                                : (dialog.cameraBlocked
                                    ? qsTr("Switch your default Windows camera to a physical webcam.")
                                    : qsTr("Center your face and shoulders at eye level."))
                        }
                        Loader {
                            id: facePreview
                            anchors.fill: parent
                            active: dialog.visible && dialog.previewActive && !dialog.mediaDevicesOverride
                                    && dialog.primaryVideoIndex >= 0 && !dialog.cameraBlocked
                            sourceComponent: CameraPreview {
                                device: dialog.videoList[dialog.primaryVideoIndex]
                            }
                        }
                    }
                    Button {
                        Layout.fillWidth: true
                        objectName: "checkCameraPairButton"
                        visible: dialog.needsDesk
                        text: dialog.deskReady ? qsTr("Two cameras checked") : qsTr("Check two cameras")
                        Accessible.name: text
                        onClicked: { dialog.close(); dialog.checkPair() }
                    }
                }
            }
        }
        Label {
            objectName: "setupSummaryLabel"
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            font.bold: true
            color: dialog.allReady ? "#047857" : "#92400e"
            text: dialog.allReady
                ? qsTr("Your device is ready for check-in. No video was recorded or uploaded during this rehearsal.")
                : qsTr("Check the highlighted items, then select Run checks again.")
        }
    }
}
