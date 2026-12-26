namespace DataAccessLayer.Entities;

public class ConsumedAdmission
{
    public string AdmissionId { get; set; } = "";
    public Guid StudentId { get; set; }
    public int ExamId { get; set; }
    public DateTime ConsumedAtUtc { get; set; }
}
