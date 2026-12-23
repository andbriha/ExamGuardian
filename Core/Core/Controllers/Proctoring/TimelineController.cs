using System.Text.Json;
using System.Text.Json.Serialization;
using BusinessLogicLayer.Services.Sessions;
using BusinessLogicLayer.Constants;
using Core.Security;
using Core.Services.Privacy;
using Core.Services.Recordings;
using DataAccessLayer.Data;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace Core.Controllers.Proctoring;

// Activity samples are context only. Only explicit examiner decisions can change answers here.
[ApiController, Route("api/video/{sessionId:int}/timeline"), Authorize]
public sealed class TimelineController(AppDbContext db, SessionAccess access, RecordingStorage storage, DataAccessAuditService audit) : ControllerBase
{
    [JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
    public sealed record Sample(double Time, int Question, string Activity, double Aspect,
        double PromptTop, double PromptBottom, double Scroll, double? X, double? Y,
        double? Error, string State, int Calibration);

    [JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
    public sealed record Batch(Guid EventId, Sample[] Rows);

    private static bool Valid(Sample? row) => row is {
        Time: >= 0 and <= 86400, Question: >= 1 and <= 10000,
        Activity: "context" or "question" or "answer" or "audio" or "notes" or "notesClosed" or "inputPaused" or "inputResumed" or "scroll",
        Aspect: >= .2 and <= 8, PromptTop: >= 0 and <= 1, PromptBottom: >= 0 and <= 1,
        Scroll: >= 0 and <= 1, Calibration: >= 0 and <= 100,
        State: "tracked" or "unavailable" or "drift" or "activity"
    } && row.PromptTop <= row.PromptBottom && (row.State == "tracked"
        ? row is { X: >= -.5 and <= 1.5, Y: >= -.5 and <= 1.5, Error: > 0 and <= .35 }
        : row is { X: null, Y: null, Error: null });

    [HttpPost, Authorize(Roles = SystemRoles.Student), RequestSizeLimit(32768)]
    public async Task<IActionResult> Store(int sessionId, Batch batch, CancellationToken ct)
    {
        if (batch.EventId == Guid.Empty || batch.Rows is not { Length: > 0 and <= 64 } ||
            !batch.Rows.All(Valid)) return BadRequest();
        var token = Request.Headers["X-Evidence-Token"].ToString();
        if (!await access.CanCommandAsync(User, sessionId, token, evidence: true)) return Forbid();
        await using var tx = await db.Database.BeginTransactionAsync(ct);
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{sessionId})", ct);
        var session = await access.VisibleSessions(User).AsNoTracking().SingleOrDefaultAsync(s => s.Id == sessionId, ct);
        if (session == null || session.EvidenceStatus == "Expired" ||
            !await access.CanCommandAsync(User, sessionId, token, evidence: true)) return Forbid();
        if (!session.EstimatesGaze() &&
            ((!session.RequiresDeskCamera() && !session.RecordsQuestionActivity()) ||
             batch.Rows.Any(r => r is not { State: "activity", Aspect: 1, PromptTop: 0,
                 PromptBottom: 0, Scroll: 0, Calibration: 0 }))) return Forbid();
        if (!session.RecordsQuestionActivity() && batch.Rows.Any(r => r.Activity is "notesClosed" or "inputPaused" or "inputResumed")) return Forbid();

        var count = QuestionJournal.QuestionCount(session);
        if (batch.Rows.Any(r => r.Question > count)) return BadRequest();
        var seconds = ((session.EndTime ?? DateTime.UtcNow) - session.StartTime).TotalSeconds;
        if (batch.Rows.Any(r => r.Time > seconds + 5)) return BadRequest();

        var folder = Path.Combine(storage.SessionDirectory(sessionId), "timeline");
        Directory.CreateDirectory(folder);
        var path = Path.Combine(folder, $"{batch.EventId:N}.json");
        if (System.IO.File.Exists(path))
        {
            var existing = await System.IO.File.ReadAllTextAsync(path, ct);
            if (!batch.Rows.SequenceEqual(JsonSerializer.Deserialize<Sample[]>(existing) ?? [])) return Conflict();
        }
        else
        {
            // Bound disk use even if a client sends fresh IDs on every retry.
            if (Directory.EnumerateFiles(folder, "*.json").Take(10000).Count() >= Math.Min(10000, seconds / 3 + 16))
                return Conflict();
            var temp = path + ".tmp";
            try
            {
                await System.IO.File.WriteAllTextAsync(temp, JsonSerializer.Serialize(batch.Rows), ct);
                System.IO.File.Move(temp, path);
            }
            finally { System.IO.File.Delete(temp); }
        }
        await tx.CommitAsync(ct);
        return Ok(new { batch.EventId });
    }

    [HttpGet, Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Read(int sessionId, CancellationToken ct)
    {
        var session = await access.VisibleSessions(User).AsNoTracking().SingleOrDefaultAsync(s => s.Id == sessionId, ct);
        if (session == null || session.EvidenceStatus == "Expired" ||
            (!session.EstimatesGaze() && !session.RequiresDeskCamera() && !session.RecordsQuestionActivity())) return NotFound();
        var rows = await ReadRows(sessionId, false, ct);
        if (rows == null) return NotFound();
        await audit.RecordAsync(User, "TimelineViewed", subjectStudentId: session.StudentId, sessionId: sessionId,
            ipAddress: HttpContext.Connection.RemoteIpAddress?.ToString(), ct: ct);
        return Ok(rows);
    }

    [HttpGet("questions"), Authorize(Roles = SystemRoles.Examiner)]
    [ResponseCache(NoStore = true)]
    public async Task<IActionResult> Questions(int sessionId, CancellationToken ct)
    {
        var session = await access.VisibleSessions(User).AsNoTracking().SingleOrDefaultAsync(s => s.Id == sessionId, ct);
        if (session == null || session.EvidenceStatus == "Expired") return NotFound();
        var enabled = session.RecordsQuestionActivity();
        List<Sample>? rows = enabled ? await ReadRows(sessionId, true, ct) : [];
        if (rows == null) return NotFound();
        await audit.RecordAsync(User, "QuestionJournalViewed", subjectStudentId: session.StudentId, sessionId: sessionId,
            ipAddress: HttpContext.Connection.RemoteIpAddress?.ToString(), ct: ct);
        return Ok(new
        {
            sessionId, enabled, session.IsFinished,
            lateAnswers = LateAnswerReview.ForTeacher(session),
            questions = QuestionJournal.Review(session),
            events = rows.Select(r => new { r.Time, r.Question, r.Activity })
        });
    }

    public sealed record Decision(bool? Accept, string? Reason, bool AcknowledgeUnverifiedTime = false);

    [HttpPost("questions/{questionId:int}/decision"), Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Decide(int sessionId, int questionId, Decision decision, CancellationToken ct)
    {
        if (decision.Accept == true && !decision.AcknowledgeUnverifiedTime) return BadRequest();
        if (decision.Accept == null || string.IsNullOrWhiteSpace(decision.Reason) || decision.Reason.Length > 2000)
            return BadRequest();
        await using var tx = await db.Database.BeginTransactionAsync(ct);
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{sessionId})", ct);
        var session = await access.VisibleSessions(User).SingleOrDefaultAsync(s => s.Id == sessionId, ct);
        if (session == null) return NotFound();
        if (!LateAnswerReview.Decide(session, questionId, decision.Accept.Value,
            SessionAccess.UserId(User), decision.Reason.Trim())) return Conflict();
        await db.SaveChangesAsync(ct);
        await tx.CommitAsync(ct);
        return NoContent();
    }

    private async Task<List<Sample>?> ReadRows(int sessionId, bool activityOnly, CancellationToken ct)
    {
        var folder = Path.Combine(storage.SessionDirectory(sessionId), "timeline");
        var rows = new List<Sample>();
        if (Directory.Exists(folder))
            foreach (var path in Directory.EnumerateFiles(folder, "*.json"))
            {
                try
                {
                    var json = await System.IO.File.ReadAllTextAsync(path, ct);
                    foreach (var sample in JsonSerializer.Deserialize<Sample[]>(json) ?? [])
                        if (!activityOnly || sample.State == "activity") rows.Add(sample);
                }
                catch (FileNotFoundException) { return null; }
            }
        return rows.OrderBy(row => row.Time).ToList();
    }
}
