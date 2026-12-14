using System.Text.Json;
using DataAccessLayer.Entities;

namespace BusinessLogicLayer.Services.Sessions;

public record SessionQuestion(int Id, int Points, int CorrectIndex, int OptionCount, string? Text = null, string[]? Options = null, string ReportCategory = "Тестові завдання");

internal static class SessionSnapshot
{
    public static string Create(Exam exam) => JsonSerializer.Serialize(new
    {
        exam.Title,
        exam.Description,
        exam.DurationMinutes,
        exam.PassingScore,
        exam.AllowDigitalScratchpad,
        exam.AllowSpeech,
        exam.FlagHeadMovement,
        AllowedObjects = JsonSerializer.Deserialize<List<string>>(exam.AllowedObjectsJson),
        Questions = exam.Questions.OrderBy(q => q.OrderIndex).Select(q => new SessionQuestion(
            q.Id, q.Points, q.CorrectIndex, q.Options.Count, q.Text,
            q.Options.OrderBy(o => o.OrderIndex).Select(o => o.Text).ToArray(), q.ReportCategory))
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
