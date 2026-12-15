using System.Text.Json;
using DataAccessLayer.Entities;

namespace BusinessLogicLayer.Services.Sessions;

internal static class SessionGrading
{
    public static void ValidateAnswers(List<SessionQuestion> questions, Dictionary<int, int> answers)
    {
        var options = questions.ToDictionary(q => q.Id);
        foreach (var (id, choice) in answers)
        {
            if (!options.TryGetValue(id, out var question) || choice < 0 ||
                (question.MultipleAnswers ? choice >= (1 << question.OptionCount) : choice >= question.OptionCount))
                throw new ArgumentException("Invalid question or answer option.");
        }
    }

    public static void Grade(ExamSession s, Dictionary<int, int> submitted, bool timedOut)
    {
        var answers = timedOut ? JsonSerializer.Deserialize<Dictionary<int,int>>(s.SavedAnswersJson) ?? new() : submitted;
        var questions = SessionSnapshot.Questions(s.ExamSnapshotJson);
        if (questions.Count == 0) throw new InvalidOperationException("This legacy attempt has no grading snapshot. Reopen it before submission.");
        ValidateAnswers(questions, answers);
        var total = questions.Sum(q => q.Points);
        var marks = questions.ToDictionary(q => q.Id, q => answers.TryGetValue(q.Id, out var selected) && selected == q.CorrectIndex ? q.Points : 0);
        s.QuestionScoresJson = JsonSerializer.Serialize(marks);
        s.Score = total == 0 ? 0 : Math.Round(100.0 * marks.Values.Sum() / total);
        s.SavedAnswersJson = JsonSerializer.Serialize(answers);
    }
}
