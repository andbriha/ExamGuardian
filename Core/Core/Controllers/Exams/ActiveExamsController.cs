using BusinessLogicLayer.Constants;
using Core.Security;
using DataAccessLayer.Data;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace Core.Controllers.Exams;

[ApiController, Route("api/Exams"), Authorize(Roles = SystemRoles.Examiner)]
public sealed class ActiveExamsController(AppDbContext db) : ControllerBase
{
    [HttpGet("active-summary")]
    public async Task<IActionResult> Get(CancellationToken cancellationToken)
    {
        var creator = SessionAccess.UserId(User);
        if (creator == Guid.Empty) return Forbid();
        var now = DateTime.UtcNow;
        var cards = await db.Exams
            .Where(e => e.CreatorId == creator &&
                (e.ScheduledStartTime ?? e.CreatedAt) <= now &&
                (e.ScheduledStartTime ?? e.CreatedAt).AddMinutes(e.DurationMinutes) > now)
            .OrderByDescending(e => e.CreatedAt).ThenByDescending(e => e.Id)
            .Select(e => new
            {
                e.Id, e.Title, e.AllowedGroup, e.DurationMinutes,
                ActiveAttempts = e.Sessions.Count(s => !s.IsFinished),
                TotalAttempts = e.Sessions.Count()
            }).ToListAsync(cancellationToken);
        return Ok(cards);
    }

    [HttpGet("{examId:int}/live-attempts")]
    public async Task<IActionResult> Attempts(int examId, CancellationToken cancellationToken)
    {
        var creator = SessionAccess.UserId(User);
        if (creator == Guid.Empty) return Forbid();
        var attempts = await db.Sessions
            .Where(s => s.ExamId == examId && s.Exam.CreatorId == creator)
            .OrderByDescending(s => s.StartTime).ThenByDescending(s => s.Id)
            .Select(s => new
            {
                s.Id, s.ExamId, s.StudentId, StudentName = s.Student.FullName,
                s.IsFinished, s.Status, s.LastSeenAt, s.LastAnalysisAt, s.LastAudioAt, s.EvidenceStatus,
                Score = s.IsFinished && (s.Status == "Completed" || s.Status == "TimedOut")
                    ? (double?)s.Score : null,
                ViolationCount = s.Violations.Count(),
                PendingObservationCount = s.Violations.Count(v => v.ReviewDecision == "Pending" ||
                    v.ReviewDecision == "LegacyReviewed" || v.ReviewDecision == "InsufficientEvidence"),
                ConfirmedObservationCount = s.Violations.Count(v => v.ReviewDecision == "Confirmed")
            }).ToListAsync(cancellationToken);
        return Ok(attempts);
    }
}
