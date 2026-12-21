using System.Text.Json;
using BusinessLogicLayer.DTOs.Exam;
using DataAccessLayer.Entities;

namespace BusinessLogicLayer.Services.Sessions;

public record SessionQuestion(int Id, int Points, int CorrectIndex, int OptionCount, string? Text = null, string[]? Options = null, string ReportCategory = "General", bool MultipleAnswers = false, string? AudioHash = null, InteractionKey? Interaction = null, string[]? ShuffledChoices = null)
{
    [System.Text.Json.Serialization.JsonIgnore]
    public bool Written => OptionCount == 0 && Interaction == null;
}

internal static class SessionSnapshot
{
    public static string Create(Exam exam) => JsonSerializer.Serialize(new
    {
        exam.Title,
        exam.Description,
        exam.DurationMinutes,
        exam.PassingScore,
        exam.RecordScreen,
        exam.EstimateGaze,
        ActivityPolicyVersion = 1,
        exam.DisconnectPolicy,
        exam.RecordQuestionActivity,
        exam.RequireDeskCamera,
        exam.AllowDigitalScratchpad,
        exam.AllowSpeech,
        exam.FlagHeadMovement,
        AllowedObjects = JsonSerializer.Deserialize<List<string>>(exam.AllowedObjectsJson),
        Questions = exam.Questions.OrderBy(q => q.OrderIndex).Select(q =>
        {
            var key = InteractionKey.Read(q.InteractionJson);
            return new SessionQuestion(
            q.Id, q.Points, q.CorrectIndex, q.Options.Count, q.Text,
            q.Options.OrderBy(o => o.OrderIndex).Select(o => o.Text).ToArray(), q.ReportCategory, q.MultipleAnswers, q.AudioHash, key, InteractionKey.ShuffleChoices(key));
        })
    });

    public static List<SessionQuestion> Questions(string? json)
    {
        using var doc = JsonDocument.Parse(json ?? "[]");
        return Questions(doc.RootElement);
    }

    public static List<SessionQuestion> Questions(JsonElement root)
    {
        // Earlier attempts stored just the array of questions.
        var items = root.ValueKind == JsonValueKind.Array ? root : root.GetProperty("Questions");
        return items.Deserialize<List<SessionQuestion>>() ?? new();
    }
}
