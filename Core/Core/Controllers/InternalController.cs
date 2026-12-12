using System.Text.Json;
using Core.Attributes;
using DataAccessLayer.Data;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace Core.Controllers;

[ApiController]
[Route("api/internal")]
[ApiKey]
public class InternalController(AppDbContext db, Core.Security.AttemptTokens tokens) : ControllerBase
{
    [HttpGet("auth-sessions/{id:guid}")]
    public async Task<IActionResult> AuthSession(Guid id, Guid studentId) {
        var session = await db.AuthSessions
            .Where(s => s.Id == id && s.UserId == studentId)
            .Select(s => new { s.RevokedAt, s.ExpiresAt, s.CredentialStamp, s.User.Role, s.User.PasswordHash })
            .SingleOrDefaultAsync(HttpContext.RequestAborted);
        return session is not null && session.RevokedAt is null && session.ExpiresAt > DateTime.UtcNow && session.Role == "Student" &&
            session.CredentialStamp == BusinessLogicLayer.Services.AuthService.Hash(session.PasswordHash) ? NoContent() : Unauthorized();
    }
    [HttpGet("sessions/{id:int}")]
    public async Task<IActionResult> Session(int id, [FromQuery] Guid studentId)
    {
        var session = await db.Sessions
            .Where(s => s.Id == id && s.StudentId == studentId)
            .Select(s => new {
                s.Id, s.StudentId, s.StartTime, s.ExamId, s.AdmissionId, s.ActiveClientId,
                s.IsFinished, s.DeadlineUtc, s.ExamSnapshotJson,
                s.Exam.AllowSpeech, s.Exam.FlagHeadMovement, s.Exam.AllowedObjectsJson
            }).SingleOrDefaultAsync(HttpContext.RequestAborted);
        if (session is null || session.IsFinished) return NotFound();
        if (!tokens.Validate(Request.Headers["X-Session-Token"],session.StudentId,session.Id,session.ActiveClientId,false)) return Forbid();
        if (session.DeadlineUtc <= DateTime.UtcNow) return NotFound();
        using var snapshot = JsonDocument.Parse(session.ExamSnapshotJson ?? "{}");
        var root=snapshot.RootElement;
        bool Policy(string key, bool fallback) => root.ValueKind == JsonValueKind.Object && root.TryGetProperty(key,out var value) ? value.GetBoolean() : fallback;
        var allowed = root.ValueKind == JsonValueKind.Object && root.TryGetProperty("AllowedObjects",out var objects)
            ? JsonSerializer.Deserialize<List<string>>(objects.GetRawText()) : JsonSerializer.Deserialize<List<string>>(session.AllowedObjectsJson);
        return Ok(new { session.Id, session.StudentId, session.StartTime, session.ExamId, referenceId=session.AdmissionId, allowSpeech=Policy("AllowSpeech",session.AllowSpeech), flagHeadMovement=Policy("FlagHeadMovement",session.FlagHeadMovement), allowedObjects=allowed });
    }

    [HttpPost("sessions/{id:int}/observed")]
    public async Task<IActionResult> Observed(int id, ObservationReceipt receipt)
    {
        var active = db.Sessions.Where(s => s.Id == id && s.StudentId == receipt.StudentId && !s.IsFinished);
        var now = DateTime.UtcNow;
        int updated;
        switch (receipt.Channel)
        {
            case "camera":
                updated = await active.ExecuteUpdateAsync(set => set.SetProperty(s => s.LastAnalysisAt, now), HttpContext.RequestAborted);
                break;
            case "audio":
                updated = await active.ExecuteUpdateAsync(set => set.SetProperty(s => s.LastAudioAt, now), HttpContext.RequestAborted);
                break;
            default:
                return BadRequest();
        }
        return updated == 1 ? NoContent() : NotFound();
    }
}

public record ObservationReceipt(Guid StudentId, string Channel);
