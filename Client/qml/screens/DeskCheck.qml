import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: desk
    required property var capture
    signal confirmed()
    readonly property bool live: capture.deskReady
    property string lighting: "waiting"
    property bool blocked: false
    property bool sawHands: false
    property bool sawSheet: false
    property int hands: -1
    property string paper: "waiting"
    property int samples: 0
    property bool timeout: false

    Binding { target: desk.capture; property: "deskPreview"; value: surface }
    Component.onDestruction: MediaVM.resetDeskSample()
    onLiveChanged: if (!live) reset()

    function reset() {
        MediaVM.resetDeskSample()
        samples = 0
        hands = -1
        paper = "waiting"
        sawHands = sawSheet = blocked = framing.checked = timeout = false
        lighting = "waiting"
        if (live) fallback.restart()
    }

    Timer {
        id: fallback
        interval: 6500
        running: desk.live
        onTriggered: desk.timeout = true
    }
    Timer {
        interval: 500
        running: desk.live
        repeat: true
        onTriggered: MediaVM.sampleDesk(desk.capture.deskSink, true)
    }
    Connections {
        target: MediaVM
        function onDeskAnalyzed(sample) {
            if (!desk.live || !sample.light) return
            desk.samples++
            desk.lighting = sample.light
            if (sample.blocked && !desk.blocked) framing.checked = false
            desk.blocked = sample.blocked
            desk.paper = sample.paper
            desk.hands = sample.hands
            if (desk.blocked) {
                desk.sawHands = desk.sawSheet = false
                return
            }
            // Students can show the sheet and their palms in separate frames.
            desk.sawSheet = desk.sawSheet || desk.paper === "visible"
            desk.sawHands = desk.sawHands || desk.hands >= 2
        }
    }

    ColumnLayout {
        anchors.centerIn: parent
        width: Math.min(720, parent.width - 36)
        spacing: 10
        StageHeading { step: 4; title: qsTr("Desk camera check"); symbol: "camera" }
        Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: "#334e68"
            text: qsTr("Mount the camera above the side opposite your writing hand. Tilt it down. Show the entire page first, then hold both open hands beside it for a moment.")
        }
        Rectangle {
            id: surface
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(340, desk.height * 0.39)
            color: "#122f4d"
            radius: 8
        }
        Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            padding: 10
            color: !desk.blocked && desk.lighting === "ready" ? "#065f55" : "#89430b"
            background: Rectangle { radius: 8; color: !desk.blocked && desk.lighting === "ready" ? "#dcf5ee" : "#fff1dc" }
            text: {
                if (desk.live && desk.timeout && !desk.samples) return qsTr("Automatic checks unavailable. Inspect the live preview before continuing.")
                if (!desk.live || desk.lighting === "waiting") return qsTr("Waiting for desk video. Check the second camera connection and permissions.")
                if (desk.blocked) return qsTr("View may be covered or out of focus. Check the lens, lighting and distance.")
                if (desk.lighting === "dark") return qsTr("Desk looks dark. Add a side light so your hand casts no shadow across the page.")
                if (desk.lighting === "glare") return qsTr("Possible glare. Move the light to one side until you can see the pen strokes.")
                return qsTr("Desk exposure looks suitable. Check that you can see the pen tip while writing.")
            }
        }
        Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: "#334e68"
            text: {
                if (desk.blocked || !desk.samples) return ""
                const sheet = desk.sawSheet ? qsTr("Page edges detected.")
                    : desk.paper === "cropped" ? qsTr("Page may be cropped. Raise the camera.")
                    : qsTr("Show four page edges against a contrasting surface.")
                const palms = desk.sawHands ? qsTr("Two hands detected.")
                    : desk.hands < 0 ? qsTr("Check hands manually.")
                    : desk.hands === 1 ? qsTr("One hand detected. Separate your hands.")
                    : qsTr("Show both open palms to the desk camera.")
                return sheet + "  " + palms
            }
        }
        CheckBox {
            id: framing
            Layout.fillWidth: true
            enabled: desk.live && (desk.samples >= 3 || desk.timeout)
            text: qsTr("I can see all four corners, both hands, the keyboard edge and the area around the sheet.")
            contentItem: Label {
                leftPadding: framing.indicator.width + framing.spacing
                verticalAlignment: Text.AlignVCenter
                wrapMode: Text.WordWrap
                text: framing.text
                color: framing.enabled ? "#122f4d" : "#526b83"
            }
        }
        RowLayout {
            Layout.alignment: Qt.AlignRight
            AppButton { text: qsTr("Check again"); onClicked: desk.reset() }
            AppButton {
                highlighted: true
                enabled: desk.live && framing.checked
                text: desk.sawHands && desk.sawSheet && !desk.blocked && desk.lighting === "ready" ? qsTr("Check face camera") : qsTr("Continue after manual check")
                onClicked: desk.confirmed()
            }
        }
    }
}
