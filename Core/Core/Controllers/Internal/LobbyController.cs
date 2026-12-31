using Core.Attributes;
using Core.Security;
using Core.Services.Sessions;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace Core.Controllers.Internal;

[ApiController, ApiKey, Route("api/internal/lobby")]
public sealed class LobbyController(SessionAccess access, LobbyPresence presence) : ControllerBase
{
    [HttpPost("{examId:int}")]
    public async Task<IActionResult> Check(int examId, Guid studentId, bool present = false)
    {
        var exam = await access.AvailableExams(studentId).Where(e => e.Id == examId)
            .Select(e => new { Start = e.ScheduledStartTime ?? e.CreatedAt, e.LobbyMinutes, e.EstimateGaze, e.ProctoringJson, e.PolicyVersion })
            .SingleOrDefaultAsync(HttpContext.RequestAborted);
        if (exam is null) return NotFound();
        var now = DateTime.UtcNow;
        if (now < exam.Start.AddMinutes(-exam.LobbyMinutes)) return Conflict();
        if (present && now < exam.Start) presence.Observe(examId, studentId, exam.Start);
        var plan = DataAccessLayer.Entities.ProctoringPolicy.Read(exam.ProctoringJson);
        return Ok(new { proctoringVersion = plan?.Version,
            checkIn = plan?.CheckIn ?? "VerifiedProfile", verifySpeech = plan?.VerifySpeech ?? true,
            policyVersion = exam.PolicyVersion, start = new DateTimeOffset(exam.Start).ToUnixTimeMilliseconds(), open = now >= exam.Start, exam.EstimateGaze });
    }
}
