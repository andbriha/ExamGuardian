using Core.Services.Privacy;
using Core.Services.Recordings;
using BusinessLogicLayer.Services.Sessions;
using System.Text.Json;
using BusinessLogicLayer.Constants;
using Core.Security;
using DataAccessLayer.Data;
using DataAccessLayer.Entities;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace Core.Controllers.Sessions;

[ApiController, Authorize, Route("api/ExamSessions/{id:int}/interruption")]
public sealed class InterruptionController(AppDbContext db, SessionAccess access, RecordingStorage storage, DataAccessAuditService audit) : ControllerBase
{
    [HttpPost, Authorize(Roles = SystemRoles.Student), RequestSizeLimit(3_000_000)]
    public async Task<IActionResult> RequestResume(int id, Appeal appeal)
    {
        if (string.IsNullOrWhiteSpace(appeal.Reason) || appeal.Reason.Length > 1000) return BadRequest();
        if (appeal.Photo is { } bytes && (bytes.Length is < 4 or > 2_000_000 ||
            bytes[0] != 255 || bytes[1] != 216 || bytes[^2] != 255 || bytes[^1] != 217)) return BadRequest();
        await using var tx = await db.Database.BeginTransactionAsync();
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{id})");
        var session = await access.VisibleSessions(User).SingleOrDefaultAsync(s => s.Id == id);
        if (session == null) return NotFound();
        if (session.IsFinished || session.DeadlineUtc <= DateTime.UtcNow || session.Status is not ("InProgress" or "Extended"))
            return Conflict();
        if (appeal.Photo != null) {
            Directory.CreateDirectory(Path.GetDirectoryName(storage.Photo(id))!);
            await System.IO.File.WriteAllBytesAsync(storage.Photo(id), appeal.Photo, HttpContext.RequestAborted);
        } else if (System.IO.File.Exists(storage.Photo(id))) System.IO.File.Delete(storage.Photo(id));
        session.Status = "ResumeRequested";
        // No attempt token is issued while waiting. Only this login can consume approval.
        session.ActiveClientId = "resume:" + User.FindFirst("sid")!.Value;
        Record(session, appeal.Reason.Trim());
        await db.SaveChangesAsync();
        await tx.CommitAsync();
        return Ok(new { session.Status });
    }

    [HttpGet, Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Details(int id)
    {
        var session = await access.VisibleSessions(User).AsNoTracking().SingleOrDefaultAsync(s => s.Id == id);
        if (session == null || session.Status != "ResumeRequested") return NotFound();
        var history = JsonSerializer.Deserialize<JsonElement[]>(session.IntegrityHistoryJson!)!;
        var last = history.Last(h => h.GetProperty("verdict").GetString() == "ResumeRequested");
        Response.Headers.CacheControl = "no-store";
        var photo = System.IO.File.Exists(storage.Photo(id)) ? await System.IO.File.ReadAllBytesAsync(storage.Photo(id)) : null;
        await audit.RecordAsync(User, "InterruptionDetailsViewed", subjectStudentId: session.StudentId, sessionId: id,
            resource: photo is not null ? "with-photo" : "text-only", ipAddress: HttpContext.Connection.RemoteIpAddress?.ToString());
        return Ok(new { reason = last.GetProperty("notes"), at = last.GetProperty("at"), photo });
    }

    public sealed record Extension(int? Minutes, string? Reason);

    [HttpPost("extra-time"), Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> ExtraTimeDecision(int id, Extension decision)
    {
        if (decision.Minutes is null or < 0 or > 15 || string.IsNullOrWhiteSpace(decision.Reason)
            || decision.Reason.Length > 1000) return BadRequest();
        await using var tx = await db.Database.BeginTransactionAsync();
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{id})");
        var session = await access.VisibleSessions(User).SingleOrDefaultAsync(s => s.Id == id);
        if (session == null) return NotFound();
        if (!ExtraTime.Decide(session, SessionAccess.UserId(User), decision.Minutes.Value, decision.Reason.Trim()))
            return Conflict();
        await db.SaveChangesAsync();
        await tx.CommitAsync();
        return NoContent();
    }

    [HttpPost("decision"), Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Decide(int id, Decision decision)
    {
        if (decision.Allow is null || string.IsNullOrWhiteSpace(decision.Notes) || decision.Notes.Length > 1000)
            return BadRequest();
        await using var tx = await db.Database.BeginTransactionAsync();
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{id})");
        var session = await access.VisibleSessions(User).SingleOrDefaultAsync(s => s.Id == id);
        if (session == null) return NotFound();
        if (session.IsFinished || session.Status != "ResumeRequested") return Conflict();
        var history = JsonSerializer.Deserialize<JsonElement[]>(session.IntegrityHistoryJson!)!;
        if (history.Last().GetProperty("at").GetDateTime() != decision.At) return Conflict();
        var now = DateTime.UtcNow;
        if (decision.Allow.Value) {
            if (session.DeadlineUtc <= now) return Conflict();
            session.Status = "ResumeApproved";
        } else {
            session.Status = "AccessClosed";
            session.IsFinished = true;
            session.EndTime = now;
            session.IntegrityVerdict = ExamSession.Retake;
            session.IntegrityReviewedAt = now;
            session.IntegrityReviewedBy = SessionAccess.UserId(User);
            session.IntegrityNotes = decision.Notes.Trim();
        }
        Record(session, decision.Notes.Trim());
        await db.SaveChangesAsync();
        await tx.CommitAsync();
        return Ok(new { session.Status });
    }

    private void Record(ExamSession session, string notes)
    {
        var history = JsonSerializer.Deserialize<List<object>>(session.IntegrityHistoryJson ?? "[]") ?? [];
        history.Add(new { verdict = session.Status, at = DateTime.UtcNow, reviewerId = SessionAccess.UserId(User), notes });
        session.IntegrityHistoryJson = JsonSerializer.Serialize(history);
    }

    public record Appeal(string Reason, byte[]? Photo);
    public record Decision(bool? Allow, string Notes, DateTime At);
}
