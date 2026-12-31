using BusinessLogicLayer.Constants;
using BusinessLogicLayer.Services.Exams;
using BusinessLogicLayer.Services.Proctoring;
using Core.Security;
using Core.Services.Recordings;
using DataAccessLayer.Data;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace Core.Controllers.Exams;

[ApiController, Route("api/Exams"), Authorize(Roles = SystemRoles.Examiner)]
public sealed class ActiveExamsController(AppDbContext db, Core.Services.Sessions.LobbyPresence lobby,
    RecordingChecklistService checklist) : ControllerBase
{
    [HttpGet("active-summary")]
    public async Task<IActionResult> Get(CancellationToken cancellationToken)
    {
        var creator = SessionAccess.UserId(User);
        if (creator == Guid.Empty) return Forbid();
        var now = DateTime.UtcNow;
        var cards = await db.Exams
            .Where(e => !e.IsDraft && e.CreatorId == creator &&
                (e.ScheduledStartTime ?? e.CreatedAt).AddMinutes(-e.LobbyMinutes) <= now &&
                ((e.ScheduledStartTime ?? e.CreatedAt).AddMinutes(e.EntryWindowMinutes == 0 ? e.DurationMinutes : e.EntryWindowMinutes) > now ||
                 e.Sessions.Any(s => !s.IsFinished && (s.DeadlineUtc > now || s.Status == "Extended" ||
                     s.Status == "AwaitingReconnect" || s.Status == "ExtraTimeRequested"))))
            .OrderByDescending(e => e.CreatedAt).ThenByDescending(e => e.Id)
            .Select(e => new
            {
                e.Id, e.Title, e.AllowedGroup, e.DurationMinutes, e.EntryWindowMinutes,
                ScheduledStartTime = e.ScheduledStartTime ?? e.CreatedAt,
                ActiveAttempts = e.Sessions.Count(s => !s.IsFinished),
                TotalAttempts = e.Sessions.Count()
            }).ToListAsync(cancellationToken);
        var waiting = cards.Where(c => c.ScheduledStartTime > now)
            .ToDictionary(c => c.Id, c => lobby.Students(c.Id));
        var ids = waiting.Values.SelectMany(x => x).Distinct().ToArray();
        var names = ids.Length == 0 ? [] : await db.Users.Where(u => ids.Contains(u.Id))
            .ToDictionaryAsync(u => u.Id, u => u.FullName, cancellationToken);
        return Ok(cards.Select(c => new {
            c.Id, c.Title, c.AllowedGroup, c.DurationMinutes, c.EntryWindowMinutes,
            EntryClosesUtc = new ExamSchedule(c.ScheduledStartTime, c.DurationMinutes, c.EntryWindowMinutes).EntryClosesUtc,
            c.ActiveAttempts, c.TotalAttempts,
            c.ScheduledStartTime, LobbyOpen = waiting.ContainsKey(c.Id),
            LobbyStudents = waiting.GetValueOrDefault(c.Id, []).Where(names.ContainsKey).Select(id => names[id]).Order()
        }));
    }

    [HttpGet("{examId:int}/live-attempts")]
    public async Task<IActionResult> Attempts(int examId, CancellationToken cancellationToken)
    {
        var creator = SessionAccess.UserId(User);
        if (creator == Guid.Empty) return Forbid();
        var contextual = ObservationPolicy.ContextualTypes;
        var attempts = await db.Sessions
            .Where(s => s.ExamId == examId && s.Exam.CreatorId == creator)
            .OrderByDescending(s => s.StartTime).ThenByDescending(s => s.Id)
            .Select(s => new
            {
                s.Exam.ProctoringJson, s.CorrectiveGlassesAllowed, s.Id, s.ExamId, s.StudentId, StudentName = s.Student.FullName,
                s.StartTime, s.EndTime, s.DeadlineUtc, s.AnswerRevision,
                SavedCount = BusinessLogicLayer.Services.Sessions.QuestionJournal.SavedCount(s.AnswerReceiptsJson),
                LateAnswerCount = BusinessLogicLayer.Services.Sessions.LateAnswerReview.PendingCount(s.LateAnswersJson),
                s.IsFinished, s.Status, s.LastSeenAt, s.LastAnalysisAt, s.LastAudioAt,
                s.LastIdentityVerifiedAt, s.IdentityChecksCount, s.EvidenceStatus,
                s.EvidenceRevision, s.EvidenceManifestJson, s.IntegrityHistoryJson, s.IntegrityVerdict, s.AcceptedWithGap,
                IdentityVerificationSkipped = s.AdmissionId != null && s.AdmissionId.StartsWith("dev_"),
                s.MeasuredOutageSeconds, s.LastOutageSeconds, s.LastOutageStartedAt,
                Score = s.IsFinished && (s.Status == "Completed" || s.Status == "TimedOut")
                    ? (double?)s.Score : null,
                ViolationCount = s.Violations.Count(),
                PendingObservationCount = s.Violations.Count(v => v.ReviewDecision == "Pending" ||
                    v.ReviewDecision == "LegacyReviewed" || v.ReviewDecision == "InsufficientEvidence"),
                BlockingPendingObservationCount = s.Violations.Count(v => !contextual.Contains(v.ViolationType) &&
                    (v.ReviewDecision == "Pending" || v.ReviewDecision == "LegacyReviewed" || v.ReviewDecision == "InsufficientEvidence")),
                ConfirmedObservationCount = s.Violations.Count(v => v.ReviewDecision == "Confirmed")
            }).ToListAsync(cancellationToken);
        return Ok(attempts.Select(a =>
        {
            var concurrent = a.LastOutageStartedAt is DateTime start
                ? attempts.Where(other => other.StudentId != a.StudentId &&
                    ((other.LastOutageStartedAt is DateTime os && Math.Abs((os - start).TotalSeconds) <= 60) ||
                     (!other.IsFinished && other.Status is "AwaitingReconnect" or "ExtraTimeRequested" &&
                      other.LastSeenAt is DateTime ols && Math.Abs((ols - start).TotalSeconds) <= 60)))
                    .Select(other => other.StudentId).Distinct().Count()
                : 0;
            var plan = DataAccessLayer.Entities.ProctoringPolicy.Read(a.ProctoringJson);
            return new
            {
                proctoring = plan,
                recordingChecks = a.IsFinished && a.EvidenceStatus is not ("Expired" or "NotRequired") &&
                    a.IntegrityVerdict is not ("Accepted" or "Rejected" or "Retake")
                    ? checklist.ForRoster(a.Id, a.EvidenceRevision, a.StartTime, a.IntegrityHistoryJson, a.EvidenceManifestJson, plan)
                    : null,
                a.CorrectiveGlassesAllowed, a.Id, a.ExamId, a.StudentId, a.StudentName,
                a.StartTime, a.EndTime, a.DeadlineUtc, a.LateAnswerCount, a.AnswerRevision, a.SavedCount,
                a.IsFinished, a.Status, a.IntegrityVerdict, a.AcceptedWithGap, a.IdentityVerificationSkipped,
                a.LastSeenAt, a.LastAnalysisAt, a.LastAudioAt,
                a.LastIdentityVerifiedAt, a.IdentityChecksCount, a.EvidenceStatus,
                a.MeasuredOutageSeconds, a.LastOutageSeconds, concurrentOutageCount = concurrent,
                a.Score, a.ViolationCount, a.PendingObservationCount, a.BlockingPendingObservationCount,
                a.ConfirmedObservationCount
            };
        }));
    }
}
