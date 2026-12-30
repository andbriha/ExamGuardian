namespace DataAccessLayer.Entities;

public sealed class ExamTimeExtension
{
    public int Id { get; set; }
    public int ExamId { get; set; }
    public Guid OperationId { get; set; }
    public Guid ReviewerId { get; set; }
    public int Minutes { get; set; }
    public required string Reason { get; set; }
    public DateTime AppliedAtUtc { get; set; }
    public required string ResultJson { get; set; }
}
