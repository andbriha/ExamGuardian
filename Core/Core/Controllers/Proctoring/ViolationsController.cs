using BusinessLogicLayer.DTOs.Violation;
using BusinessLogicLayer.Interfaces;
using BusinessLogicLayer.Constants;
using Core.Attributes;
using Core.Security;
using Core.Services.Privacy;
using Microsoft.EntityFrameworkCore;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Core.Controllers.Proctoring;

[ApiController]
[Route("api/[controller]")]
public class ViolationsController : ControllerBase
{
    private readonly IViolationAlertService _violationService;
    private readonly SessionAccess _access;
    private readonly DataAccessAuditService _audit;

    public ViolationsController(IViolationAlertService violationService, SessionAccess access, DataAccessAuditService audit)
    {
        _violationService = violationService;
        _access = access;
        _audit = audit;
    }

    // FastAPI надсилає алерт — захищено API-ключем (не JWT)
    [HttpPost, RequestSizeLimit(131072)]
    [ApiKey]
    public async Task<IActionResult> Create([FromBody] CreateViolationDto dto)
    {
        try
        {
            var violation = await _violationService.CreateAsync(dto);
            return CreatedAtAction(nameof(GetBySession),
                new { sessionId = violation.ExamSessionId }, violation);
        }
        catch (ArgumentException ex) { return BadRequest(new { message = ex.Message }); }
        catch (KeyNotFoundException ex)
        {
            return NotFound(new { message = ex.Message });
        }
        catch (InvalidOperationException ex)
        {
            return Conflict(new { message = ex.Message });
        }
    }

    [HttpPost("report"), RequestSizeLimit(8192)]
    [Authorize(Roles = SystemRoles.Student), DeviceReport]
    public async Task<IActionResult> ReportClientViolation([FromBody] CreateViolationDto dto)
    {
        if (dto.ExamSessionId <= 0 || string.IsNullOrWhiteSpace(dto.ViolationType))
        {
            return BadRequest(new { message = "ExamSessionId and ViolationType are required." });
        }

        if (!await _access.CanCommandAsync(User, dto.ExamSessionId, Request.Headers["X-Session-Token"]) &&
            !await _access.CanCommandAsync(User, dto.ExamSessionId, Request.Headers["X-Evidence-Token"], true))
            return Forbid();
        try
        {
            var violation = await _violationService.CreateAsync(dto, fromClient: true);
            // Qt retires a queued report only when its own event id is acknowledged.
            if (violation.EventId != dto.EventId)
                return Ok(new { eventId = dto.EventId, violation.Id, grouped = true });
            return Ok(violation);
        }
        catch (ArgumentException ex) { return BadRequest(new { message = ex.Message }); }
        catch (KeyNotFoundException ex)
        {
            return NotFound(new { message = ex.Message });
        }

    }

    [HttpGet("by-session/{sessionId:int}")]
    [Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> GetBySession(int sessionId)
    {
        if (!await _access.CanReadAsync(User, sessionId)) return NotFound();
        var violations = await _violationService.GetBySessionAsync(sessionId);
        return Ok(violations);
    }

    [HttpGet("{id:int}")]
    [Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> GetById(int id)
    {
        var violation = await _violationService.GetByIdAsync(id);
        return violation is null || !await _access.CanReadAsync(User, violation.ExamSessionId) ? NotFound() : Ok(violation);
    }

    [HttpGet("unreviewed")]
    [Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> GetUnreviewed([FromQuery] int? examId = null)
    {
        var visible = _access.VisibleSessions(User);
        if (examId is int id && id > 0)
            visible = visible.Where(s => s.ExamId == id);
        var allowed = await visible.Select(s => s.Id).ToListAsync();
        return Ok(await _violationService.GetUnreviewedForSessionsAsync(allowed));
    }

    [HttpGet("evidence/{eventId:guid}"), Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Evidence(Guid eventId, [FromServices] DataAccessLayer.Data.AppDbContext db)
    {
        var v = await db.Violations.AsNoTracking()
            .Where(x => x.EventId == eventId)
            .Select(x => new { x.ExamSessionId, x.Session.StudentId })
            .FirstOrDefaultAsync();
        if (v is null || !await _access.CanReadAsync(User, v.ExamSessionId)) return NotFound();
        var root = Environment.GetEnvironmentVariable("INFERENCE_IMAGES_PATH");
        if (string.IsNullOrWhiteSpace(root)) return NotFound();
        var path = Path.Combine(root, "evidence", eventId + ".jpg");
        if (!System.IO.File.Exists(path)) return NotFound();
        await _audit.RecordAsync(User, "EvidenceFrameViewed", subjectStudentId: v.StudentId, sessionId: v.ExamSessionId,
            resource: $"eventId={eventId}", ipAddress: HttpContext.Connection.RemoteIpAddress?.ToString());
        return PhysicalFile(path, "image/jpeg");
    }

    [HttpPatch("{id:int}/review")]
    [Authorize]
    public async Task<IActionResult> MarkAsReviewed(int id, ReviewRequest request)
    {
        var violation = await _violationService.GetByIdAsync(id);
        if (!User.IsInRole(SystemRoles.Examiner)) return Forbid();
        if (violation is null || !await _access.CanReadAsync(User, violation.ExamSessionId)) return NotFound();
        if (string.IsNullOrEmpty(request.ExpectedVersion)) return StatusCode(428, new {message="Refresh the observation before making a decision."});
        try { await _violationService.ReviewAsync(id, SessionAccess.UserId(User), request.Decision, request.Notes, request.ExpectedVersion); }
        catch (InvalidOperationException ex) { return Conflict(new {message=ex.Message}); }
        catch (ArgumentException ex) { return BadRequest(new { message = ex.Message }); }
        return NoContent();
    }
}
public record ReviewRequest(string Decision, string? Notes, string? ExpectedVersion);
