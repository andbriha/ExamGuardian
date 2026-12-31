using System.Text.Json;
using System.Text.Json.Serialization;
namespace BusinessLogicLayer.DTOs.ExamSession;

public sealed record RecordingCheck(string Stream, int Index, string Reason, double? StartSeconds);
public sealed record RecordingChecklist(int Pending, bool Interruption, List<RecordingCheck> Clips, string Version);

public class ExamSessionDto
{
    public DataAccessLayer.Entities.ProctoringPolicy? Proctoring { get; set; }
    public string? ProctoringSummary => Proctoring?.Summary();
    [JsonIgnore] public string? EvidenceManifestJson { get; set; }
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public RecordingChecklist? RecordingReview { get; set; }
    public bool? CorrectiveGlassesAllowed { get; set; }
    public string ReviewVersion { get; set; } = "";
    public int Id { get; set; }
    [JsonIgnore] public string ActiveClientId { get; set; } = "";
    [JsonIgnore] public string? EvidenceClientId { get; set; }
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)] public int InitialCameraDelaySeconds { get; set; }
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] public string? AttemptToken { get; set; }
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] public string? EvidenceToken { get; set; }
    public bool IdentityVerificationSkipped { get; set; }
    public Guid StudentId { get; set; }
    public string StudentName { get; set; } = null!;
    public bool RecordScreen { get; set; } = true;
    public bool EstimateGaze { get; set; }
    public bool RecordQuestionActivity { get; set; }
    public bool RequireDeskCamera { get; set; }
    public int ExamId { get; set; }
    public string ExamTitle { get; set; } = null!;
    public DateTime StartTime { get; set; }
    public DateTime? EndTime { get; set; }
    public bool ScoreCalculated { get; set; }
    public double Score { get; set; }
    public int PassingScoreAtStart { get; set; } = 60;
    public bool IsFinished { get; set; }
    public int ViolationCount { get; set; }
    public int LateAnswerCount { get; set; }
    public int PendingObservationCount { get; set; }
    public int BlockingPendingObservationCount { get; set; }
    public int ConfirmedObservationCount { get; set; }
    public DateTime? DeadlineUtc { get; set; }
    public DateTime ServerTimeUtc { get; set; }
    public DateTime? LastAnalysisAt { get; set; }
    public DateTime? LastAudioAt { get; set; }
    public DateTime? LastIdentityVerifiedAt { get; set; }
    public int IdentityChecksCount { get; set; }
    public DateTime? LastSeenAt { get; set; }
    public string Status { get; set; } = "InProgress";
    public string IntegrityVerdict { get; set; } = "UnderReview";
    public string? IntegrityNotes { get; set; }
    public Guid? IntegrityReviewedBy { get; set; }
    public DateTime? IntegrityReviewedAt { get; set; }
    public string? IntegrityHistoryJson { get; set; }
    public string EvidenceStatus { get; set; } = "Pending";
    public bool AcceptedWithGap { get; set; }
    public DateTime? ConsentAcceptedAtUtc { get; set; }
    public string? ConsentPolicyVersion { get; set; }
    public string? CheckInMethod { get; set; }
    public string? ConsentSummaryJson { get; set; }
    public string[] EnvironmentOverrides { get; set; } = [];
    public long? AnswerRevision { get; set; }
    public Dictionary<int, JsonElement> SavedAnswers { get; set; } = new();

}
