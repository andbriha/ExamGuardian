namespace DataAccessLayer.Entities;

public class ExamSession
{
    public bool? CorrectiveGlassesAllowed { get; set; }
    public const string Retake = "Retake";

    public bool IsFinalizedVerdict => IntegrityVerdict is "Accepted" or "Rejected" or Retake;

    // Late recordings and observations must not silently overturn a finalized verdict.
    public void ReopenReview() {
        if (!IsFinalizedVerdict)
        {
            IntegrityVerdict = "UnderReview";
            AcceptedWithGap = false;
        }
    }

    // Explicit examiner edits to an observation reopen Accepted/Rejected/Inconclusive, never Retake.
    public void ReopenReviewByTeacher() {
        if (IntegrityVerdict != Retake)
        {
            IntegrityVerdict = "UnderReview";
            AcceptedWithGap = false;
        }
    }

    public bool AcceptedWithGap { get; set; }

    public int Id { get; set; }
    public Guid StudentId { get; set; }
    public int ExamId { get; set; }
    public DateTime StartTime { get; set; }
    public DateTime? EndTime { get; set; }
    public double Score { get; set; }
    public int PassingScoreAtStart { get; set; } = 60;
    public bool IsFinished { get; set; }
    public DateTime? DeadlineUtc { get; set; }
    public DateTime? LastSeenAt { get; set; }
    public int MeasuredOutageSeconds { get; set; }
    public DateTime? LastOutageStartedAt { get; set; }
    public int LastOutageSeconds { get; set; }
    public string Status { get; set; } = "InProgress";
    public long? AnswerRevision { get; set; }
    public string SavedAnswersJson { get; set; } = "{}";
    public string? LateAnswersJson { get; set; }
    public string? AnswerReceiptsJson { get; set; }
    public string DisconnectPolicy()
    {
        using var doc = System.Text.Json.JsonDocument.Parse(ExamSnapshotJson ?? "{}");
        return ReadPolicy(doc.RootElement);
    }

    public static string ReadPolicy(System.Text.Json.JsonElement root) =>
        root.ValueKind == System.Text.Json.JsonValueKind.Object && root.TryGetProperty("DisconnectPolicy", out var value)
            ? value.GetString() ?? "Strict" : "Balanced";

    public ProctoringPolicy Proctoring() => ProctoringPolicy.FromSnapshot(ExamSnapshotJson);
    public bool HasCompleteEvidence() => EvidenceStatus is "Delivered" or "NotRequired";
    public bool RecordsQuestionActivity() => Flag("RecordQuestionActivity", false);
    public string? QuestionScoresJson { get; set; }
    public bool RequiresDeskCamera() => Flag("RequireDeskCamera", false);
    public bool RecordsScreen() => Flag("RecordScreen", true);
    public bool EstimatesGaze() => Flag("EstimateGaze", false);

    private bool Flag(string key, bool fallback)
    {
        if (string.IsNullOrEmpty(ExamSnapshotJson)) return fallback;
        using var snapshot = System.Text.Json.JsonDocument.Parse(ExamSnapshotJson);
        return ReadFlag(snapshot.RootElement, key, fallback);
    }

    public static bool ReadFlag(System.Text.Json.JsonElement root, string key, bool fallback) =>
        root.ValueKind == System.Text.Json.JsonValueKind.Object &&
        root.TryGetProperty(key, out var value) &&
        value.ValueKind is System.Text.Json.JsonValueKind.True or System.Text.Json.JsonValueKind.False
            ? value.GetBoolean() : fallback;

    public string? ExamSnapshotJson { get; set; }
    public string ActiveClientId { get; set; } = "";
    public string? EvidenceClientId { get; set; }
    public string[] PreviousAdmissionIds { get; set; } = [];
    public string? AdmissionId { get; set; }
    public Guid? SubmissionId { get; set; }
    public string? EvidenceManifestJson { get; set; }
    public DateTime? LastAnalysisAt { get; set; }
    public DateTime? LastAudioAt { get; set; }
    public DateTime? LastIdentityVerifiedAt { get; set; }
    public int IdentityChecksCount { get; set; }
    public string IntegrityVerdict { get; set; } = "UnderReview";
    public string? IntegrityNotes { get; set; }
    public Guid? IntegrityReviewedBy { get; set; }
    public DateTime? IntegrityReviewedAt { get; set; }
    public string? IntegrityHistoryJson { get; set; }
    public long EvidenceRevision { get; set; }
    public string EvidenceStatus { get; set; } = "Pending";
    public DateTime? ConsentAcceptedAtUtc { get; set; }
    public string? ConsentPolicyVersion { get; set; }
    public string? ConsentSummaryJson { get; set; }


    public virtual User Student { get; set; } = null!;
    public virtual Exam Exam { get; set; } = null!;
    public virtual ICollection<ViolationAlert> Violations { get; set; } = new List<ViolationAlert>();
}
