import QtQuick

// One source of question events. Gaze can enrich the same row, never duplicate it.
QtObject {
    id: timeline
    required property var exam
    required property var media
    required property var page
    required property var window
    required property var prompt
    required property var options
    required property var notes
    property alias checking: gaze.checking
    readonly property alias needsCheck: gaze.needsCheck
    readonly property alias calibration: gaze.calibration
    readonly property GazeTimeline gazeTracker: GazeTimeline {
        id: gaze
        exam: timeline.exam
        media: timeline.media
        page: timeline.page
        window: timeline.window
        prompt: timeline.prompt
        options: timeline.options
        notes: timeline.notes
        onRecorded: row => timeline.append(row)
    }
    function checked(model) {
        gaze.checked(model)
        if (!model) {
            if (trackQuestions) snapshot("context")
            flush()
        }
    }

    property var batch: []
    property bool trackQuestions: false
    property int lastQuestionNumber: -1
    property int lastEditQuestion: -1
    property double lastEdit: -1
    property double lastQuestion: -1

    function start() {
        trackQuestions = exam.recordQuestionActivity === true || exam.requireDeskCamera === true
        lastQuestionNumber = lastEditQuestion = -1
        gaze.start()
        if (trackQuestions || gaze.enabled) initial.restart()
    }
    function stop() {
        initial.stop()
        trackQuestions = false
        gaze.stop()
        flush()
    }
    function flush() {
        if (!batch.length) return
        media.queueTimeline(batch)
        batch = []
    }
    function append(row) {
        batch.push(row)
        if (batch.length >= 32) flush()
    }
    function snapshot(action) {
        if ((!trackQuestions && !gaze.enabled) || checking || !page.showQuestions || !page.currentQuestion) return
        const now = exam.elapsedSeconds()
        if (action === "question") {
            if (lastQuestionNumber === page.currentIndex && now-lastQuestion < .15) return
            lastQuestionNumber = page.currentIndex
            lastQuestion = now
        }
        if (action === "answer") {
            if (lastEditQuestion === page.currentIndex && now-lastEdit < .5) return
            lastEditQuestion = page.currentIndex
            lastEdit = now
        }
        if (gaze.enabled && gaze.snapshot(action)) return
        if (trackQuestions)
            append({time:now, question:page.currentIndex+1, activity:action, state:"activity",
                    aspect:1, promptTop:0, promptBottom:0, scroll:0, calibration:0})
    }
    readonly property Timer initial: Timer { interval: 100; onTriggered: timeline.snapshot("question") }
    // Bound how long a viewer can carry a question forward over missing events.
    readonly property Timer questionContext: Timer {
        interval: 5000
        repeat: true
        running: timeline.trackQuestions
        onTriggered: timeline.snapshot("context")
    }
    readonly property Timer delivery: Timer {
        interval: 15000; repeat: true; running: gaze.enabled || timeline.trackQuestions
        onTriggered: timeline.flush()
    }
}
