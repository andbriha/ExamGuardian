using Core.Services.Sessions;
using Core.Attributes;
using DataAccessLayer.Data;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace Core.Controllers.Internal;

[ApiController]
[Route("api/internal")]
[ApiKey]
public class InternalController(AppDbContext db, Core.Security.AttemptTokens tokens, AttemptPolicyCache policies) : ControllerBase
{
    [HttpGet("diagnostics")]
    [ResponseCache(NoStore = true, Location = ResponseCacheLocation.None)]
    public IActionResult Diagnostics([FromServices] Core.Services.Diagnostics.ExamMetrics metrics) =>
        Ok(metrics.Snapshot());

    [HttpGet("auth-sessions/{id:guid}")]
    public async Task<IActionResult> AuthSession(Guid id, Guid studentId) {
        var session = await db.AuthSessions
            .Where(s => s.Id == id && s.UserId == studentId)
            .Select(s => new { s.RevokedAt, s.ExpiresAt, s.CredentialStamp, s.User.Role, s.User.PasswordHash })
            .SingleOrDefaultAsync(HttpContext.RequestAborted);
        return session is not null && session.RevokedAt is null && session.ExpiresAt > DateTime.UtcNow && session.Role == "Student" &&
            session.CredentialStamp == BusinessLogicLayer.Services.Authentication.AuthService.Hash(session.PasswordHash) ? NoContent() : Unauthorized();
    }
    [HttpGet("sessions/{id:int}")]
    public async Task<IActionResult> Session(int id, [FromQuery] Guid studentId)
    {
        var session = await db.Sessions
            .Where(s => s.Id == id && s.StudentId == studentId)
            .Select(s => new {
                s.Id, s.StudentId, s.StartTime, s.ExamId, s.AdmissionId, s.ActiveClientId,
                s.IsFinished, s.DeadlineUtc
            }).SingleOrDefaultAsync(HttpContext.RequestAborted);
        if (session is null || session.IsFinished) return NotFound();
        if (!tokens.Validate(Request.Headers["X-Session-Token"],session.StudentId,session.Id,session.ActiveClientId,false)) return Forbid();
        if (session.DeadlineUtc <= DateTime.UtcNow) return NotFound();
        var policy = await policies.ReadAsync(db, session.Id, session.StudentId, session.ActiveClientId, HttpContext.RequestAborted);
        if (policy is null) return NotFound();
        return Ok(new { session.Id, session.StudentId, session.StartTime, serverTimeUtc = DateTime.UtcNow, session.ExamId,
            referenceId = session.AdmissionId, policy.EstimateGaze, policy.AllowSpeech, policy.FlagHeadMovement, policy.AllowedObjects });
    }

    [HttpPost("sessions/{id:int}/observed")]
    public async Task<IActionResult> Observed(int id, ObservationReceipt receipt)
    {
        var active = db.Sessions.Where(s => s.Id == id && s.StudentId == receipt.StudentId && !s.IsFinished);
        var now = DateTime.UtcNow;
        int updated;
        switch (receipt.Channel)
        {
            case "identity":
                // The instant comes from the authenticated Core session lookup, before
                // the frame was queued. Delayed receipts never refresh camera activity.
                if (receipt.ObservedAt is not { Kind: DateTimeKind.Utc } observed || observed > now ||
                    receipt.IdentityChecks is not int count || count <= 0)
                    return BadRequest();
                var matched = receipt.IdentityVerified == true;
                updated = await db.Sessions
                    .Where(s => s.Id == id && s.StudentId == receipt.StudentId &&
                                s.AdmissionId == receipt.ReferenceId && s.StartTime <= observed &&
                                (!s.IsFinished || observed <= s.EndTime))
                    .ExecuteUpdateAsync(set => set
                        .SetProperty(s => s.IdentityChecksCount, s => count > s.IdentityChecksCount ? count : s.IdentityChecksCount)
                        .SetProperty(s => s.LastIdentityVerifiedAt, s =>
                            matched && (s.LastIdentityVerifiedAt == null || s.LastIdentityVerifiedAt < observed)
                                ? observed : s.LastIdentityVerifiedAt),
                        HttpContext.RequestAborted);
                break;
            case "camera":
                var checks = Math.Max(0, receipt.IdentityChecks ?? 0);
                if (receipt.IdentityVerified == true)
                {
                    updated = await active.ExecuteUpdateAsync(set => set
                        .SetProperty(s => s.LastAnalysisAt, now)
                        .SetProperty(s => s.LastIdentityVerifiedAt, now)
                        .SetProperty(s => s.IdentityChecksCount, s => checks > s.IdentityChecksCount ? checks : s.IdentityChecksCount + 1),
                        HttpContext.RequestAborted);
                }
                else if (checks > 0)
                {
                    updated = await active.ExecuteUpdateAsync(set => set
                        .SetProperty(s => s.LastAnalysisAt, now)
                        .SetProperty(s => s.IdentityChecksCount, s => checks > s.IdentityChecksCount ? checks : s.IdentityChecksCount),
                        HttpContext.RequestAborted);
                }
                else
                {
                    updated = await active.ExecuteUpdateAsync(set => set.SetProperty(s => s.LastAnalysisAt, now), HttpContext.RequestAborted);
                }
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

public record ObservationReceipt(Guid StudentId, string Channel, bool? IdentityVerified = null, int? IdentityChecks = null, string? ReferenceId = null, DateTime? ObservedAt = null);
