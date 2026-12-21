using System.Text.Json;
using BusinessLogicLayer.DTOs.ExamSession;
using DataAccessLayer.Entities;

namespace BusinessLogicLayer.Services.Sessions;

public static class ExtraTime
{
    public const int WindowMinutes = 5;

    // Called under the same per-attempt lock as saving, submission and the deadline worker.
    public static bool WaitForDecision(ExamSession s, SubmitAnswersDto dto, DateTime deadline, DateTime now)
    {
        // A retry after approval must never count as the student's final submission.
        if (now < deadline)
        {
            if (!dto.RequestExtraTime) return false;
            if (s.Status == "Extended") return true;
            throw new InvalidOperationException("The deadline has not elapsed.");
        }
        if (now >= deadline.AddMinutes(WindowMinutes) ||
            s.Status is not ("InProgress" or "AwaitingReconnect" or "ExtraTimeRequested") ||
            s.DisconnectPolicy() != "Lenient") return false;
        if (s.Status == "ExtraTimeRequested") return true;
        // Only a server-observed gap is eligible. A gap does not prove an accidental outage.
        if (s.LastSeenAt == null || s.LastSeenAt > deadline.AddSeconds(-10)) return false;
        if (dto.DeadlineSubmission) s.Status = "AwaitingReconnect";
        else if (dto.RequestExtraTime)
        {
            s.Status = "ExtraTimeRequested";
            s.LastSeenAt = now;
        }
        else return false;
        return true;
    }

    public static bool Decide(ExamSession s, Guid reviewer, int minutes, string reason)
    {
        var now = DateTime.UtcNow;
        if (s.IsFinished || s.Status != "ExtraTimeRequested" || s.DeadlineUtc is not DateTime deadline ||
            now < deadline || now >= deadline.AddMinutes(WindowMinutes) || s.DisconnectPolicy() != "Lenient")
            return false;

        if (minutes == 0)
        {
            SessionGrading.Grade(s, SessionGrading.ReadAnswers(s), timedOut: true);
            s.IsFinished = true;
            s.EndTime = deadline;
        }
        else
        {
            s.Status = "Extended";
            s.DeadlineUtc = now.AddMinutes(minutes);
        }
        var history = JsonSerializer.Deserialize<List<object>>(s.IntegrityHistoryJson ?? "[]") ?? [];
        history.Add(new { reviewerId = reviewer, at = now, verdict = minutes == 0 ? "ExtraTimeDenied" : "ExtraTimeGranted",
            notes = reason, minutes, originalDeadline = deadline, newDeadline = s.DeadlineUtc });
        s.IntegrityHistoryJson = JsonSerializer.Serialize(history);
        s.EvidenceRevision++;
        return true;
    }
}
