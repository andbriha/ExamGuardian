using System.Security.Cryptography;
using BusinessLogicLayer.Constants;
using BusinessLogicLayer.Services.Exams;
using Core.Security;
using Core.Services.Privacy;
using Core.Services.Recordings;
using DataAccessLayer.Data;
using DataAccessLayer.Entities;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace Core.Controllers.Sessions;

[ApiController, Authorize]
public sealed class AdmissionRequestsController(
    AppDbContext db,
    SessionAccess access,
    AdmissionValidator admission,
    IWebHostEnvironment env,
    IConfiguration config,
    DataAccessAuditService audit) : ControllerBase
{
    private string? RemoteIp => HttpContext.Connection.RemoteIpAddress?.ToString();

    private string StagingDirectory()
    {
        var dir = Path.Combine(SessionMediaPurge.ResolveInferenceImagesPath(env, config, createFallback: true), "manual-checkin");
        Directory.CreateDirectory(dir);
        return dir;
    }

    private string StagingPhotoPath(int requestId) => Path.Combine(StagingDirectory(), $"{requestId}.jpg");

    private string ReferencePhotoPath(string admissionId)
    {
        var dir = Path.Combine(SessionMediaPurge.ResolveInferenceImagesPath(env, config, createFallback: true), "references");
        Directory.CreateDirectory(dir);
        return Path.Combine(dir, $"{admissionId}.jpg");
    }

    private static DateTime TruncateMicros(DateTime value) => value.AddTicks(-(value.Ticks % TimeSpan.TicksPerMicrosecond));

    private static DateTime MaxUtc(DateTime a, DateTime b) => a >= b ? a : b;

    private static bool IsValidJpeg(byte[]? bytes) =>
        bytes is { Length: >= 4 and <= 2_000_000 }
        && bytes[0] == 0xFF && bytes[1] == 0xD8 && bytes[^2] == 0xFF && bytes[^1] == 0xD9;

    public sealed record SubmitManualCheckIn(byte[]? Photo, string? FailureReason, string? StudentNote);
    public sealed record ManualCheckInDecision(bool? Approve, string? Notes);

    [HttpPost("api/Exams/{examId:int}/admission-requests/prepare"), Authorize(Roles = SystemRoles.Student)]
    public async Task<IActionResult> Prepare(int examId)
    {
        var studentId = SessionAccess.UserId(User);
        var sid = User.FindFirst("sid")?.Value;
        if (studentId == Guid.Empty || string.IsNullOrWhiteSpace(sid)) return Unauthorized();

        var exam = await access.AvailableExams(studentId)
            .AsNoTracking()
            .FirstOrDefaultAsync(e => e.Id == examId, HttpContext.RequestAborted);
        if (exam is null) return NotFound(new { message = "Exam is not available for check-in." });

        var now = TruncateMicros(DateTime.UtcNow);
        var schedule = ExamSchedule.For(exam);
        if (now < schedule.Start.AddMinutes(-exam.LobbyMinutes))
            return Conflict(new { message = "The waiting room for this exam has not opened yet." });

        var prior = await db.AdmissionRequests
            .Where(r => r.StudentId == studentId && r.ExamId == examId && (r.Status == "Prepared" || r.Status == "Pending"))
            .ToListAsync(HttpContext.RequestAborted);
        foreach (var old in prior)
        {
            old.Status = "Cancelled";
            SessionMediaPurge.DeleteIfPresent(StagingPhotoPath(old.Id));
        }

        var code = RandomNumberGenerator.GetInt32(1000, 10000).ToString();
        var fingers = RandomNumberGenerator.GetInt32(2, 6);
        var promptText = $"Hold up your student ID card or show {fingers} fingers next to your face (check-in code {code}).";

        var req = new AdmissionRequest
        {
            ExamId = examId,
            StudentId = studentId,
            AuthSessionId = sid,
            VerificationCode = code,
            PromptText = promptText,
            Status = "Prepared",
            CreatedAtUtc = now,
            ExpiresAtUtc = now.AddMinutes(3),
        };
        db.AdmissionRequests.Add(req);
        await db.SaveChangesAsync(HttpContext.RequestAborted);

        Response.Headers.CacheControl = "no-store";
        return Created($"/api/Exams/{examId}/admission-requests/{req.Id}", new
        {
            id = req.Id,
            examId = req.ExamId,
            verificationCode = req.VerificationCode,
            promptText = req.PromptText,
            expiresAtUtc = req.ExpiresAtUtc,
        });
    }

    [HttpPost("api/Exams/{examId:int}/admission-requests/{id:int}/submit"), Authorize(Roles = SystemRoles.Student), RequestSizeLimit(3_000_000)]
    public async Task<IActionResult> Submit(int examId, int id, SubmitManualCheckIn body)
    {
        var studentId = SessionAccess.UserId(User);
        var sid = User.FindFirst("sid")?.Value;
        if (studentId == Guid.Empty || string.IsNullOrWhiteSpace(sid)) return Unauthorized();
        if (!IsValidJpeg(body.Photo))
            return BadRequest(new { message = "A valid live JPEG camera frame (up to 2 MB) is required." });

        var failureReason = string.IsNullOrWhiteSpace(body.FailureReason) ? null : body.FailureReason.Trim();
        var studentNote = string.IsNullOrWhiteSpace(body.StudentNote) ? null : body.StudentNote.Trim();
        if (failureReason?.Length > 500) failureReason = failureReason[..500];
        if (studentNote?.Length > 500) studentNote = studentNote[..500];

        var now = TruncateMicros(DateTime.UtcNow);
        await using var tx = await db.Database.BeginTransactionAsync(HttpContext.RequestAborted);
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(3,{id})", HttpContext.RequestAborted);

        var req = await db.AdmissionRequests.Include(r => r.Exam)
            .SingleOrDefaultAsync(r => r.Id == id && r.ExamId == examId && r.StudentId == studentId && r.AuthSessionId == sid, HttpContext.RequestAborted);
        if (req is null) return NotFound();
        if (req.Status != "Prepared" || req.ExpiresAtUtc <= now)
            return Conflict(new { message = "This check-in prompt expired. Prepare a new check-in request." });

        var schedule = ExamSchedule.For(req.Exam);
        var stagingPath = StagingPhotoPath(req.Id);
        var tmpPath = stagingPath + "." + Guid.NewGuid().ToString("N") + ".tmp";
        await System.IO.File.WriteAllBytesAsync(tmpPath, body.Photo!, HttpContext.RequestAborted);
        System.IO.File.Move(tmpPath, stagingPath, overwrite: true);

        req.Status = "Pending";
        req.FailureReason = failureReason;
        req.StudentNote = studentNote;
        req.SubmittedAtUtc = now;
        req.ExpiresAtUtc = MaxUtc(now.AddMinutes(10), schedule.Start.AddMinutes(5));

        await audit.RecordAsync(User, "ManualAdmissionRequested", subjectStudentId: studentId,
            resource: $"exam:{examId};request:{id}", ipAddress: RemoteIp, saveChanges: false, ct: HttpContext.RequestAborted);
        await db.SaveChangesAsync(HttpContext.RequestAborted);
        await tx.CommitAsync(HttpContext.RequestAborted);

        return Ok(new
        {
            id = req.Id,
            status = req.Status,
            submittedAtUtc = req.SubmittedAtUtc,
            expiresAtUtc = req.ExpiresAtUtc,
        });
    }

    [HttpGet("api/Exams/{examId:int}/admission-requests/{id:int}"), Authorize(Roles = SystemRoles.Student)]
    public async Task<IActionResult> Status(int examId, int id)
    {
        var studentId = SessionAccess.UserId(User);
        var sid = User.FindFirst("sid")?.Value;
        if (studentId == Guid.Empty || string.IsNullOrWhiteSpace(sid)) return Unauthorized();

        var req = await db.AdmissionRequests.Include(r => r.Exam)
            .SingleOrDefaultAsync(r => r.Id == id && r.ExamId == examId && r.StudentId == studentId && r.AuthSessionId == sid, HttpContext.RequestAborted);
        if (req is null) return NotFound();

        var now = TruncateMicros(DateTime.UtcNow);
        if (req.Status is "Prepared" or "Pending" or "Approved" && req.ConsumedAtUtc is null && req.ExpiresAtUtc <= now)
        {
            req.Status = "Expired";
            SessionMediaPurge.DeleteIfPresent(StagingPhotoPath(req.Id));
            await db.SaveChangesAsync(HttpContext.RequestAborted);
        }

        var schedule = ExamSchedule.For(req.Exam);
        var open = now >= schedule.Start;
        string? token = null;
        if (req.Status == "Approved" && req.ConsumedAtUtc is null && req.ExpiresAtUtc > now && open && !string.IsNullOrEmpty(req.AdmissionId))
            token = admission.IssueManualToken(req.AdmissionId, studentId, examId, sid);

        Response.Headers.CacheControl = "no-store";
        return Ok(new
        {
            id = req.Id,
            status = req.Status,
            reviewerNotes = req.ReviewerNotes,
            reviewedAtUtc = req.ReviewedAtUtc,
            expiresAtUtc = req.ExpiresAtUtc,
            examStartsAtUtc = schedule.Start,
            open,
            admissionToken = token,
        });
    }

    [HttpPost("api/Exams/{examId:int}/admission-requests/{id:int}/cancel"), Authorize(Roles = SystemRoles.Student)]
    public async Task<IActionResult> Cancel(int examId, int id)
    {
        var studentId = SessionAccess.UserId(User);
        var sid = User.FindFirst("sid")?.Value;
        if (studentId == Guid.Empty || string.IsNullOrWhiteSpace(sid)) return Unauthorized();

        var req = await db.AdmissionRequests
            .SingleOrDefaultAsync(r => r.Id == id && r.ExamId == examId && r.StudentId == studentId && r.AuthSessionId == sid, HttpContext.RequestAborted);
        if (req is null) return NotFound();
        if (req.Status is "Prepared" or "Pending")
        {
            req.Status = "Cancelled";
            SessionMediaPurge.DeleteIfPresent(StagingPhotoPath(req.Id));
            await db.SaveChangesAsync(HttpContext.RequestAborted);
        }
        return NoContent();
    }

    [HttpGet("api/Exams/{examId:int}/admission-requests/pending"), Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Pending(int examId)
    {
        if (!await access.OwnsExamAsync(User, examId)) return NotFound();
        var now = TruncateMicros(DateTime.UtcNow);
        var rows = await db.AdmissionRequests
            .Include(r => r.Student)
            .Where(r => r.ExamId == examId && r.Status == "Pending")
            .OrderBy(r => r.SubmittedAtUtc ?? r.CreatedAtUtc)
            .ToListAsync(HttpContext.RequestAborted);

        var expiredAny = false;
        var active = new List<object>();
        foreach (var req in rows)
        {
            if (req.ExpiresAtUtc <= now)
            {
                req.Status = "Expired";
                SessionMediaPurge.DeleteIfPresent(StagingPhotoPath(req.Id));
                expiredAny = true;
                continue;
            }
            active.Add(new
            {
                id = req.Id,
                examId = req.ExamId,
                studentId = req.StudentId,
                studentName = req.Student.FullName,
                studentLogin = req.Student.Login,
                studentGroup = req.Student.Group ?? "",
                hasReferencePhoto = SessionMediaPurge.HasReferencePhoto(req.StudentId, env, config),
                promptText = req.PromptText,
                verificationCode = req.VerificationCode,
                failureReason = req.FailureReason,
                studentNote = req.StudentNote,
                submittedAtUtc = req.SubmittedAtUtc ?? req.CreatedAtUtc,
                expiresAtUtc = req.ExpiresAtUtc,
            });
        }
        if (expiredAny)
            await db.SaveChangesAsync(HttpContext.RequestAborted);

        Response.Headers.CacheControl = "no-store";
        return Ok(active);
    }

    [HttpGet("api/admission-requests/{id:int}/photo"), Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Photo(int id)
    {
        var req = await db.AdmissionRequests.AsNoTracking()
            .SingleOrDefaultAsync(r => r.Id == id, HttpContext.RequestAborted);
        if (req is null || !await access.OwnsExamAsync(User, req.ExamId)) return NotFound();

        var path = StagingPhotoPath(id);
        if (!System.IO.File.Exists(path)) return NotFound();
        var bytes = await System.IO.File.ReadAllBytesAsync(path, HttpContext.RequestAborted);

        await audit.RecordAsync(User, "ManualAdmissionPhotoViewed", subjectStudentId: req.StudentId,
            resource: $"admission-request:{id}", ipAddress: RemoteIp, ct: HttpContext.RequestAborted);
        Response.Headers.CacheControl = "no-store";
        return File(bytes, "image/jpeg");
    }

    [HttpPost("api/admission-requests/{id:int}/decision"), Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Decide(int id, ManualCheckInDecision decision)
    {
        if (decision.Approve is null || string.IsNullOrWhiteSpace(decision.Notes) || decision.Notes.Trim().Length > 1000)
            return BadRequest(new { message = "Choose Approve or Deny and provide a written verification note." });

        var notes = decision.Notes.Trim();
        var examinerId = SessionAccess.UserId(User);
        var now = TruncateMicros(DateTime.UtcNow);

        await using var tx = await db.Database.BeginTransactionAsync(HttpContext.RequestAborted);
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(3,{id})", HttpContext.RequestAborted);

        var req = await db.AdmissionRequests.Include(r => r.Exam)
            .SingleOrDefaultAsync(r => r.Id == id, HttpContext.RequestAborted);
        if (req is null || req.Exam.CreatorId != examinerId) return NotFound();
        if (req.Status != "Pending" || req.ExpiresAtUtc <= now)
            return Conflict(new { message = "This check-in request is no longer pending." });

        var stagingPath = StagingPhotoPath(req.Id);
        if (decision.Approve.Value)
        {
            if (!System.IO.File.Exists(stagingPath))
                return Conflict(new { message = "The student's check-in photo is no longer available." });

            var admissionId = "manual_" + Guid.NewGuid().ToString("N");
            var refPath = ReferencePhotoPath(admissionId);
            var tmpRef = refPath + "." + Guid.NewGuid().ToString("N") + ".tmp";
            System.IO.File.Copy(stagingPath, tmpRef, overwrite: true);
            System.IO.File.Move(tmpRef, refPath, overwrite: true);
            SessionMediaPurge.DeleteIfPresent(stagingPath);

            var schedule = ExamSchedule.For(req.Exam);
            req.AdmissionId = admissionId;
            req.Status = "Approved";
            req.ReviewedAtUtc = now;
            req.ReviewedBy = examinerId;
            req.ReviewerNotes = notes;
            req.ExpiresAtUtc = MaxUtc(now.AddMinutes(10), schedule.Start.AddMinutes(5));
        }
        else
        {
            req.Status = "Denied";
            req.ReviewedAtUtc = now;
            req.ReviewedBy = examinerId;
            req.ReviewerNotes = notes;
            SessionMediaPurge.DeleteIfPresent(stagingPath);
        }

        await audit.RecordAsync(User, decision.Approve.Value ? "ManualAdmissionApproved" : "ManualAdmissionDenied",
            subjectStudentId: req.StudentId, resource: $"exam:{req.ExamId};request:{req.Id}",
            ipAddress: RemoteIp, saveChanges: false, ct: HttpContext.RequestAborted);
        await db.SaveChangesAsync(HttpContext.RequestAborted);
        await tx.CommitAsync(HttpContext.RequestAborted);

        return Ok(new
        {
            id = req.Id,
            status = req.Status,
            reviewedAtUtc = req.ReviewedAtUtc,
            reviewerNotes = req.ReviewerNotes,
        });
    }
}
