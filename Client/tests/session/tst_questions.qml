import QtQuick
import QtTest
import "../../qml/screens"

TestCase {
    name: "QuestionTimeline"

    Component {
        id: fixture
        Item {
            id: student
            width: 800
            height: 600
            property bool recordQuestionActivity: true
            property bool estimateGaze: false
            property bool requireDeskCamera: false
            property bool recordScreen: false
            property var gazeModel: null
            property bool showQuestions: true
            property var currentQuestion: ({ id: 88 })
            property int currentIndex: 0
            property var delivered: []
            property real seconds: 1
            property bool tracking: false
            signal gazeFrame(real seconds)
            signal gazeSample(real seconds, var features)
            signal gazeComparison(real second, var angles)
            signal localGazeFrame(real key)
            signal localGazeSample(real key, var angles)
            function elapsedSeconds() { return seconds }
            function enableGaze(active, local) { tracking = active }
            function allowLocalGaze(active) {}
            function queueTimeline(rows) { delivered = delivered.concat(rows) }
            property QuestionTimeline journal: QuestionTimeline {
                exam: student
                media: student
                window: student
                page: student
                prompt: student
                options: student
                notes: student
            }
        }
    }

    function test_modes_data() {
        let modes = []
        for (let mask = 0; mask < 8; ++mask)
            modes.push({tag: String(mask), screen: !!(mask & 1), desk: !!(mask & 2), gaze: !!(mask & 4)})
        return modes
    }
    function test_modes(mode) {
        const a = createTemporaryObject(fixture, this, {recordScreen: mode.screen, estimateGaze: mode.gaze,
            requireDeskCamera: mode.desk, gazeModel: mode.gaze ? {} : null})
        const log = a.journal
        log.start()
        compare(a.tracking, mode.gaze)
        log.snapshot("question")
        log.snapshot("answer")
        log.snapshot("answer")
        a.currentIndex = 1
        log.snapshot("question")
        a.currentIndex = 0
        log.snapshot("question")
        log.stop()
        compare(a.delivered.map(row => row.question), [1,1,2,1])
        for (const row of a.delivered) {
            compare(row.state, "activity")
            compare(row.calibration, mode.gaze ? 1 : 0)
            verify(!("x" in row) && !("y" in row) && !("text" in row))
        }
    }
    function test_failedRecalibrationKeepsQuestionContext() {
        const a = createTemporaryObject(fixture, this, {estimateGaze: true, gazeModel: {}})
        a.journal.start()
        a.journal.snapshot("question")
        a.journal.checking = true
        a.seconds = 20
        a.journal.checked(null)
        verify(!a.tracking)
        a.journal.snapshot("answer")
        a.journal.stop()
        compare(a.delivered.map(row => row.activity), ["question", "context", "answer"])
        compare(a.delivered.map(row => row.calibration), [1,0,0])
    }
    function test_skippedCalibrationAndDisabledJournal() {
        const a = createTemporaryObject(fixture, this, {estimateGaze: true})
        a.journal.start()
        a.journal.snapshot("answer")
        a.journal.stop()
        compare(a.delivered.length, 1)
        compare(a.delivered[0].calibration, 0)
        a.recordQuestionActivity = false
        a.journal.start()
        a.journal.snapshot("question")
        a.journal.stop()
        compare(a.delivered.length, 1)
    }
}
