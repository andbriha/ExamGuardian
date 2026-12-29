namespace BusinessLogicLayer.DTOs.Violation
{
    public class ViolationAlertDto
    {
        public string ReviewVersion { get; set; } = "";
        public int Id { get; set; }
        public int ExamSessionId { get; set; }
        public string ViolationType { get; set; } = null!;
        public string Source { get; set; } = "ai";
        public string Priority { get; set; } = "Observation";
        public double Confidence { get; set; }
        public int RelativeTimestampSeconds { get; set; }
        public string? EvidenceUrl { get; set; }
        public string? Metadata { get; set; }
        public DateTime Timestamp { get; set; }
        public bool BlocksAcceptance { get; set; }
        public bool IsReviewed { get; set; }
        public string ReviewDecision { get; set; } = "Pending";
        public Guid? ReviewedBy { get; set; }
        public DateTime? ReviewedAt { get; set; }
        public string? ReviewNotes { get; set; }
        public string? ReviewHistoryJson { get; set; }
        public Guid EventId { get; set; }

    }
}
