using System.Text.Json;
using Core.Services.Privacy;
using Core.Services.Recordings;
using Core.Services.Sessions;
using BusinessLogicLayer.Interfaces;
using BusinessLogicLayer.DTOs.ExamSession;
using BusinessLogicLayer.Constants;
using Core.Security;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace Core.Controllers.Sessions;

[ApiController, Route("api/[controller]"), Authorize]
public class ExamSessionsController(
    IExamSessionService sessions,
    IExamSessionQueries queries,
    ISessionReviewService reviews,
    RecordingChecklistService checklist,
    SessionAccess access,
    AdmissionValidator admission,
    AttemptTokens tokens,
    IConfiguration config,
    DataAccessAuditService audit) : ControllerBase
{
    [HttpGet]
    public async Task<IActionResult> GetAll()
    {
        var ids = await access.VisibleSessions(User).Select(s => s.Id).ToListAsync();
        return Ok(await queries.GetByIdsAsync(ids, forExaminer: User.IsInRole(SystemRoles.Examiner)));
    }

    [HttpGet("{id:int}")]
    public async Task<IActionResult> GetById(int id)
    {
        if (!await access.CanReadAsync(User, id)) return NotFound();
        var examiner = User.IsInRole(SystemRoles.Examiner);
        var session = await queries.GetByIdAsync(id, forExaminer: examiner);
        if (examiner && session is { IsFinished: true, Proctoring: { } plan } && session.EvidenceStatus is not ("Expired" or "NotRequired"))
            session.RecordingReview = checklist.Inspect(id, session.StartTime, session.IntegrityHistoryJson, session.EvidenceManifestJson, plan);
        return Ok(session);
    }

    [HttpGet("by-student/{studentId:guid}")]
    public async Task<IActionResult> GetByStudent(Guid studentId)
    {
        var ids = await access.VisibleSessions(User).Where(s => s.StudentId == studentId).Select(s => s.Id).ToListAsync();
        return Ok(await queries.GetByIdsAsync(ids, forExaminer: User.IsInRole(SystemRoles.Examiner)));
    }

    [HttpGet("by-exam/{examId:int}")]
    public async Task<IActionResult> GetByExam(int examId)
    {
        var ids = await access.VisibleSessions(User).Where(s => s.ExamId == examId).Select(s => s.Id).ToListAsync();
        return Ok(await queries.GetByIdsAsync(ids, forExaminer: User.IsInRole(SystemRoles.Examiner)));
    }

    [HttpPost("start"), Authorize(Roles = SystemRoles.Student)]
    public async Task<IActionResult> Start(StartSessionDto dto)
    {
        dto.StudentId = SessionAccess.UserId(User);
        if (dto.StudentId == Guid.Empty) return Unauthorized();
        if (dto.ConsentAccepted == false || (config.GetValue<bool>("Privacy:RequireExplicitConsent") && dto.ConsentAccepted != true))
            return BadRequest(new { message = "Explicit privacy and recording consent is required before starting the exam." });
        dto.LoginSession = User.FindFirst("sid")?.Value ?? "";
        // Only the locked exam policy in StartSessionAsync can permit an empty proof.
        if (!string.IsNullOrEmpty(dto.AdmissionToken))
        {
            var proof = admission.ValidateProof(dto.AdmissionToken, dto.StudentId, dto.ExamId, dto.LoginSession);
            if (proof is null) return BadRequest(new { message = "A fresh identity verification is required for this exam." });
            dto.AdmissionId = proof.Id;
            dto.AdmissionPolicyVersion = proof.PolicyVersion;
        }
        var active = await access.LatestAttemptAsync(User, dto.ExamId, Request.Headers["X-Session-Token"], activeOnly: true);
        dto.CurrentClientId = active?.ClientId;
        try
        {
            var session = await sessions.StartSessionAsync(dto);
            // Alternate the first live sample across two ticks on busy CPU hosts.
            // This does not delay recording, identity verification or the exam clock.
            if (config.GetValue<bool>("AiService:StaggerCameraStart"))
                session.InitialCameraDelaySeconds = session.Id % 2;
            session.AttemptToken = tokens.Issue(session.StudentId, session.Id, session.ActiveClientId, false, dto.LoginSession);
            session.EvidenceToken = tokens.Issue(session.StudentId, session.Id, session.EvidenceClientId!, true);
            return Ok(session);
        }
        catch (KeyNotFoundException) { return NotFound(); }
        catch (ArgumentException ex) { return BadRequest(new { message = ex.Message }); }
        catch (BusinessLogicLayer.Services.Sessions.ResumeRequiredException ex) {
            return Conflict(new { code = "resume_required", sessionId = ex.SessionId, message = ex.Message });
        }
        catch (BusinessLogicLayer.Services.Sessions.ExamUpdatedException ex)
        { return Conflict(new { code = "exam_updated", policyVersion = ex.Version, message = ex.Message }); }
        catch (InvalidOperationException ex) { return Conflict(new { message = ex.Message }); }
    }

    [HttpPut("{id:int}/answers"), Authorize(Roles = SystemRoles.Student), RequestSizeLimit(4 * 1024 * 1024)]
    public async Task<IActionResult> SaveAnswers(int id, Dictionary<int, JsonElement> answers,
        [FromHeader(Name = "X-Answer-Revision")] long? revision)
    {
        if (!await access.OwnsSessionAsync(User,id)) return NotFound();
        var clientId=await access.CommandClientIdAsync(User,id,Request.Headers["X-Session-Token"]);
        if (clientId is null) return Forbid();
        try { return Ok(await sessions.SaveAnswersAsync(SessionAccess.UserId(User), id, answers, clientId, revision)); }
        catch (BusinessLogicLayer.Services.Sessions.AnswerRevisionConflict ex)
        { return Conflict(new { code = "answer_revision_conflict", currentRevision = ex.Current }); }
        catch (KeyNotFoundException) { return NotFound(); }
        catch (ArgumentException ex) { return BadRequest(new { message = ex.Message }); }
        catch (InvalidOperationException ex) { return Conflict(new { message = ex.Message }); }
    }
    [HttpPost("{id:int}/heartbeat"), Authorize(Roles = SystemRoles.Student)]
    public async Task<IActionResult> Heartbeat(int id)
    {
        if (!await access.OwnsSessionAsync(User,id)) return NotFound();
        var clientId=await access.CommandClientIdAsync(User,id,Request.Headers["X-Session-Token"]);
        if (clientId is null) return Forbid();
        try { return Ok(await sessions.HeartbeatAsync(SessionAccess.UserId(User), id, clientId)); }
        catch (KeyNotFoundException) { return NotFound(); }
        catch (InvalidOperationException ex) { return Conflict(new {message=ex.Message}); }
    }
    [HttpPost("{id:int}/terminate"), Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Terminate(int id)
    {
        if (!await access.CanReadAsync(User, id)) return NotFound();
        try { return Ok(await sessions.TerminateAsync(id)); }
        catch (InvalidOperationException ex) { return Conflict(new { message = ex.Message }); }
    }

    [HttpGet("{id:int}/preview")]
    public async Task<IActionResult> Preview(int id) {
        if (!await access.CanReadEvidenceAsync(User,id,Request.Headers["X-Evidence-Token"])) return NotFound();
        var root=Environment.GetEnvironmentVariable("INFERENCE_IMAGES_PATH");
        if (string.IsNullOrWhiteSpace(root)) return NotFound();
        var path=Path.Combine(root,"previews",id+".jpg");
        if (!System.IO.File.Exists(path)) return NotFound();
        Response.Headers.CacheControl="no-store";
        Response.Headers["X-Captured-At"]=System.IO.File.GetLastWriteTimeUtc(path).ToString("O");
        if (User.IsInRole(SystemRoles.Examiner))
        {
            var studentId = await access.VisibleSessions(User).Where(s => s.Id == id).Select(s => (Guid?)s.StudentId).SingleOrDefaultAsync();
            await audit.RecordAsync(User, "PreviewViewed", subjectStudentId: studentId, sessionId: id, ipAddress: HttpContext.Connection.RemoteIpAddress?.ToString());
        }
        return File(await System.IO.File.ReadAllBytesAsync(path),"image/jpeg");
    }

    [HttpGet("{id:int}/written"), Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Written(int id)
    {
        if (!await access.CanReadAsync(User, id)) return NotFound();
        var studentId = await access.VisibleSessions(User).Where(s => s.Id == id).Select(s => (Guid?)s.StudentId).SingleOrDefaultAsync();
        await audit.RecordAsync(User, "WrittenAnswersViewed", subjectStudentId: studentId, sessionId: id, ipAddress: HttpContext.Connection.RemoteIpAddress?.ToString());
        return Ok(await reviews.WrittenResponsesAsync(id));
    }

    public record WrittenMarks(Dictionary<int, int> Awards, string ExpectedVersion);

    [HttpPost("{id:int}/written"), Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Grade(int id, WrittenMarks request)
    {
        if (!await access.CanReadAsync(User, id)) return NotFound();
        try { return Ok(await reviews.GradeAsync(id, SessionAccess.UserId(User), request.Awards, request.ExpectedVersion)); }
        catch (ArgumentException ex) { return BadRequest(new { message = ex.Message }); }
        catch (InvalidOperationException ex) { return Conflict(new { message = ex.Message }); }
    }

    [HttpPost("{id:int}/review"), Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Review(int id, SessionReview request) {
        if (!await access.CanReadAsync(User,id)) return NotFound();
        if (request.Verdict == "Accepted")
        {
            var attempt = await access.VisibleSessions(User).AsNoTracking().SingleAsync(s => s.Id == id);
            if (attempt.AdmissionId?.StartsWith("dev_") == true)
                return Conflict(new { message = "DEV attempt: identity verification was skipped. This result cannot be accepted." });
            var review = checklist.Inspect(id, attempt.StartTime, attempt.IntegrityHistoryJson, attempt.EvidenceManifestJson, attempt.Proctoring());
            if (!request.RecordingChecked && review.Interruption)
                return Conflict(new { code = "check_recording", message =
                    "Review the available recordings around each interruption." });
            if (!attempt.HasCompleteEvidence())
            {
                if (attempt.EvidenceStatus == "Expired")
                    return Conflict(new { message = "Evidence expired before review and cannot be accepted." });
                if (!request.AcceptIncompleteEvidence)
                    return Conflict(new { code = "incomplete_evidence", message =
                        "Complete evidence is required for acceptance. Confirm accepting a documented recording gap or use Inconclusive." });
            }
            if (review.Pending > 0)
                return Conflict(new { message = "Wait for the recorded camera review to finish." });
            if (!request.RecordingChecked && review.Clips.Count > 0)
                return Conflict(new { code = "check_recording", message =
                    "Review the marked clips before accepting this attempt. Refresh the attempt to see the checklist." });
            if ((review.Clips.Count > 0 || request.RecordingVersion != null) && request.RecordingVersion != review.Version)
                return Conflict(new { code = "recording_changed", message =
                    "The recording checklist changed. Refresh the attempt and check the updated clips." });
        }
        if (string.IsNullOrEmpty(request.ExpectedVersion)) return StatusCode(428, new {message="Refresh the attempt before making a decision."});
        try { return Ok(await reviews.ReviewSessionAsync(id,SessionAccess.UserId(User),request.Verdict,request.Notes,request.ExpectedVersion,request.AcceptIncompleteEvidence)); }
        catch (ArgumentException ex) { return BadRequest(new { message = ex.Message }); }
        catch (InvalidOperationException ex) { return Conflict(new { message = ex.Message }); }
    }
}

public record SessionReview(string Verdict, string Notes, string? ExpectedVersion, bool RecordingChecked = false,
    bool AcceptIncompleteEvidence = false, string? RecordingVersion = null);
