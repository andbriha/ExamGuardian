namespace DataAccessLayer.Entities;

public class DataAccessLog
{
    public long Id { get; set; }
    public DateTime OccurredAtUtc { get; set; }
    public Guid ActorUserId { get; set; }
    public string ActorRole { get; set; } = "";
    public Guid? SubjectStudentId { get; set; }
    public int? SessionId { get; set; }
    public string Action { get; set; } = "";
    public string? Resource { get; set; }
    public string? IpAddress { get; set; }
}
