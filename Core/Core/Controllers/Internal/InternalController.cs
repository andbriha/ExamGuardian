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
    private const int FinalAnalysisGraceSeconds = 10;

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
    public async Task<IActionResult> Session(int id, [FromQuery] Guid studentId, [FromQuery] int? captureSeconds = null)
    {
        var now = DateTime.UtcNow;
        var session = await db.Sessions
            .Where(s => s.Id == id && s.StudentId == studentId)
            .Select(s => new {
                s.Id, s.StudentId, s.StartTime, s.EndTime, s.Status, s.ExamId, s.AdmissionId, s.ActiveClientId,
                s.IsFinished, s.DeadlineUtc
            }).SingleOrDefaultAsync(HttpContext.RequestAborted);
        if (session is null) return NotFound();

        var active = !session.IsFinished && (session.DeadlineUtc is null || session.DeadlineUtc > now);
        DateTime effectiveNow;
        if (active)
        {
            if (!tokens.Validate(Request.Headers["X-Session-Token"], session.StudentId, session.Id, session.ActiveClientId, false))
                return Forbid();
            effectiveNow = now;
        }
        else
        {
            // Allow a brief post-submission or deadline drain only for media captured before the attempt ended.
            if (captureSeconds is not int captured || captured < 0)
                return NotFound();
            var drainStatusAllowed = session.IsFinished
                ? session.Status is "Completed" or "TimedOut" or "PendingGrading" or "TimedOutPendingGrading" or "InProgress" or "Extended"
                : session.Status is "InProgress" or "Extended";
            if (!drainStatusAllowed)
                return NotFound();
            DateTime? boundary = session.IsFinished ? session.EndTime : session.DeadlineUtc;
            if (boundary is not DateTime endedAt || endedAt < session.StartTime)
                return NotFound();
            if (now > endedAt.AddSeconds(FinalAnalysisGraceSeconds) || session.StartTime.AddSeconds(captured) > endedAt)
                return NotFound();
            if (!tokens.Validate(Request.Headers["X-Session-Token"], session.StudentId, session.Id, session.ActiveClientId, false))
                return Forbid();
            effectiveNow = endedAt;
        }

        var policy = await policies.ReadAsync(db, session.Id, session.StudentId, session.ActiveClientId,
            HttpContext.RequestAborted, allowFinished: !active);
        if (policy is null) return NotFound();
        return Ok(new { session.Id, session.StudentId, session.StartTime, serverTimeUtc = effectiveNow, session.ExamId,
            referenceId = policy.Proctoring.Identity == "Off" ? null : session.AdmissionId, policy.Proctoring, policy.EstimateGaze, policy.AllowSpeech, policy.FlagHeadMovement, policy.AllowedObjects });
    }

    [HttpPost("sessions/{id:int}/observed")]
    public async Task<IActionResult> Observed(int id, ObservationReceipt receipt)
    {
        var plan = await policies.ForReceiptAsync(db, id, receipt.StudentId, HttpContext.RequestAborted);
        if (plan is null) return NotFound();
        if ((receipt.Channel == "camera" && !plan.AnalyzeFace) ||
            (receipt.Channel == "audio" && plan.Microphone != "RecordAndFlagSpeech") ||
            (plan.Identity == "Off" && (receipt.Channel == "identity" || receipt.IdentityVerified == true || receipt.IdentityChecks > 0)))
            return BadRequest("This analysis channel is disabled for the attempt.");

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
            {
                var checks = Math.Max(0, receipt.IdentityChecks ?? 0);
                if (receipt.ObservedAt is DateTime observedAt)
                {
                    if (observedAt.Kind != DateTimeKind.Utc || observedAt > now)
                        return BadRequest();
                    var scoped = db.Sessions.Where(s =>
                        s.Id == id && s.StudentId == receipt.StudentId &&
                        s.StartTime <= observedAt &&
                        (!s.IsFinished || (s.EndTime != null && observedAt <= s.EndTime)));
                    if (receipt.IdentityVerified == true)
                    {
                        updated = await scoped.ExecuteUpdateAsync(set => set
                            .SetProperty(s => s.LastAnalysisAt, s =>
                                s.LastAnalysisAt == null || s.LastAnalysisAt < observedAt ? observedAt : s.LastAnalysisAt)
                            .SetProperty(s => s.LastIdentityVerifiedAt, s =>
                                s.LastIdentityVerifiedAt == null || s.LastIdentityVerifiedAt < observedAt ? observedAt : s.LastIdentityVerifiedAt)
                            .SetProperty(s => s.IdentityChecksCount, s => checks > s.IdentityChecksCount ? checks : s.IdentityChecksCount + 1),
                            HttpContext.RequestAborted);
                    }
                    else if (checks > 0)
                    {
                        updated = await scoped.ExecuteUpdateAsync(set => set
                            .SetProperty(s => s.LastAnalysisAt, s =>
                                s.LastAnalysisAt == null || s.LastAnalysisAt < observedAt ? observedAt : s.LastAnalysisAt)
                            .SetProperty(s => s.IdentityChecksCount, s => checks > s.IdentityChecksCount ? checks : s.IdentityChecksCount),
                            HttpContext.RequestAborted);
                    }
                    else
                    {
                        updated = await scoped.ExecuteUpdateAsync(set => set
                            .SetProperty(s => s.LastAnalysisAt, s =>
                                s.LastAnalysisAt == null || s.LastAnalysisAt < observedAt ? observedAt : s.LastAnalysisAt),
                            HttpContext.RequestAborted);
                    }
                }
                else if (receipt.IdentityVerified == true)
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
            }
            case "audio":
                if (receipt.ObservedAt is DateTime audioObservedAt)
                {
                    if (audioObservedAt.Kind != DateTimeKind.Utc || audioObservedAt > now)
                        return BadRequest();
                    updated = await db.Sessions
                        .Where(s => s.Id == id && s.StudentId == receipt.StudentId &&
                                    s.StartTime <= audioObservedAt &&
                                    (!s.IsFinished || (s.EndTime != null && audioObservedAt <= s.EndTime)))
                        .ExecuteUpdateAsync(set => set
                            .SetProperty(s => s.LastAudioAt, s =>
                                s.LastAudioAt == null || s.LastAudioAt < audioObservedAt ? audioObservedAt : s.LastAudioAt),
                            HttpContext.RequestAborted);
                }
                else
                {
                    updated = await active.ExecuteUpdateAsync(set => set.SetProperty(s => s.LastAudioAt, now), HttpContext.RequestAborted);
                }
                break;
            default:
                return BadRequest();
        }
        return updated == 1 ? NoContent() : NotFound();
    }
}

public record ObservationReceipt(Guid StudentId, string Channel, bool? IdentityVerified = null, int? IdentityChecks = null, string? ReferenceId = null, DateTime? ObservedAt = null);
