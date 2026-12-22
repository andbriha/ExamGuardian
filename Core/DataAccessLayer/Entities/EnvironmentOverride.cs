namespace DataAccessLayer.Entities;

public class EnvironmentOverride
{
    public int Id { get; set; }
    public int ExamId { get; set; }
    public Guid StudentId { get; set; }
    public Guid GrantedBy { get; set; }
    public DateTime GrantedAt { get; set; }
    public string Reason { get; set; } = "";
    public string ControlsJson { get; set; } = "[]";
    public DateTime? RevokedAt { get; set; }
    public Guid? RevokedBy { get; set; }

    public virtual Exam Exam { get; set; } = null!;
    public virtual User Student { get; set; } = null!;
}
