using System.Text.Json;
using BusinessLogicLayer.DTOs.ExamSession;
using DataAccessLayer.Entities;

namespace BusinessLogicLayer.Services.Sessions;

public static class LateAnswerReview
{
    private static readonly TimeSpan ReviewWindow = TimeSpan.FromMinutes(5);

    private sealed record Change(int QuestionId, JsonElement? Original, JsonElement Proposed,
        double EditTime, DateTime ReceivedAt, bool? Accepted = null, Guid? Reviewer = null,
        DateTime? ReviewedAt = null, string? Reason = null);

    private static List<Change> Read(ExamSession s) =>
        JsonSerializer.Deserialize<List<Change>>(s.LateAnswersJson ?? "[]") ?? [];

    public static int PendingCount(string? json) => json == null ? 0 :
        JsonSerializer.Deserialize<List<Change>>(json)?.Count(row => row.Accepted == null) ?? 0;

    public static bool Pending(ExamSession s) => PendingCount(s.LateAnswersJson) > 0;

    // A client timestamp is a playback hint, never proof of an on-time submission.
    internal static void Capture(ExamSession s, SubmitAnswersDto dto)
    {
        if (dto.DeadlineSubmission || dto.ClientId != s.ActiveClientId
            || s.LateAnswersJson != null || s.Status is not ("TimedOut" or "TimedOutPendingGrading")
            || s.IntegrityVerdict != "UnderReview" || s.EvidenceStatus == "Expired"
            || s.DisconnectPolicy() != "Balanced" || !s.RecordsQuestionActivity() || s.EndTime == null || dto.Answers == null) return;

        // Do not discard written marks already awarded by an examiner.
        if (s.Status == "TimedOut" && SessionSnapshot.Questions(s.ExamSnapshotJson).Any(q => q.Written)) return;
        var receivedAt = DateTime.UtcNow;
        if (receivedAt < s.EndTime.Value || receivedAt - s.EndTime.Value > ReviewWindow) return;

        // An older in-flight submit cannot consume the review window for a newer offline edit.
        // Never advance the graded revision or infer an edit time from this counter.
        if (s.AnswerRevision is long current &&
            (dto.AnswerRevision is null or <= 0 or > 9007199254740991L || dto.AnswerRevision < current ||
             (dto.AnswerRevision == current && !AnswerOrdering.MatchesSnapshot(s, dto.Answers)))) return;

        // Seal even an unchanged first submission before returning the score.
        // An automatic deadline sweep must never consume this opportunity.
        s.LateAnswersJson = "[]";
        if (dto.EditTimes is not { Count: > 0 }) return;
        var duration = (s.EndTime.Value - s.StartTime).TotalSeconds;
        var saved = SessionGrading.ReadAnswers(s);
        SessionGrading.ValidateAnswers(SessionSnapshot.Questions(s.ExamSnapshotJson), dto.Answers);
        var changes = new List<Change>();
        foreach (var (id, value) in dto.Answers)
        {
            if (!dto.EditTimes.TryGetValue(id, out var time) || !double.IsFinite(time) || time < 0 || time >= duration)
                continue;
            var exists = saved.TryGetValue(id, out var original);
            if (exists && JsonElement.DeepEquals(original, value)) continue;
            changes.Add(new(id, exists ? original : null, value, time, receivedAt));
        }
        if (changes.Count == 0) return;
        s.LateAnswersJson = JsonSerializer.Serialize(changes);
        s.EvidenceRevision++;
    }

    public static object[] ForTeacher(ExamSession s)
    {
        if (s.LateAnswersJson == null) return [];
        var questions = SessionSnapshot.Questions(s.ExamSnapshotJson).ToDictionary(q => q.Id);
        return Read(s).Select(row => {
            var q = questions[row.QuestionId];
            return (object)new {
                row.QuestionId, row.EditTime, row.ReceivedAt, deadlineUtc = s.EndTime, row.Accepted, row.Reason, row.Reviewer, row.ReviewedAt,
                original = row.Original.HasValue ? QuestionJournal.DisplayAnswer(q, row.Original.Value) : null,
                proposed = QuestionJournal.DisplayAnswer(q, row.Proposed)
            };
        }).ToArray();
    }

    public static bool Decide(ExamSession s, int questionId, bool accept, Guid reviewer, string reason)
    {
        var changes = Read(s);
        var index = changes.FindIndex(c => c.QuestionId == questionId && c.Accepted == null);
        if (index < 0 || s.EvidenceStatus == "Expired" || s.IntegrityVerdict != "UnderReview"
            || s.Status is not ("TimedOut" or "TimedOutPendingGrading")) return false;
        var row = changes[index];
        if (accept)
        {
            var answers = SessionGrading.ReadAnswers(s);
            answers[questionId] = row.Proposed;
            // Preserve original receipt times. Written marks are locked until decisions are complete.
            s.SavedAnswersJson = JsonSerializer.Serialize(answers);
            SessionGrading.Grade(s, answers, timedOut: true);
        }
        changes[index] = row with { Accepted = accept, Reviewer = reviewer, Reason = reason, ReviewedAt = DateTime.UtcNow };
        s.LateAnswersJson = JsonSerializer.Serialize(changes);
        var history = JsonSerializer.Deserialize<List<object>>(s.IntegrityHistoryJson ?? "[]") ?? [];
        history.Add(new { reviewerId = reviewer, questionId, at = changes[index].ReviewedAt,
            verdict = accept ? "LateAnswerAccepted" : "LateAnswerDeclined", notes = reason });
        s.IntegrityHistoryJson = JsonSerializer.Serialize(history);
        s.EvidenceRevision++;
        return true;
    }
}
