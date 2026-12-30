import QtQml
QtObject {
    property var questions: [{id:1,text:"Choose the correct answer",options:[{text:"Option A",orderIndex:0},{text:"Option B",orderIndex:1}]}]
    property var savedAnswers: ({})
    property int durationSeconds: 1800
    property QtObject listening: QtObject {
        property string state: "idle"
        function stop() { state = "idle" }
    }
    function playQuestionAudio(id) { listening.state = "playing" }
    property int sessionId: 17
    property bool allowDigitalScratchpad: false
    property string examTitle: "Quiet exam check"
    property string serverUrl: "https://school.example"
    property var selectedExam: ({allowSpeech:false,flagHeadMovement:true,allowedObjects:["book"]})
    property var environmentOverrides: []
    property var teacherOverrides: []
    property bool isEnvironmentSafe: false
    property string disconnectPolicy: "Balanced"
    signal extensionPending()
    signal extensionGranted()
    signal durationUpdated()
    signal timerResumed()
    property bool recordQuestionActivity: false
    property bool estimateGaze: false
    property bool requireDeskCamera: false
    property var gazeModel: null
    property string environmentPause: ""
    property string environmentAdvice: ""
    property bool isExamActive: true
    property bool cameraNeedsAttention: false
    property bool microphoneNeedsAttention: false
    property string technicalStatus: ""
    property string uploadStatus: "Queued evidence items: 12"
    property int pendingVideoUploads: 12
    signal resumeRequired(int sessionId)
    signal resumeMessage(string message)
    signal examLoaded()
    signal submitFinished(bool success, string message)
    signal examLoadFailed(string message)
    signal answersSaving()
    signal answersSaved(bool success)
    signal sessionTerminated()
    signal prohibitedProcessAlert(string processName)
    function loadExam() {}
    property var pendingConflicts: ({})
    function answerConflicts() { return pendingConflicts }
    function resolveAnswer(question) { pendingConflicts = ({}) }
    function noteAnswerEdit(id) {}
    function saveAnswers(answers) {}
    function heartbeat() {}
    property int submissions: 0
    function submitAnswers(answers) { submissions++ }
    function enterExamMode() {}
    function pauseAtDeadline() { isExamActive = false }
    function resumeAfterExtension() { isExamActive = true }
    function exitExamMode() { isExamActive = false }
}
