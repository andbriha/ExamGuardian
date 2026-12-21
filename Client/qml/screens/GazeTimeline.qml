import QtQuick
import "GazeMath.js" as Gaze

QtObject {
    id: timeline
    required property var page
    required property var prompt
    required property var options
    required property var notes
    required property var window
    required property var media
    required property var exam
    signal recorded(var row)
    property var history: []
    property var filterState: null
    property int calibration: 0
    property int drift: 0
    property bool checking: false
    property var anchor: null
    property int disagreements: 0
    onCheckingChanged: {
        anchor = null
        if (enabled) media.allowLocalGaze(false)
    }
    property bool enabled: false
    property double lastScroll: 0
    property bool needsCheck: drift >= 3 && !!window.gazeModel

    function start() {
        enabled = exam.estimateGaze === true && !!window.gazeModel
        calibration = enabled ? 1 : 0
        if (enabled) media.enableGaze(true, !!window.gazeModel.local)
    }
    function stop() {
        if (enabled) media.enableGaze(false,false)
        enabled = false
        anchor = filterState = null
        history = []
        drift = disagreements = 0
        checking = false
    }
    function scrollFraction(view) {
        const item = view.contentItem
        if (!item || !Number.isFinite(item.contentY) || !Number.isFinite(item.contentHeight)) return 0
        return Math.max(0,Math.min(1,item.contentY/Math.max(1,item.contentHeight-view.height)))
    }
    function snapshot(action, captureSecond) {
        if (!enabled || checking || !page.showQuestions || !page.currentQuestion) return false
        if (page.height <= 0 || page.width <= 0 || prompt.height <= 0 ||
            page.width/page.height < .2 || page.width/page.height > 8) return false
        const now = exam.elapsedSeconds()
        const top = Math.max(0,Math.min(1,prompt.mapToItem(page,0,0).y/page.height))
        const scroll = options.visible ? scrollFraction(options) : scrollFraction(prompt)
        if (!action) {
            action = notes.visible ? "notes" : exam.listening?.state === "playing" ? "audio"
                : Math.abs(scroll-lastScroll) > .01 ? "scroll" : "question"
        }
        lastScroll = scroll
        const row = {time:now, question:page.currentIndex+1, activity:action,
                     aspect:page.width/page.height, promptTop:top, promptBottom:Math.min(1,top+prompt.height/page.height),
                     scroll:scroll, state:"activity", calibration:calibration}
        if (captureSecond !== undefined) {
            history.push({second:captureSecond, row:row})
            if (history.length > 16) history.shift()
        }
        if (captureSecond === undefined || (captureSecond >= 0 && action === "scroll")) recorded(row)
        return true
    }
    function sample(seconds,features,local) {
        if (!enabled || checking || !page.showQuestions) return
        let context = null
        for (const frame of history) if (frame.second === seconds) context = frame.row
        if (!context || context.calibration !== calibration) return
        const model = local ? window.gazeModel.local : window.gazeModel
        const result = Gaze.estimate(model,Array.from(features))
        if (!local) {
            anchor = result.point ? {second:seconds,time:context.time,point:result.point,question:context.question,verified:false} : null
            media.allowLocalGaze(!!anchor && !!model.local && disagreements < 3)
        } else {
            if (!anchor || context.question !== anchor.question || context.time < anchor.time ||
                    context.time-anchor.time > 1.35) return
            if (!anchor.verified) return
        }
        const row = Object.assign({},context,{state:result.state})
        if (result.point) {
            if (disagreements < 3) drift = 0
            row.error = model.error
            if (filterState && filterState.time >= row.time) return
            filterState = Gaze.smooth(filterState,result.point,row.time,row.error)
            row.x = filterState.point[0]
            row.y = filterState.point[1]
        } else {
            filterState = null
            if (result.state === "drift") drift++
            else if (disagreements < 3) drift = 0
        }
        recorded(row)
    }
    function compareAnchor(second,angles) {
        if (!enabled || checking || !anchor || anchor.second !== second) return
        const local = Gaze.estimate(window.gazeModel.local,Array.from(angles))
        if (!local.point || Gaze.distance(anchor.point,local.point) > .35) {
            media.allowLocalGaze(false)
            if (local.point && ++disagreements >= 3) drift = 3
            return
        }
        disagreements = 0
        anchor.verified = true
    }
    function checked(model) {
        checking = false
        window.gazeModel = model
        if (!model) {
            enabled = false
            media.enableGaze(false,false)
            anchor = null
            return
        }
        filterState = null
        disagreements = 0
        calibration++
        drift = 0
        history = []
        snapshot("question")
    }
    readonly property Connections samples: Connections {
        target: timeline.media
        enabled: timeline.enabled
        function onGazeFrame(seconds) { timeline.snapshot("",seconds) }
        function onGazeSample(seconds,features) { timeline.sample(seconds,features,false) }
        function onGazeComparison(second,angles) { timeline.compareAnchor(second,angles) }
        function onLocalGazeFrame(key) { timeline.snapshot("",-key) }
        function onLocalGazeSample(key,angles) { timeline.sample(-key,angles,true) }
    }
}
