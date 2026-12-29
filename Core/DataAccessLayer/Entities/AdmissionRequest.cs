namespace DataAccessLayer.Entities;

public class AdmissionRequest
{
    public int Id { get; set; }
    public int ExamId { get; set; }
    public Guid StudentId { get; set; }
    public string AuthSessionId { get; set; } = "";
    public string PromptText { get; set; } = "";
    public string VerificationCode { get; set; } = "";
    public string Status { get; set; } = "Prepared";
    public string? FailureReason { get; set; }
    public string? StudentNote { get; set; }
    public string? AdmissionId { get; set; }
    public DateTime CreatedAtUtc { get; set; }
    public DateTime? SubmittedAtUtc { get; set; }
    public DateTime ExpiresAtUtc { get; set; }
    public DateTime? ReviewedAtUtc { get; set; }
    public Guid? ReviewedBy { get; set; }
    public string? ReviewerNotes { get; set; }
    public DateTime? ConsumedAtUtc { get; set; }

    public virtual Exam Exam { get; set; } = null!;
    public virtual User Student { get; set; } = null!;
}
