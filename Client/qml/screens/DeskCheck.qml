import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Basic as Basic
import QtQuick.Layouts

Item {
    id: desk
    required property var capture
    property var analyzer: MediaVM
    property alias facePanel: front
    property int requestedHands: 0
    property int lastFrame: -1
    property int phase: 0
    property int consecutive: 0
    readonly property bool paired: phase === 3
    readonly property bool exercise: requestedHands === 1 || requestedHands === 2
    readonly property bool ready: detected && (!exercise || paired)
    signal confirmed()
    readonly property bool live: capture.deskReady
    property string lighting: "waiting"
    property bool blocked: false
    property int handAge: 20
    property int sheetAge: 20
    property int matchingViews: 0
    readonly property bool duplicate: matchingViews >= 3
    readonly property bool sawHands: handAge < 12
    readonly property bool sawSheet: sheetAge < 12
    readonly property bool suitable: live && !duplicate && !blocked && lighting === "ready"
    readonly property bool detected: suitable && sawHands && sawSheet
    property int hands: -1
    property string paper: "waiting"
    property var outline: []
    property int pagePercent: 0
    readonly property string pageGuidance: {
        if (paper === "cropped") return qsTr("Move the sheet towards the centre until all four corners are inside the picture.")
        if (paper === "small") return qsTr("Move the camera closer. Keep the whole page and both wrists in view.")
        if (paper === "tight") return qsTr("Raise the camera to leave space for both hands and the keyboard edge.")
        if (paper === "tilted") return qsTr("Move the camera higher and aim straight down. The far edge looks too short.")
        if (paper === "partial") return qsTr("Lift your hands off the edges for a moment. Keep the sheet flat.")
        if (paper === "visible") return qsTr("Check that the outline follows your page. Try writing and watch the pen tip.")
        if (sawSheet) return qsTr("The page was visible a moment ago. Keep the corners clear.")
        return qsTr("Place one light sheet on a darker surface. Separate it from other papers and move your hands aside.")
    }
    property int samples: 0
    property bool timeout: false

    Binding { target: desk.capture; property: "deskPreview"; value: surface }
    Component.onDestruction: analyzer.resetDeskSample()
    onLiveChanged: if (!live) reset()
    onDetectedChanged: if (!detected) framing.checked = false
    onRequestedHandsChanged: restartExercise()

    function restartExercise() {
        phase = consecutive = 0
    }
    function compareHands(sample) {
        if (!exercise || paired) return
        // Move the same number of hands from the desk to the face view and back.
        // Views can overlap. Look for a transfer, never infer absence from one miss.
        const expected = phase === 1
            ? sample.frontHands === requestedHands && sample.hands === 2 - requestedHands
            : sample.frontHands === 0 && sample.hands === 2 && sawSheet
        consecutive = expected ? consecutive + 1 : 0
        if (consecutive >= 2) {
            phase++
            consecutive = 0
        }
    }

    function reset() {
        analyzer.resetDeskSample()
        restartExercise()
        lastFrame = -1
        samples = 0
        hands = -1
        paper = "waiting"
        outline = []
        pagePercent = 0
        handAge = sheetAge = 20
        matchingViews = 0
        blocked = framing.checked = timeout = false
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
        onTriggered: {
            if (desk.lastFrame === desk.capture.deskSequence) return
            desk.lastFrame = desk.capture.deskSequence
            desk.analyzer.sampleDesk(desk.capture.deskSink, true)
        }
    }
    function assess(sample) {
        if (!live || !sample.light) return
        samples++
        lighting = sample.light
        blocked = sample.blocked
        paper = sample.paper
        hands = sample.hands
        matchingViews = sample.sameView ? matchingViews + 1 : 0
        outline = suitable ? sample.outline || [] : []
        pagePercent = suitable ? sample.pagePercent || 0 : 0
        if (!suitable) {
            restartExercise()
            handAge = sheetAge = 20
            framing.checked = false
            return
        }
        // Allow separate poses without keeping a stale success after a move.
        sheetAge = paper === "visible" ? 0
            : paper === "uncertain" || paper === "partial" ? sheetAge + 1 : 20
        handAge = hands >= 2 ? 0 : handAge + 1
        if (!sawSheet) restartExercise()
        else compareHands(sample)
    }
    Connections {
        target: desk.analyzer
        function onDeskAnalyzed(sample) { desk.assess(sample) }
    }

    Flickable {
        anchors.fill: parent
        clip: true
        contentHeight: content.implicitHeight + 32
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar {}
    ColumnLayout {
        id: content
        anchors.horizontalCenter: parent.horizontalCenter
        y: Math.max(16, (desk.height - implicitHeight) / 2)
        width: Math.min(800, desk.width - 36)
        spacing: 10
        StageHeading { step: 4; title: qsTr("Desk camera check"); symbol: "camera" }
        Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: "#334e68"
            text: qsTr("Fix the second camera above the desk and point it down. If you write with your right hand, mount it on the left. If you write with your left hand, mount it on the right.")
        }
        RowLayout {
            Layout.fillWidth: true
            Label {
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                text: qsTr("1   Face and shoulders")
                color: "#102b43"
                font.bold: true
            }
            Label {
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                text: desk.pagePercent ? qsTr("2   Desk · Page about %1% of view").arg(desk.pagePercent) : qsTr("2   Page, hands and keyboard edge")
                color: "#102b43"
                font.bold: true
                wrapMode: Text.WordWrap
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(260, desk.height * 0.30)
            Rectangle {
                id: front
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: "#122f4d"
                radius: 8
            }
            Rectangle {
                id: surface
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: "#122f4d"
                radius: 8
                // Fit the guide to the displayed video, excluding letterbox bars.
                Canvas {
                    id: guide
                    z: 1
                    anchors.fill: parent
                    readonly property var points: desk.outline
                    readonly property bool clearPage: desk.paper === "visible"
                    readonly property rect video: desk.capture.deskContentRect || Qt.rect(0, 0, width, height)
                    onPointsChanged: requestPaint()
                    onVideoChanged: requestPaint()
                    onClearPageChanged: requestPaint()
                    onPaint: {
                        const ctx = getContext("2d")
                        ctx.clearRect(0, 0, width, height)
                        if (points.length !== 4 || !video.width || !video.height) return
                        ctx.beginPath()
                        for (let i = 0; i < 4; ++i) {
                            const x = video.x + video.width * points[i].x
                            const y = video.y + video.height * points[i].y
                            if (i === 0) ctx.moveTo(x, y)
                            else ctx.lineTo(x, y)
                        }
                        ctx.closePath()
                        ctx.lineWidth = 4
                        ctx.strokeStyle = "#80203243"
                        ctx.stroke()
                        ctx.lineWidth = 2
                        ctx.strokeStyle = clearPage ? "#29e0bd" : "#ffb44a"
                        ctx.stroke()
                    }
                }
            }
        }
        Label {
            visible: desk.exercise && desk.suitable && desk.sawSheet
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            font.bold: true
            color: "#102b43"
            text: desk.paired ? qsTr("Hand movement seen in both views.")
                : desk.phase === 2 ? qsTr("3 of 3 · Return both open hands beside the page and hold still.")
                : desk.phase === 1 ? (desk.requestedHands === 1
                    ? qsTr("2 of 3 · Raise one open hand beside your face. Keep the other beside the page.")
                    : qsTr("2 of 3 · Raise both open hands beside your face and hold still."))
                : qsTr("1 of 3 · Hold both palms towards the desk camera, beside the page.")
        }
        Label {
            visible: desk.exercise && desk.timeout && !desk.paired && !desk.blocked && !desk.duplicate
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: "#334e68"
            text: qsTr("If the gesture is difficult or the check misses it, verify both live previews manually.")
        }
        Label {
            id: guidanceBanner
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            padding: 10
            readonly property bool good: desk.suitable && desk.paper === "visible"
            color: good ? "#065f55" : "#89430b"
            background: Rectangle { radius: 8; color: guidanceBanner.good ? "#dcf5ee" : "#fff1dc" }
            text: {
                if (desk.live && desk.timeout && !desk.samples) return qsTr("Automatic checks unavailable. Inspect the live preview before continuing.")
                if (!desk.live || desk.lighting === "waiting") return qsTr("Waiting for desk video. Check the second camera connection and permissions.")
                if (desk.blocked) return qsTr("View may be covered or out of focus. Check the lens, lighting and distance.")
                if (desk.duplicate) return qsTr("Both views look the same. Select two different cameras and point the second one at your desk.")
                if (desk.lighting === "dark") return qsTr("Desk looks dark. Add a side light so your hand casts no shadow across the page.")
                if (desk.lighting === "glare") return qsTr("Possible glare. Move the light to one side until you can see the pen strokes.")
                return desk.pageGuidance
            }
        }
        Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: "#334e68"
            visible: desk.suitable && desk.sawSheet && !desk.exercise
            text: desk.sawHands ? qsTr("Both hands seen recently.")
                    : desk.hands < 0 ? qsTr("Check hands manually.")
                    : desk.hands === 1 ? qsTr("One hand detected. Separate your hands.")
                    : qsTr("Show both open palms to the desk camera.")
        }
        Basic.CheckBox {
            id: framing
            Layout.fillWidth: true
            enabled: desk.live && !desk.blocked && !desk.duplicate && (desk.timeout || (desk.samples >= 3 && (!desk.exercise || desk.ready)))
            text: qsTr("Both views update as I move. I can see my face, the whole sheet, both hands and the keyboard edge.")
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
                enabled: framing.enabled && framing.checked
                text: desk.ready ? qsTr("Check face camera") : qsTr("Continue after manual check")
                onClicked: desk.confirmed()
            }
        }
    }
    }
}
