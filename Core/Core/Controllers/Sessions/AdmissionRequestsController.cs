using BusinessLogicLayer.Services.Sessions;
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
    RosterAccess roster,
    CheckInPhotos photos,
    OpeningIdentityCheck openingCheck,
    DataAccessAuditService audit) : ControllerBase
{
    private Guid Actor => SessionAccess.UserId(User);
    private string Login => User.FindFirst("sid")?.Value ?? "";
    private CancellationToken Ct => HttpContext.RequestAborted;
    private const string Root = "api/Exams/{examId:int}/admission-requests";
    private const string Review = "api/admission-requests/{id:int}";
    private static readonly string[] Active = ["Prepared", "Pending", "ApprovedWaitingOpen", "ApprovedReady", "Approved"];

    public sealed record PrepareRequest(int? ExpectedPolicyVersion);
    public sealed record Submission(byte[]? VerificationPhoto, byte[]? CleanFacePhoto, string? FailureReason, string? StudentNote);
    public sealed record Confirmation(string? Challenge, byte[]? Photo);
    public sealed record Decision(bool? Approve, string? Notes, string? VerificationBasis);

    private async Task SaveAsync(AdmissionRequest r, string action)
    {
        await audit.RecordAsync(User, action, subjectStudentId: r.StudentId,
            resource: $"exam:{r.ExamId};request:{r.Id}", ipAddress: HttpContext.Connection.RemoteIpAddress?.ToString(),
            saveChanges: false, ct: Ct);
        await db.SaveChangesAsync(Ct);
        await db.Database.CommitTransactionAsync(Ct);
    }

    private async Task<AdmissionRequest?> Locked(int id, int? examId = null)
    {
        Response.Headers.CacheControl = "no-store";
        var pair = await db.AdmissionRequests.AsNoTracking().Where(r => r.Id == id &&
            (examId == null ? r.Exam.CreatorId == Actor :
                r.ExamId == examId && r.StudentId == Actor && r.AuthSessionId == Login))
            .Select(r => new { r.StudentId, r.ExamId }).SingleOrDefaultAsync(Ct);
        if (pair == null) return null;
        await CheckInAccess.LockAsync(db, pair.ExamId, pair.StudentId);
        return await db.AdmissionRequests.Include(r => r.Exam).SingleOrDefaultAsync(r => r.Id == id, Ct);
    }

    private IActionResult Updated(Exam exam) => Conflict(new { code = "exam_updated", exam.PolicyVersion,
        message = "Exam updated. Review the current rules and consent again." });

    private async Task<IActionResult?> Validate(AdmissionRequest r)
    {
        var now = DateTime.UtcNow;
        if (r.ExamPolicyVersion != r.Exam.PolicyVersion) return Updated(r.Exam);
        if (r.ExpiresAtUtc <= now) return Conflict(new { code = "expired", message = "Check-in expired. Start again." });
        if (r.Exam.IsDraft || r.ReviewedBy != null && r.ReviewedBy != r.Exam.CreatorId ||
            now < ExamSchedule.For(r.Exam).Start.AddMinutes(-r.Exam.LobbyMinutes) ||
            !await access.AvailableExams(r.StudentId).AnyAsync(e => e.Id == r.ExamId, Ct) ||
            !await CheckInAccess.IsCurrentAsync(db, r, r.Exam.CreatorId, now))
            return NotFound();
        return null;
    }

    private void Revoke(AdmissionRequest r)
    {
        if (!Active.Contains(r.Status) || r.ConsumedAtUtc != null) return;
        r.Status = "Cancelled";
        if (r.AdmissionId != null)
            db.ConsumedAdmissions.Add(new ConsumedAdmission { AdmissionId = r.AdmissionId, ExamId = r.ExamId,
                StudentId = r.StudentId, ConsumedAtUtc = DateTime.UtcNow });
    }

    [HttpPost(Root + "/prepare"), Authorize(Roles = SystemRoles.Student)]
    public async Task<IActionResult> Prepare(int examId, PrepareRequest body)
    {
        await using var tx = await db.Database.BeginTransactionAsync(Ct);
        await CheckInAccess.LockAsync(db, examId, Actor);
        var exam = await access.AvailableExams(Actor).AsNoTracking().SingleOrDefaultAsync(e => e.Id == examId, Ct);
        if (exam == null) return NotFound();
        if ((body.ExpectedPolicyVersion ?? 1) != exam.PolicyVersion) return Updated(exam);
        var plan = DataAccessLayer.Entities.ProctoringPolicy.For(exam);
        if (plan.CheckIn != "ManualOnly" && !plan.ManualFallback) return Forbid();
        var now = DateTime.UtcNow;
        if (now < ExamSchedule.For(exam).Start.AddMinutes(-exam.LobbyMinutes))
            return Conflict(new { message = "The waiting room has not opened yet." });
        var prior = await db.AdmissionRequests.Where(r => r.StudentId == Actor && r.ExamId == examId &&
            Active.Contains(r.Status) && r.ConsumedAtUtc == null).ToListAsync(Ct);
        foreach (var old in prior) Revoke(old);
        var code = RandomNumberGenerator.GetInt32(1000, 10000).ToString();
        var fingers = RandomNumberGenerator.GetInt32(2, 6);
        var r = new AdmissionRequest
        {
            ExamId = examId, StudentId = Actor, AuthSessionId = Login, ExamPolicyVersion = exam.PolicyVersion,
            VerificationCode = code, CreatedAtUtc = now, ExpiresAtUtc = now.AddMinutes(3),
            PromptText = $"Show {fingers} fingers beside your face or hold up a note with {code}. Keep your face visible."
        };
        if (!await CheckInAccess.IsCurrentAsync(db, r, exam.CreatorId, now)) return NotFound();
        db.AdmissionRequests.Add(r);
        await db.SaveChangesAsync(Ct);
        await tx.CommitAsync(Ct);
        foreach (var old in prior) photos.Remove(old);
        Response.Headers.CacheControl = "no-store";
        return Created($"/api/Exams/{examId}/admission-requests/{r.Id}",
            new { r.Id, r.ExamId, r.VerificationCode, r.PromptText, r.ExpiresAtUtc });
    }

    [HttpPost(Root + "/{id:int}/submit"), Authorize(Roles = SystemRoles.Student), RequestSizeLimit(5_500_000)]
    public async Task<IActionResult> Submit(int examId, int id, Submission body)
    {
        await using var tx = await db.Database.BeginTransactionAsync(Ct);
        var r = await Locked(id, examId);
        if (r == null) return NotFound();
        if (await Validate(r) is { } error) return error;
        if (r.Status != "Prepared") return Conflict();
        var prompt = await ImageSanitizer.JpegAsync(body.VerificationPhoto, Ct);
        var face = await ImageSanitizer.JpegAsync(body.CleanFacePhoto, Ct);
        if (prompt == null || face == null || body.FailureReason?.Length > 500 || body.StudentNote?.Length > 500)
            return BadRequest(new { message = "Send two valid JPEG frames (up to 2 MB each) and notes up to 500 characters." });
        await CheckInPhotos.WriteAsync(photos.Prompt(id), prompt, Ct);
        await CheckInPhotos.WriteAsync(photos.Face(id), face, Ct);
        r.Status = "Pending";
        r.FailureReason = body.FailureReason?.Trim();
        r.StudentNote = body.StudentNote?.Trim();
        r.SubmittedAtUtc = DateTime.UtcNow;
        r.ExpiresAtUtc = r.SubmittedAtUtc.Value.AddMinutes(10);
        await SaveAsync(r, "ManualAdmissionRequested");
        return Ok(new { r.Id, r.Status, r.SubmittedAtUtc, r.ExpiresAtUtc });
    }

    private IActionResult Result(AdmissionRequest r)
    {
        var start = ExamSchedule.For(r.Exam).Start;
        var open = DateTime.UtcNow >= start;
        var ready = open && r.Status == "ApprovedReady" && r.ConsumedAtUtc == null && r.ExpiresAtUtc > DateTime.UtcNow;
        return Ok(new { r.Id, r.Status, r.ReviewerNotes, r.ReviewedAtUtc, r.ExpiresAtUtc, examStartsAtUtc = start, open,
            openingReview = IsOpeningReview(r),
            confirmOpenRequired = open && r.Status == "ApprovedWaitingOpen" && r.OpenChallenge != null,
            challenge = r.OpenChallenge,
            admissionToken = ready ? admission.IssueManualToken(r.AdmissionId!, Actor, r.ExamId, Login) : null });
    }

    [HttpGet(Root + "/{id:int}"), Authorize(Roles = SystemRoles.Student)]
    public async Task<IActionResult> Status(int examId, int id)
    {
        await using var tx = await db.Database.BeginTransactionAsync(Ct);
        var r = await Locked(id, examId);
        if (r == null) return NotFound();
        if (!Active.Contains(r.Status)) return Result(r);
        var now = DateTime.UtcNow;
        if (r.ExpiresAtUtc <= now)
        {
            r.Status = "Expired";
            await SaveAsync(r, "ManualAdmissionExpired");
            photos.Remove(r);
            return Result(r);
        }
        if (await Validate(r) is { } error) return error;
        if (r.Status == "ApprovedWaitingOpen" && now >= ExamSchedule.For(r.Exam).Start &&
            (r.ChallengeAtUtc == null || r.ChallengeAtUtc <= now.AddMinutes(-2)))
        {
            r.OpenChallenge = Guid.NewGuid().ToString("N");
            r.ChallengeAtUtc = now;
            await db.SaveChangesAsync(Ct);
            await tx.CommitAsync(Ct);
        }
        return Result(r);
    }

    private static bool IsOpeningReview(AdmissionRequest r) => r.Status == "Pending" && r.AdmissionId != null;

    private static bool ValidChallenge(AdmissionRequest r, string? challenge)
    {
        var now = DateTime.UtcNow;
        return r.Status == "ApprovedWaitingOpen" && now >= ExamSchedule.For(r.Exam).Start &&
            r.ChallengeAtUtc > now.AddMinutes(-2) && r.OpenChallenge != null && r.OpenChallenge == challenge;
    }

    [HttpPost(Root + "/{id:int}/confirm-open"), Authorize(Roles = SystemRoles.Student), RequestSizeLimit(3_000_000)]
    public async Task<IActionResult> ConfirmOpen(int examId, int id, Confirmation body)
    {
        // Do not hold PostgreSQL locks while waiting for the identity queue.
        var snapshot = await db.AdmissionRequests.AsNoTracking().Include(r => r.Exam)
            .SingleOrDefaultAsync(r => r.Id == id && r.StudentId == Actor && r.AuthSessionId == Login &&
                r.ExamId == examId, Ct);
        if (snapshot == null) return NotFound();
        if (await Validate(snapshot) is { } invalid) return invalid;
        if (!ValidChallenge(snapshot, body.Challenge) || snapshot.AdmissionId == null) return Conflict();
        var frame = await ImageSanitizer.JpegAsync(body.Photo, Ct);
        if (frame == null) return BadRequest();
        // A manual-only policy keeps both decisions with the examiner.
        var matched = ProctoringPolicy.For(snapshot.Exam).CheckIn == "VerifiedProfile"
            && await openingCheck.MatchesAsync(snapshot.AdmissionId, Actor, frame, Ct);

        await using var tx = await db.Database.BeginTransactionAsync(Ct);
        var r = await Locked(id, examId);
        if (r == null) return NotFound();
        if (await Validate(r) is { } error) return error;
        if (!ValidChallenge(r, body.Challenge) || r.AdmissionId != snapshot.AdmissionId) return Conflict();
        r.OpenChallenge = null;
        if (matched)
        {
            r.Status = "ApprovedReady";
            r.ExpiresAtUtc = DateTime.UtcNow.AddMinutes(2);
            await SaveAsync(r, "ManualAdmissionPresenceMatched");
        }
        else
        {
            // The original reference stays immutable. Both images must be reviewed again.
            await CheckInPhotos.WriteAsync(photos.Prompt(id), frame, Ct);
            r.Status = "Pending";
            r.LivePhotoViewedAtUtc = r.ReferencePhotoViewedAtUtc = null;
            r.PromptText = "Compare the new opening photo with the previously reviewed reference. No gesture is required.";
            r.SubmittedAtUtc = DateTime.UtcNow;
            r.ExpiresAtUtc = DateTime.UtcNow.AddMinutes(10);
            await SaveAsync(r, "ManualAdmissionOpeningReviewRequested");
        }
        return Result(r);
    }

    [HttpPost(Root + "/{id:int}/cancel"), Authorize(Roles = SystemRoles.Student)]
    public async Task<IActionResult> Cancel(int examId, int id)
    {
        await using var tx = await db.Database.BeginTransactionAsync(Ct);
        var r = await Locked(id, examId);
        if (r == null) return NotFound();
        if (r.ConsumedAtUtc != null) return Conflict(new { code = "already_started", status = "Consumed" });
        if (Active.Contains(r.Status))
        {
            Revoke(r);
            await SaveAsync(r, "ManualAdmissionCancelled");
        }
        photos.Remove(r);
        return Ok(new { r.Id, r.Status });
    }

    [HttpGet(Root + "/pending"), Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Pending(int examId)
    {
        if (!await access.OwnsExamAsync(User, examId)) return NotFound();
        var groups = await roster.Groups(Actor);
        var rows = await db.AdmissionRequests.AsNoTracking().Include(r => r.Student)
            .Where(r => r.ExamId == examId && r.Status == "Pending" && !r.Exam.IsDraft &&
                r.ExamPolicyVersion == r.Exam.PolicyVersion && r.ExpiresAtUtc > DateTime.UtcNow &&
                r.Student.AnonymizedAt == null && (groups == null || groups.Contains(r.Student.Group ?? "")))
            .OrderBy(r => r.SubmittedAtUtc).ToListAsync(Ct);
        Response.Headers.CacheControl = "no-store";
        return Ok(rows.Select(r => new { r.Id, r.ExamId, r.StudentId, studentName = r.Student.FullName,
            studentLogin = r.Student.Login, studentGroup = r.Student.Group ?? "",
            openingReview = IsOpeningReview(r),
            hasReferencePhoto = !IsOpeningReview(r) && System.IO.File.Exists(photos.Profile(r.StudentId)),
            r.PromptText, r.VerificationCode, r.FailureReason, r.StudentNote, r.SubmittedAtUtc, r.ExpiresAtUtc }));
    }

    private string IdentityPath(AdmissionRequest r) => IsOpeningReview(r)
        ? photos.Reference(r.AdmissionId!) : System.IO.File.Exists(photos.Profile(r.StudentId))
        ? photos.Profile(r.StudentId) : photos.Face(r.Id);

    [HttpGet(Review + "/{kind:regex(^(photo|face)$)}"), Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Photo(int id, string kind)
    {
        await using var tx = await db.Database.BeginTransactionAsync(Ct);
        var r = await Locked(id);
        if (r == null || r.Status != "Pending") return NotFound();
        if (await Validate(r) is { } error) return error;
        var path = kind == "photo" ? photos.Prompt(id) : IdentityPath(r);
        if (!System.IO.File.Exists(path)) return NotFound();
        var bytes = await System.IO.File.ReadAllBytesAsync(path, Ct);
        if (kind == "photo") r.LivePhotoViewedAtUtc = DateTime.UtcNow;
        else
        {
            r.ReferencePhotoViewedAtUtc = DateTime.UtcNow;
            if (!IsOpeningReview(r)) r.ReferenceDigest = Convert.ToHexString(SHA256.HashData(bytes));
            Response.Headers["X-Reference-Source"] = IsOpeningReview(r) ? "reviewed" :
                path == photos.Face(id) ? "camera" : "profile";
        }
        await SaveAsync(r, "ManualAdmissionPhotoViewed");
        return File(bytes, "image/jpeg");
    }

    [HttpPost(Review + "/decision"), Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Decide(int id, Decision body)
    {
        await using var tx = await db.Database.BeginTransactionAsync(Ct);
        var r = await Locked(id);
        if (r == null) return NotFound();
        if (await Validate(r) is { } error) return error;
        if (r.Status != "Pending") return Conflict();
        if (body.Approve == null || string.IsNullOrWhiteSpace(body.Notes) || body.Notes.Length > 1000)
            return BadRequest(new { message = "Choose a decision and provide a written note." });
        var now = DateTime.UtcNow;
        if (body.Approve.Value)
        {
            var path = IdentityPath(r);
            if (r.LivePhotoViewedAtUtc == null || r.ReferencePhotoViewedAtUtc == null ||
                !System.IO.File.Exists(path) || !System.IO.File.Exists(photos.Prompt(id)))
                return Conflict(new { message = "Review both photos first." });
            if (IsOpeningReview(r)
                ? body.VerificationBasis != "ReviewedReference"
                : body.VerificationBasis is not ("Profile" or "KnownStudent" or "IndependentCheck") ||
                  body.VerificationBasis == "Profile" && path == photos.Face(id))
                return BadRequest(new { message = "Select how you verified this student's identity." });
            var reference = await System.IO.File.ReadAllBytesAsync(path, Ct);
            if (r.ReferenceDigest != Convert.ToHexString(SHA256.HashData(reference)))
                return Conflict(new { message = "The reference changed. Reload and review it again." });
            if (!IsOpeningReview(r))
            {
                r.AdmissionId = "manual_" + Guid.NewGuid().ToString("N");
                await CheckInPhotos.WriteAsync(photos.Reference(r.AdmissionId), reference, Ct);
            }
            var start = ExamSchedule.For(r.Exam).Start;
            var wait = now < start || r.SubmittedAtUtc < start;
            r.Status = wait ? "ApprovedWaitingOpen" : "ApprovedReady";
            r.ExpiresAtUtc = wait && start > now ? start.AddMinutes(5) : (start > now ? start : now).AddMinutes(2);
            if (body.VerificationBasis != "ReviewedReference") r.VerificationBasis = body.VerificationBasis;
        }
        else r.Status = "Denied";
        r.ReviewedAtUtc = now;
        r.ReviewedBy = Actor;
        r.ReviewerNotes = body.Notes.Trim();
        await SaveAsync(r, body.Approve.Value ? "ManualAdmissionApproved" : "ManualAdmissionDenied");
        photos.Remove(r, reference: !body.Approve.Value);
        return Ok(new { r.Id, r.Status, r.ReviewedAtUtc, r.ReviewerNotes });
    }
}
