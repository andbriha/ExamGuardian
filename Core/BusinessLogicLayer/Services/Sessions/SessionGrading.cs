using System.Text.Json;
using DataAccessLayer.Entities;

namespace BusinessLogicLayer.Services.Sessions;

internal static class SessionGrading
{
    public static void ValidateAnswers(List<SessionQuestion> questions, Dictionary<int, JsonElement> answers)
    {
        var byId = questions.ToDictionary(q => q.Id);
        foreach (var (id, value) in answers)
        {
            if (!byId.TryGetValue(id, out var q)) throw new ArgumentException("Unknown question.");
            if (q.Interaction != null)
            {
                q.Interaction.ValidateResponse(value);
                continue;
            }
            if (q.Written)
            {
                if (value.ValueKind != JsonValueKind.String || value.GetString()!.Length > 4000)
                    throw new ArgumentException("A written answer must be text of up to 4000 characters.");
                continue;
            }
            var limit = q.MultipleAnswers ? 1 << q.OptionCount : q.OptionCount;
            if (value.ValueKind != JsonValueKind.Number || !value.TryGetInt32(out var choice) || choice < 0 || choice >= limit)
                throw new ArgumentException("Invalid answer option.");
        }
    }

    public static void Grade(ExamSession s, Dictionary<int, JsonElement> submitted, bool timedOut)
    {
        var answers = timedOut ? ReadAnswers(s) : submitted;
        var questions = SessionSnapshot.Questions(s.ExamSnapshotJson);
        if (questions.Count == 0) throw new InvalidOperationException("This legacy attempt has no grading snapshot. Reopen it before submission.");
        ValidateAnswers(questions, answers);
        var marks = questions.Where(q => !q.Written).ToDictionary(q => q.Id,
            q => answers.TryGetValue(q.Id, out var selected) &&
                (q.Interaction?.IsCorrect(selected) ?? (selected.GetInt32() == q.CorrectIndex)) ? q.Points : 0);
        if (!timedOut) QuestionJournal.SaveAnswers(s, answers);
        s.QuestionScoresJson = JsonSerializer.Serialize(marks);
        if (marks.Count < questions.Count)
        {
            s.Status = timedOut ? "TimedOutPendingGrading" : "PendingGrading";
            return;
        }
        FinalizeScore(s, questions, marks, timedOut);
    }

    public static Dictionary<int, JsonElement> ReadAnswers(ExamSession s) =>
        JsonSerializer.Deserialize<Dictionary<int, JsonElement>>(s.SavedAnswersJson) ?? new();

    public static bool Pending(ExamSession s) => s.IsFinished && s.Status is "PendingGrading" or "TimedOutPendingGrading";

    public static void ApplyMarks(ExamSession s, Dictionary<int, int> awards)
    {
        var questions = SessionSnapshot.Questions(s.ExamSnapshotJson);
        var written = questions.Where(q => q.Written).ToList();
        if (awards.Count != written.Count || written.Any(q =>
            !awards.TryGetValue(q.Id, out var points) || points < 0 || points > q.Points))
            throw new ArgumentException("Provide a valid mark for each written response.");
        var marks = JsonSerializer.Deserialize<Dictionary<int, int>>(s.QuestionScoresJson!)!;
        foreach (var (id, points) in awards) marks.Add(id, points);
        s.QuestionScoresJson = JsonSerializer.Serialize(marks);
        FinalizeScore(s, questions, marks, s.Status == "TimedOutPendingGrading");
    }

    private static void FinalizeScore(ExamSession s, List<SessionQuestion> questions, Dictionary<int, int> marks, bool timedOut)
    {
        var total = questions.Sum(q => q.Points);
        s.Score = total == 0 ? 0 : Math.Round(100.0 * marks.Values.Sum() / total);
        s.Status = timedOut ? "TimedOut" : "Completed";
    }
}
