using System.Text.Json;
using DataAccessLayer.Entities;

namespace BusinessLogicLayer.Services.Sessions;

public static class QuestionJournal
{
    public sealed record Question(int Id, int Number, string? Prompt, bool Saved, double? SavedAt,
        string[] Options, string[]? FinalAnswer);

    // Record only the most recent change accepted for each answer, never draft history.
    internal static void SaveAnswers(ExamSession session, Dictionary<int, JsonElement> answers)
    {
        if (session.RecordsQuestionActivity() && session.EvidenceStatus != "Expired")
        {
            var previous = SessionGrading.ReadAnswers(session);
            var receipts = Receipts(session);
            var now = Math.Max(0, (DateTime.UtcNow - session.StartTime).TotalSeconds);
            foreach (var id in previous.Keys.Except(answers.Keys)) receipts.Remove(id);
            foreach (var (id, answer) in answers)
                if (!previous.TryGetValue(id, out var old) || !JsonElement.DeepEquals(old, answer))
                    receipts[id] = now;
            session.AnswerReceiptsJson = JsonSerializer.Serialize(receipts);
        }
        session.SavedAnswersJson = JsonSerializer.Serialize(answers);
    }

    // The roster needs only a count. Do not load answer text or the grading snapshot.
    public static int? SavedCount(string? receipts)
    {
        if (receipts is null) return null;
        using var doc = JsonDocument.Parse(receipts);
        return doc.RootElement.EnumerateObject().Count();
    }

    public static int QuestionCount(ExamSession session)
    {
        using var doc = JsonDocument.Parse(session.ExamSnapshotJson ?? "[]");
        var root = doc.RootElement;
        return (root.ValueKind == JsonValueKind.Array ? root : root.GetProperty("Questions")).GetArrayLength();
    }

    // Never serialize the grading snapshot or a student's draft into the activity feed.
    public static Question[] Review(ExamSession session)
    {
        var answers = SessionGrading.ReadAnswers(session);
        var receipts = Receipts(session);
        var gradedOrSubmitted = session.IsFinished &&
            session.Status is "Completed" or "TimedOut" or "PendingGrading" or "TimedOutPendingGrading";
        return SessionSnapshot.Questions(session.ExamSnapshotJson).Select((q, i) =>
        {
            var saved = answers.TryGetValue(q.Id, out var answer);
            return new Question(q.Id, i + 1, q.Text, saved,
                receipts.TryGetValue(q.Id, out var time) ? time : null,
                q.ShuffledChoices ?? q.Options ?? [],
                gradedOrSubmitted && saved ? DisplayAnswer(q, answer) : null);
        }).ToArray();
    }

    internal static string[] DisplayAnswer(SessionQuestion question, JsonElement answer)
    {
        if (answer.ValueKind == JsonValueKind.String) return [answer.GetString()!];
        if (answer.ValueKind == JsonValueKind.Array)
            return answer.EnumerateArray().Select((value, i) =>
            {
                var label = question.Interaction?.Kind == "matching"
                    ? question.Interaction.Rows[i].Prompt : $"Part {i + 1}";
                var text = value.GetString();
                return $"{label} — {(string.IsNullOrWhiteSpace(text) ? "Blank" : text)}";
            }).ToArray();

        var choice = answer.GetInt32();
        return (question.Options ?? []).Where((_, index) =>
            question.MultipleAnswers ? (choice & (1 << index)) != 0 : index == choice).ToArray();
    }

    private static Dictionary<int, double> Receipts(ExamSession session) =>
        JsonSerializer.Deserialize<Dictionary<int, double>>(session.AnswerReceiptsJson ?? "{}") ?? [];
}
