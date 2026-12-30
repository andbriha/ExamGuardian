import QtQuick
import QtTest
import "../../qml/screens"

TestCase {
    name: "DeskPreflight"
    QtObject {
        id: source
        property bool deskReady: true
        property int deskSequence: 0
        property rect deskContentRect: Qt.rect(0, 0, 320, 240)
        property var deskPreview
        property var deskSink
        signal deskAnalyzed(var sample)
        function resetDeskSample() {}
        function sampleDesk(sink, setup) {}
    }
    DeskCheck {
        id: check
        width: 800
        height: 700
        capture: source
        analyzer: source
    }
    function sample(paper, hands, duplicate = false, blocked = false) {
        source.deskAnalyzed({light:"ready", paper, hands, sameView:duplicate, blocked})
    }
    function init() { check.requestedHands = 0; check.reset() }
    function pair(desk, face) {
        source.deskAnalyzed({light:"ready", paper:"visible", hands:desk, frontHands:face, blocked:false})
    }
    function test_transferNeedsFreshObservationsInOrder() {
        for (let n of [1, 2]) {
            check.reset()
            check.requestedHands = n
            pair(2, 0)
            pair(2, 0)
            compare(check.phase, 1)
            pair(2-n, n)
            pair(2-n, undefined)
            pair(2-n, n)
            compare(check.phase, 1)
            pair(2-n, n)
            compare(check.phase, 2)
            pair(2, 0)
            verify(!check.ready)
            pair(2, 0)
            verify(check.ready)
            sample("uncertain", -1, false, true)
            verify(!check.paired)
        }
    }
    function test_separatePosesExpire() {
        sample("visible", 0)
        sample("uncertain", 2)
        verify(check.detected)
        sample("cropped", 2)
        verify(!check.detected)
        sample("visible", 1)
        for (let n = 0; n < 12; ++n) sample("uncertain", 0)
        verify(!check.sawHands && !check.sawSheet)
    }
    function test_similarViewsNeedRepeatedSamples() {
        sample("visible", 2, true)
        sample("visible", 2, true)
        verify(!check.duplicate)
        sample("visible", 2, true)
        verify(check.duplicate && !check.detected)
        sample("uncertain", 0)
        verify(!check.duplicate && !check.detected)
        sample("visible", 2)
        verify(check.detected)
        sample("uncertain", -1, false, true)
        verify(!check.detected)
        source.deskReady = false
        compare(check.samples, 0)
        source.deskReady = true
    }
    function test_guidanceAndOutlineTrackFramingIssues() {
        const quad = [{x:0.2,y:0.1},{x:0.8,y:0.1},{x:0.8,y:0.9},{x:0.2,y:0.9}]
        const seen = {}
        for (const state of ["cropped", "small", "tight", "tilted", "partial", "visible"]) {
            source.deskAnalyzed({light:"ready", paper:state, hands:2, outline:quad, pagePercent:34, blocked:false})
            verify(check.pageGuidance.length > 0)
            verify(!seen[check.pageGuidance])
            seen[check.pageGuidance] = true
            compare(check.outline.length, 4)
            compare(check.pagePercent, 34)
        }
        source.deskAnalyzed({light:"ready", paper:"visible", hands:2, outline:quad, pagePercent:34, blocked:true})
        compare(check.outline.length, 0)
        compare(check.pagePercent, 0)
    }
}
