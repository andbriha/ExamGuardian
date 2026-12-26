using BusinessLogicLayer.Constants;
using Core.Security;
using Core.Services.Privacy;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.RateLimiting;

namespace Core.Controllers.Privacy;

[ApiController]
[Route("api/privacy")]
[Authorize]
public sealed class PrivacyController(
    StudentPrivacyService privacy,
    DataAccessAuditService audit,
    RosterAccess roster) : ControllerBase
{
    [HttpGet("my-data")]
    [Authorize(Roles = SystemRoles.Student)]
    [EnableRateLimiting("privacy-export")]
    public async Task<IActionResult> MyData(CancellationToken ct)
    {
        var studentId = SessionAccess.UserId(User);
        if (studentId == Guid.Empty) return Unauthorized();
        var export = await privacy.BuildPersonalDataExportAsync(
            studentId,
            User,
            HttpContext.Connection.RemoteIpAddress?.ToString(),
            ct);
        if (export is null) return NotFound();
        Response.Headers.CacheControl = "no-store";
        Response.Headers.ContentDisposition = $"attachment; filename=\"personal-data-{studentId}.json\"";
        return Ok(export);
    }

    [HttpGet("audit")]
    [Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Audit(
        [FromQuery] Guid? studentId = null,
        [FromQuery] int? sessionId = null,
        [FromQuery] int limit = 100,
        CancellationToken ct = default)
    {
        if (!await roster.IsAdmin(SessionAccess.UserId(User))) return Forbid();
        Response.Headers.CacheControl = "no-store";
        var entries = await audit.QueryAsync(studentId, sessionId, limit, ct);
        return Ok(entries.Select(e => new
        {
            e.Id,
            e.OccurredAtUtc,
            e.ActorUserId,
            e.ActorRole,
            e.SubjectStudentId,
            e.SessionId,
            e.Action,
            e.Resource,
            e.IpAddress
        }));
    }
}
