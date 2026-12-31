namespace BusinessLogicLayer.DTOs.Exam;

public class CreateExamDto
{
    public DataAccessLayer.Entities.ProctoringPolicy? Proctoring { get; set; }
    public int? ExpectedPolicyVersion { get; set; }
    public bool IsDraft { get; set; }
    public string Title { get; set; } = null!;
    public string? Description { get; set; }
    public DateTime? ScheduledStartTime { get; set; }
    public string? ScheduledStartLocal { get; set; }
    public string? TimeZoneId { get; set; }
    public int DurationMinutes { get; set; }
    public string? AllowedGroup { get; set; }
    public int MaxAttempts { get; set; } = 1;
    public int PassingScore { get; set; } = 60;
    public int EntryWindowMinutes { get; set; }
    public int LobbyMinutes { get; set; }
    public bool RecordScreen { get; set; } = true;
    public bool EstimateGaze { get; set; }
    public string? DisconnectPolicy { get; set; }
    public bool RecordQuestionActivity { get; set; }
    public bool RequireDeskCamera { get; set; }
    public Guid[] GlassesStudentIds { get; set; } = [];
    public bool AllowDigitalScratchpad { get; set; }
    public bool AllowSpeech { get; set; }
    public bool FlagHeadMovement { get; set; } = true;
    public bool ShuffleQuestions { get; set; }
    public bool ShuffleOptions { get; set; }
    public List<string> AllowedObjects { get; set; } = new();

    public Guid CreatorId { get; set; }
    public List<CreateQuestionDto> Questions { get; set; } = new();
}
