using System.Text.Json.Serialization;

namespace BusinessLogicLayer.DTOs.Exam;

public sealed class ExamAuthoringDto
{
    public DataAccessLayer.Entities.ProctoringPolicy? Proctoring { get; set; }
    public bool IsDraft { get; set; }
    public int PolicyVersion { get; set; } = 1;
    public int Id { get; set; }
    public string Title { get; set; } = null!;
    public string? Description { get; set; }
    public DateTime ScheduledStartTime { get; set; }
    public string ScheduledStartLocal { get; set; } = "";
    public string TimeZoneId { get; set; } = "Europe/Chisinau";
    public int DurationMinutes { get; set; }
    public string? AllowedGroup { get; set; }
    public int MaxAttempts { get; set; } = 1;
    public int PassingScore { get; set; } = 60;
    public int EntryWindowMinutes { get; set; }
    public int LobbyMinutes { get; set; }
    public bool RecordScreen { get; set; } = true;
    public bool EstimateGaze { get; set; }
    public string DisconnectPolicy { get; set; } = "Strict";
    public bool RecordQuestionActivity { get; set; }
    public bool RequireDeskCamera { get; set; }
    public bool AllowDigitalScratchpad { get; set; }
    public bool AllowSpeech { get; set; }
    public bool FlagHeadMovement { get; set; } = true;
    public bool ShuffleQuestions { get; set; }
    public bool ShuffleOptions { get; set; }
    public List<string> AllowedObjects { get; set; } = new();
    public Guid[] GlassesStudentIds { get; set; } = [];
    public bool HasAttempts { get; set; }
    public List<AuthoringQuestionDto> Questions { get; set; } = new();
}

public sealed class AuthoringQuestionDto
{
    public int Id { get; set; }
    public string Text { get; set; } = null!;
    public int Points { get; set; } = 1;
    public string ReportCategory { get; set; } = "General";
    public bool Written { get; set; }
    public bool MultipleAnswers { get; set; }
    public int CorrectIndex { get; set; }
    public int[]? CorrectIndices { get; set; }
    public InteractionKey? Interaction { get; set; }
    public bool HasAudio { get; set; }
    public int AudioBytes { get; set; }
    public int OrderIndex { get; set; }
    public List<string> Options { get; set; } = new();
}

public sealed class ExtendExamTimeDto
{
    public Guid OperationId { get; set; }
    public int Minutes { get; set; }
    public string Reason { get; set; } = "";
}

public sealed record ExtendedSessionAudit(int SessionId, Guid StudentId, DateTime NewDeadlineUtc);
public sealed record SkippedSession(int SessionId, string Reason);

public sealed class ExtendExamTimeResultDto
{
    public int ExamId { get; set; }
    public int AddedMinutes { get; set; }
    public int UpdatedSessions { get; set; }
    public List<SkippedSession> SkippedSessions { get; set; } = new();
    public List<ExtendedSessionAudit> AffectedSessions { get; set; } = new();
}
