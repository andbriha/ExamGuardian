using BusinessLogicLayer.Constants;
using BusinessLogicLayer.Services.Sessions;
using BusinessLogicLayer.Services.Proctoring;
using Core.Security;
using Core.Services.Recordings;
using Core.Services.Sessions;
using DataAccessLayer.Data;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace Core.Controllers.Reports;

[ApiController, Route("api/report-archive"), Authorize(Roles = SystemRoles.Examiner)]
[ResponseCache(NoStore = true, Location = ResponseCacheLocation.None)]
public sealed class ReportArchiveController(AppDbContext db, SessionAccess access, RosterAccess roster,
    RecordingChecklistService checklist, AttemptPolicyCache policies) : ControllerBase
{
    [HttpGet("catalog")]
    public async Task<IActionResult> Catalog(CancellationToken ct)
    {
        var owner = SessionAccess.UserId(User);
        var grants = await roster.Groups(owner);
        var students = db.Users.Where(u => u.Role == SystemRoles.Student);
        if (grants != null) students = students.Where(u => grants.Contains(u.Group ?? ""));
        var groups = await students.Select(u => u.Group ?? "").Distinct().OrderBy(g => g).ToListAsync(ct);
        var exams = await db.Exams.Where(e => e.CreatorId == owner).OrderByDescending(e => e.Id)
            .Select(e => new { e.Id, e.Title, e.AllowedGroup, e.ScheduledStartTime }).ToListAsync(ct);

        // Keep historical attempts visible if the student has since changed groups.
        var history = await access.VisibleSessions(User)
            .Where(s => students.Any(u => u.Id == s.StudentId) && s.Exam.AllowedGroup != null
                && s.Exam.AllowedGroup != "" && s.Exam.AllowedGroup != (s.Student.Group ?? ""))
            .Select(s => new { s.ExamId, Group = s.Student.Group ?? "" }).Distinct().ToListAsync(ct);
        return Ok(new { groups, exams, history });
    }

    [HttpGet]
    public async Task<IActionResult> Page(int examId, string? group, CancellationToken ct,
        int page = 1, int pageSize = 50, string? search = null, bool pendingOnly = false)
    {
        if (!Request.Query.ContainsKey("group") || examId <= 0 || pageSize is < 1 or > 100 ||
            page < 1 || page - 1 > int.MaxValue / pageSize || search?.Length > 200)
            return BadRequest();

        group ??= "";
        if (!await roster.CanGroup(SessionAccess.UserId(User), group) || !await access.OwnsExamAsync(User, examId))
            return NotFound();

        var students = db.Users.Where(u => u.Role == SystemRoles.Student && (u.Group ?? "") == group);
        var attempts = access.VisibleSessions(User).Where(s => s.ExamId == examId);
        // Choose the latest attempt before applying verdict filters, including unfinished attempts.
        var latest = attempts.Where(s => students.Any(u => u.Id == s.StudentId) &&
            !attempts.Any(other => other.StudentId == s.StudentId &&
                (other.StartTime > s.StartTime || (other.StartTime == s.StartTime && other.Id > s.Id))));
        var totals = await latest.GroupBy(s => 1).Select(g => new {
            Finished = g.Count(s => s.IsFinished),
            Accepted = g.Count(s => s.IntegrityVerdict == "Accepted" &&
                (s.AdmissionId == null || !s.AdmissionId.StartsWith("dev_")))
        }).SingleOrDefaultAsync(ct);
        var total = await students.CountAsync(ct);
        var filtered = students;
        if (pendingOnly)
            filtered = filtered.Where(u => latest.Any(s => s.StudentId == u.Id && s.IsFinished && s.IntegrityVerdict == "UnderReview"));
        if (!string.IsNullOrEmpty(search))
        {
            var query = search.ToLowerInvariant();
            filtered = filtered.Where(u => (u.FullName + " " + u.Login).ToLower().Contains(query));
        }
        var matched = filtered == students ? total : await filtered.CountAsync(ct);
        var rows = await filtered.OrderBy(u => u.FullName).ThenBy(u => u.Id)
            .Skip((page - 1) * pageSize).Take(pageSize)
            .Select(u => new { u.Id, u.FullName, u.Login, u.Group, u.Role }).ToArrayAsync(ct);
        var ids = rows.Select(u => u.Id).ToArray();
        var contextual = ObservationPolicy.ContextualTypes;
        var records = await attempts.Where(s => ids.Contains(s.StudentId))
            .OrderByDescending(s => s.StartTime).ThenByDescending(s => s.Id)
            .Select(s => new {
                s.Id, s.StudentId, StudentName = s.Student.FullName, s.ExamId, ExamTitle = s.Exam.Title,
                s.StartTime, s.EndTime, s.Score, s.PassingScoreAtStart, s.IsFinished,
                ScoreCalculated = s.IsFinished && (s.Status == "Completed" || s.Status == "TimedOut"),
                Status = s.IsFinished && s.Status == "InProgress" ? "Completed" : s.Status,
                s.EvidenceStatus, s.AcceptedWithGap, s.IntegrityVerdict,
                s.EvidenceRevision, s.IntegrityHistoryJson, s.EvidenceManifestJson,
                IntegrityNotes = s.IntegrityVerdict == "UnderReview" ? null : s.IntegrityNotes,
                CheckInMethod = CheckInAccess.MethodForReport(s.AdmissionId, s.PreviousAdmissionIds),
                IdentityVerificationSkipped = s.AdmissionId != null && s.AdmissionId.StartsWith("dev_"),
                LateAnswerCount = LateAnswerReview.PendingCount(s.LateAnswersJson),
                PendingObservationCount = s.Violations.Count(v => v.ReviewDecision == "Pending" ||
                    v.ReviewDecision == "LegacyReviewed" || v.ReviewDecision == "InsufficientEvidence"),
                BlockingPendingObservationCount = s.Violations.Count(v => !contextual.Contains(v.ViolationType) &&
                    (v.ReviewDecision == "Pending" || v.ReviewDecision == "LegacyReviewed" || v.ReviewDecision == "InsufficientEvidence")),
                ConfirmedObservationCount = s.Violations.Count(v => v.ReviewDecision == "Confirmed"),
                ViolationCount = s.Violations.Count
            }).ToListAsync(ct);
        var plans = await policies.ForRosterAsync(db, records.Select(s => (s.Id, s.StudentId)), ct);
        var sessions = records.Where(s => plans.ContainsKey(s.Id)).Select(s => new
        {
            s.Id, s.StudentId, s.StudentName, s.ExamId, s.ExamTitle, s.StartTime, s.EndTime, s.Score,
            s.PassingScoreAtStart, s.IsFinished, s.ScoreCalculated, s.Status, s.EvidenceStatus, s.AcceptedWithGap,
            s.IntegrityVerdict, s.IntegrityNotes, s.CheckInMethod, s.IdentityVerificationSkipped, s.LateAnswerCount,
            s.PendingObservationCount, s.BlockingPendingObservationCount, s.ConfirmedObservationCount, s.ViolationCount,
            Proctoring = plans[s.Id],
            RecordingChecks = checklist.ForRoster(s.Id, s.EvidenceRevision, s.StartTime, s.IntegrityHistoryJson,
                s.EvidenceManifestJson, plans[s.Id], s.IsFinished, s.EvidenceStatus, s.IntegrityVerdict)
        });
        return Ok(new { students = rows, sessions, total, matched, finished = totals?.Finished ?? 0, accepted = totals?.Accepted ?? 0 });
    }
}
