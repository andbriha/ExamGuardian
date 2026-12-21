import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "GazeMath.js" as Gaze

Rectangle {
    id: panel
    property var previous: null
    signal completed(var model)
    property var targets: []
    property var samples: []
    property int index: -1
    property int ticket: 0
    property int digit: 0
    property bool failed: false
    property bool answering: false
    property bool moving: false
    readonly property bool shortCheck: previous !== null
    readonly property bool running: index >= 0 && index < targets.length
    color: "#f3f6fa"
    focus: visible
    MouseArea { anchors.fill: parent }
    Keys.onPressed: event => { if (event.key === Qt.Key_Escape) { finish(null); event.accepted = true } }

    function finish(model) {
        settle.stop()
        wait.stop()
        ticket = -1
        index = -1
        samples = []
        completed(model)
    }
    function begin() {
        failed = false
        samples = []
        moving = false
        targets = Gaze.sequence(shortCheck)
        index = 0
        nextTarget()
    }
    function nextTarget() {
        if (index === targets.length) {
            const model = shortCheck ? Gaze.validate(previous,samples,3) : Gaze.fit(samples)
            if (model && shortCheck && previous.local) {
                const checks = samples.map(s => ({target:s.target, f:s.f.slice(9,11)}))
                model.local = Gaze.validate(previous.local,checks,3)
            }
            if (model) finish(model)
            else { failed = true; index = -1 }
            return
        }
        digit = !shortCheck && (index === 4 || index === 10) ? 1 + Math.floor(Math.random()*3) : 0
        moving = !shortCheck && index === 7
        settle.interval = (moving ? 1500 : 760) + Math.floor(Math.random()*240)
        settle.restart()
    }
    Timer {
        id: settle
        onTriggered: {
            panel.ticket = Math.floor(Math.random()*1000000000)+1
            wait.start()
            MediaVM.calibrate(panel.ticket)
        }
    }
    Timer { id: wait; interval: 3500; onTriggered: panel.receive([]) }
    Connections {
        target: MediaVM
        function onCalibrationSample(ticket, features) {
            if (panel.running && panel.ticket === ticket) panel.receive(features)
        }
    }
    function receive(features) {
        wait.stop()
        ticket = -1
        samples.push({target:targets[index], f:Array.from(features)})
        if (digit) answering = true
        else { moving = !shortCheck && index === 6; index++; nextTarget() }
    }
    function answer(value) {
        answering = false
        if (value !== digit) { failed = true; index = -1; return }
        index++
        nextTarget()
    }

    ColumnLayout {
        anchors.centerIn: parent
        width: Math.min(parent.width-48, 480)
        visible: !panel.running || panel.answering
        spacing: 18
        Label {
            Layout.fillWidth: true
            font.pixelSize: 24
            font.bold: true
            color: "#102b43"
            wrapMode: Text.WordWrap
            text: panel.answering ? "Which number did you see?" : panel.failed ? "Tracking unavailable"
                  : panel.shortCheck ? "Check gaze alignment" : "Optional gaze calibration"
        }
        Label {
            Layout.fillWidth: true
            visible: !panel.answering
            text: panel.failed ? "The check was inconclusive. You can retry or continue without gaze estimates."
                  : panel.shortCheck ? "Look at three dots to check your position. The exam clock continues."
                  : "Sit comfortably and follow the dot with your eyes. Remember any number inside it. The server checks face landmarks. This PC can also estimate gaze between server samples. You can continue without calibration."
            wrapMode: Text.WordWrap
            color: "#334e68"
            font.pixelSize: 16
        }
        RowLayout {
            visible: panel.answering
            Repeater {
                model: 3
                AppButton { required property int index; text: String(index+1); onClicked: panel.answer(index+1) }
            }
        }
        AppButton {
            visible: !panel.answering
            highlighted: true
            text: panel.failed ? "Retry" : "Start calibration"
            onClicked: panel.begin()
        }
    }
    Label {
        visible: panel.running && !panel.answering
        anchors.horizontalCenter: parent.horizontalCenter
        y: 14
        color: "#334e68"
        text: "Follow the dot   ·   " + (panel.index+1) + " / " + panel.targets.length
    }
    Rectangle {
        visible: panel.running && !panel.answering
        x: (panel.targets[panel.index]?.[0] ?? .5)*panel.width - width/2
        y: (panel.targets[panel.index]?.[1] ?? .5)*panel.height - height/2
        Behavior on x { enabled: panel.moving; NumberAnimation { duration: 790 } }
        Behavior on y { enabled: panel.moving; NumberAnimation { duration: 790 } }
        color: "#08766d"
        width: 36; height: 36; radius: 18
        Label { anchors.centerIn: parent; color: "white"; font.bold: true; text: panel.digit || "•" }
    }
    AppButton {
        anchors.bottom: parent.bottom
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottomMargin: 8
        text: "Continue without gaze tracking"
        onClicked: panel.finish(null)
    }
}
