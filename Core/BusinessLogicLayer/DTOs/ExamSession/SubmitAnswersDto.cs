using System.Text.Json;
namespace BusinessLogicLayer.DTOs.ExamSession;

public class SubmitAnswersDto
{
    [System.Text.Json.Serialization.JsonIgnore] public string? ClientId { get; set; }
    [System.Text.Json.Serialization.JsonIgnore] public bool DeadlineSubmission { get; set; }
    public bool LocalTimerElapsed { get; set; }
    public bool RequestExtraTime { get; set; }
    public int SessionId { get; set; }
    public Dictionary<int, double>? EditTimes { get; set; }
    public long? AnswerRevision { get; set; }
    public Guid SubmissionId { get; set; }
    public Dictionary<int, JsonElement> Answers { get; set; } = new();
}
