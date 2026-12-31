using System.Text.Json;
using System.Text.Json.Serialization;

namespace DataAccessLayer.Entities;

// Handling a session must depend on capabilities, never on a preset name.
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record ProctoringPolicy
{
    [JsonRequired] public int Version { get; init; } = 1;
    [JsonRequired] public string Profile { get; init; } = "Verified";
    [JsonRequired] public string CheckIn { get; init; } = "VerifiedProfile";
    [JsonRequired] public string Identity { get; init; } = "VerifiedProfile";
    [JsonRequired] public string FaceCamera { get; init; } = "RecordAndAnalyze";
    [JsonRequired] public string Microphone { get; init; } = "RecordAndFlagSpeech";
    [JsonRequired] public string DeskCamera { get; init; } = "Off";
    [JsonRequired] public bool RecordScreen { get; init; } = true;
    [JsonRequired] public bool RecordQuestionActivity { get; init; } = true;
    [JsonRequired] public bool AllowPaper { get; init; }
    [JsonRequired] public bool CheckEnvironment { get; init; } = true;
    [JsonRequired] public bool Lockdown { get; init; } = true;
    [JsonRequired] public bool VerifySpeech { get; init; } = true;
    [JsonRequired] public bool ManualFallback { get; init; } = true;
    [JsonRequired] public bool AllowGlasses { get; init; }

    [JsonIgnore] public bool AccountOnly => CheckIn == "AccountOnly";
    [JsonIgnore] public bool Camera => FaceCamera != "Off";
    [JsonIgnore] public bool Desk => DeskCamera != "Off";
    [JsonIgnore] public bool HasMedia => Camera || RecordScreen || Desk;
    [JsonIgnore] public bool AnalyzeFace => FaceCamera == "RecordAndAnalyze";
    [JsonIgnore] public bool AnalyzeDesk => DeskCamera == "RecordAndAnalyzePaper";
    public bool Analyzes(string stream) => stream == "camera" ? AnalyzeFace : stream == "desk" && AnalyzeDesk;
    public bool Records(string stream) => stream switch
    {
        "camera" => Camera, "desk" => Desk, "screen" => RecordScreen, _ => false
    };

    public string Summary()
    {
        var entry = CheckIn switch
        {
            "AccountOnly" => "Account sign-in",
            "ManualOnly" => "Examiner check-in",
            _ => VerifySpeech ? "Photo and speech check-in" : "Photo check-in"
        };
        var streams = new List<string>();
        if (Camera) streams.Add("face camera");
        if (Microphone != "Off") streams.Add("microphone");
        if (RecordScreen) streams.Add("screen");
        if (Desk) streams.Add("desk camera");
        var recording = streams.Count == 0 ? "No media recording" : "Records " + string.Join(", ", streams);
        var journal = RecordQuestionActivity ? "Question activity logged" : "Question activity log off";
        return $"{entry}. {recording}. {journal}.";
    }

    public static ProctoringPolicy FromLegacyExam(Exam e) => Legacy(e.RecordScreen, e.RequireDeskCamera, e.RecordQuestionActivity);
    private static ProctoringPolicy Legacy(bool screen, bool desk, bool activity) => new()
    {
        RecordScreen = screen, RecordQuestionActivity = activity, AllowPaper = desk,
        DeskCamera = desk ? "RecordAndAnalyzePaper" : "Off"
    };

    public static ProctoringPolicy For(Exam exam) => Read(exam.ProctoringJson) ?? FromLegacyExam(exam);
    public static ProctoringPolicy? Read(string? json) => json is null ? null :
        JsonSerializer.Deserialize<ProctoringPolicy>(json) ?? throw new JsonException("Invalid proctoring settings.");

    public static ProctoringPolicy FromSnapshot(JsonElement root) =>
        root.ValueKind == JsonValueKind.Object && root.TryGetProperty("Proctoring", out var policy)
            ? policy.Deserialize<ProctoringPolicy>() ?? throw new JsonException("Missing proctoring policy.")
            : Legacy(ExamSession.ReadFlag(root, "RecordScreen", true), ExamSession.ReadFlag(root, "RequireDeskCamera", false),
                ExamSession.ReadFlag(root, "RecordQuestionActivity", false));

    public static ProctoringPolicy FromSnapshot(string? json)
    {
        using var snapshot = JsonDocument.Parse(json ?? "{}");
        return FromSnapshot(snapshot.RootElement);
    }
}
