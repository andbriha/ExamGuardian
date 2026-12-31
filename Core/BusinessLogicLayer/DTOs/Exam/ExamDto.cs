namespace BusinessLogicLayer.DTOs.Exam;

public class ExamDto
{
    public DataAccessLayer.Entities.ProctoringPolicy? Proctoring { get; set; }
    public string? ProctoringSummary => Proctoring?.Summary();
    public bool RequiresPolicyClient { get; set; }
    public bool? HasReferencePhoto { get; set; }
    public bool? CorrectiveGlassesAllowed { get; set; }
    public bool IsDraft { get; set; }
    public int PolicyVersion { get; set; } = 1;
    public int Id { get; set; }
    public bool HasAttempts { get; set; }
    public string Title { get; set; } = null!;
    public string? Description { get; set; }
    public string RawContent { get; set; } = null!;
    public DateTime CreatedAt { get; set; }
    public DateTime? ScheduledStartTime { get; set; }
    public DateTime EntryClosesUtc { get; set; }
    public DateTime? ActiveDeadlineUtc { get; set; }
    public DateTime ScheduledEndTime { get; set; }
    public DateTime ServerTimeUtc { get; set; }
    public string TimeZoneId { get; set; } = "UTC";
    public int QuestionCount { get; set; }
    public int DurationMinutes { get; set; }
    public string? AllowedGroup { get; set; }
    public int MaxAttempts { get; set; } = 1;
    public int PassingScore { get; set; } = 60;
    public int EntryWindowMinutes { get; set; }
    public int LobbyMinutes { get; set; }
    public bool RecordScreen { get; set; } = true;
    public bool EstimateGaze { get; set; }
    public string DisconnectPolicy { get; set; } = "Balanced";
    public bool RecordQuestionActivity { get; set; }
    public bool RequireDeskCamera { get; set; }
    public int? DeskCheckHands { get; set; }
    public bool AllowDigitalScratchpad { get; set; }
    public bool AllowSpeech { get; set; }
    public bool FlagHeadMovement { get; set; } = true;
    public bool ShuffleQuestions { get; set; }
    public bool ShuffleOptions { get; set; }
    public List<string> AllowedObjects { get; set; } = new();
    public List<string> EnvironmentOverrides { get; set; } = new();

    public Guid CreatorId { get; set; }

    public List<QuestionDto> Questions { get; set; } = new();
}
public class QuestionDto
{
    public bool MultipleAnswers { get; set; }
    public bool HasAudio { get; set; }
    public string ReportCategory { get; set; } = "General";
    public int Id { get; set; }
    public string Text { get; set; } = null!;
    public InteractionView? Interaction { get; set; }
    public bool Written { get; set; }
    public int Points { get; set; }
    public int OrderIndex { get; set; }
    public List<QuestionOptionDto> Options { get; set; } = new();
}

// Додаємо DTO для варіантів відповіді
public class QuestionOptionDto
{
    public int Id { get; set; }
    public string Text { get; set; } = null!;
    public int OrderIndex { get; set; }
}
