#if EXAMGUARDIAN_DEVELOPMENT
using BusinessLogicLayer.Constants;
using Core.Development;
using Core.Security;
using Microsoft.EntityFrameworkCore;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
namespace Core.Controllers.Platform;

[ApiController, Route("api/development/admissions"), Authorize(Roles = SystemRoles.Student)]
public class DevelopmentAdmissionsController(DevelopmentAdmission policy, SessionAccess access) : ControllerBase
{
    public record RequestAdmission(int ExamId, string[] Overrides);
    [HttpPost]
    public async Task<IActionResult> Issue(RequestAdmission request)
    {
        if (!policy.Enabled) return NotFound();
        if (request.Overrides is not [DevelopmentAdmission.Control])
            return BadRequest(new { message = "Only the biometricAdmission override is supported." });
        Response.Headers.CacheControl = "no-store";
        var exam = await access.AvailableExams(SessionAccess.UserId(User)).Where(e => e.Id == request.ExamId)
            .Select(e => new { Start = e.ScheduledStartTime ?? e.CreatedAt, e.LobbyMinutes }).SingleOrDefaultAsync();
        if (exam is null || exam.Start.AddMinutes(-exam.LobbyMinutes) > DateTime.UtcNow) return NotFound();
        if (exam.Start > DateTime.UtcNow) return Ok(new { waiting = true });
        return Ok(new { admissionToken = policy.Issue(SessionAccess.UserId(User), request.ExamId), identityVerificationSkipped = true });
    }
}
#endif
