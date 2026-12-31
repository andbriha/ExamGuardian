using System.Text.Json;
using BusinessLogicLayer.DTOs.Exam;
using DataAccessLayer.Entities;

namespace BusinessLogicLayer.Services.Sessions;

public record SessionQuestion(int Id, int Points, int CorrectIndex, int OptionCount, string? Text = null, string[]? Options = null, string ReportCategory = "General", bool MultipleAnswers = false, string? AudioHash = null, InteractionKey? Interaction = null, string[]? ShuffledChoices = null, int? OriginalOrder = null)
{
    [System.Text.Json.Serialization.JsonIgnore]
    public bool Written => OptionCount == 0 && Interaction == null;
}

internal static class SessionSnapshot
{
    public static string Create(Exam exam)
    {
        var questions = exam.Questions.OrderBy(q => q.OrderIndex).ToArray();
        if (exam.ShuffleQuestions && questions.Length > 1)
            System.Security.Cryptography.RandomNumberGenerator.Shuffle(questions.AsSpan());

        return JsonSerializer.Serialize(new
        {
            Proctoring = ProctoringPolicy.For(exam),
            exam.Title,
            exam.Description,
            exam.DurationMinutes,
            exam.EntryWindowMinutes,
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
            exam.ShuffleQuestions,
            exam.ShuffleOptions,
            AllowedObjects = JsonSerializer.Deserialize<List<string>>(exam.AllowedObjectsJson),
            Questions = questions.Select(q =>
            {
                var key = InteractionKey.Read(q.InteractionJson);
                var options = q.Options.OrderBy(o => o.OrderIndex).Select(o => o.Text).ToArray();
                var correctIndex = q.CorrectIndex;
                if (exam.ShuffleOptions && options.Length >= 2)
                {
                    var perm = Enumerable.Range(0, options.Length).ToArray();
                    System.Security.Cryptography.RandomNumberGenerator.Shuffle(perm.AsSpan());
                    options = perm.Select(i => options[i]).ToArray();
                    if (q.MultipleAnswers)
                    {
                        var remapped = 0;
                        for (var newIdx = 0; newIdx < perm.Length; newIdx++)
                            if ((q.CorrectIndex & (1 << perm[newIdx])) != 0)
                                remapped |= 1 << newIdx;
                        correctIndex = remapped;
                    }
                    else
                    {
                        correctIndex = Array.IndexOf(perm, q.CorrectIndex);
                    }
                }
                return new SessionQuestion(
                    q.Id, q.Points, correctIndex, q.Options.Count, q.Text,
                    options, q.ReportCategory, q.MultipleAnswers, q.AudioHash, key,
                    InteractionKey.ShuffleChoices(key), q.OrderIndex + 1);
            })
        });
    }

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
