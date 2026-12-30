using Microsoft.EntityFrameworkCore;
using Core.Security;
using Core.Services.Privacy;
using Core.Services.Recordings;
using DataAccessLayer.Data;
using BusinessLogicLayer.Constants;
using BusinessLogicLayer.DTOs.User;
using BusinessLogicLayer.Interfaces;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Core.Controllers.Students;

[ApiController]
[Route("api/[controller]")]
[Authorize]
public class StudentsController : ControllerBase
{
    private readonly IUserService _userService;
    private readonly IWebHostEnvironment _env;
    private readonly IConfiguration _config;
    private readonly RosterAccess _roster;
    private readonly AppDbContext _db;
    private readonly DataAccessAuditService _audit;
    private readonly StudentPrivacyService _privacy;

    public StudentsController(
        IUserService userService,
        IWebHostEnvironment env,
        IConfiguration config,
        RosterAccess roster,
        AppDbContext db,
        DataAccessAuditService audit,
        StudentPrivacyService privacy)
    {
        _userService = userService;
        _env = env;
        _config = config;
        _roster = roster;
        _db = db;
        _audit = audit;
        _privacy = privacy;
    }

    private string? RemoteIp => HttpContext.Connection.RemoteIpAddress?.ToString();

    [HttpGet]
    [Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> GetAll()
    {
        var students = await _userService.GetAllStudentsAsync();
        var groups = await _roster.Groups(SessionAccess.UserId(User));
        return Ok(groups is null
            ? students
            : students.Where(s => s.AnonymizedAt is null && groups.Contains(s.Group ?? "")));
    }

    [HttpGet("{id:guid}")]
    [Authorize(Roles = $"{SystemRoles.Examiner},{SystemRoles.Student}")]
    public async Task<IActionResult> GetById(Guid id)
    {
        if (User.IsInRole(SystemRoles.Student) && Core.Security.SessionAccess.UserId(User) != id) return NotFound();
        if (User.IsInRole(SystemRoles.Examiner) && !await _roster.CanStudent(User, id)) return NotFound();
        var student = await _userService.GetByIdAsync(id);
        return student is null ? NotFound() : Ok(student);
    }

    [HttpPost]
    [Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Create([FromBody] CreateUserDto dto)
    {
        dto.Role = SystemRoles.Student;
        var group = string.IsNullOrWhiteSpace(dto.Group) ? "Default group" : dto.Group.Trim();
        if (group.Length > 100 || group.Any(char.IsControl))
            return BadRequest(new { message = "Group name must be 1–100 characters without control characters." });
        if (!await _roster.CanCreateInGroup(SessionAccess.UserId(User), group)) return Forbid();

        try
        {
            await using var transaction = await _db.Database.BeginTransactionAsync(System.Data.IsolationLevel.Serializable);
            if (!await _roster.CanCreateInGroup(SessionAccess.UserId(User), group)) return Forbid();
            await _roster.GrantCreator(SessionAccess.UserId(User), group);
            var created = await _userService.CreateAsync(dto);
            await transaction.CommitAsync();
            return CreatedAtAction(nameof(GetById),
                new { id = created.Id }, created);
        }
        catch (InvalidOperationException ex)
        {
            return Conflict(new { message = ex.Message });
        }
    }

    private string GetInferenceImagesPath() =>
        SessionMediaPurge.ResolveInferenceImagesPath(_env, _config, createFallback: true);

    [HttpPost("{id:guid}/photo")]
    [Authorize(Roles = SystemRoles.Examiner)]
    [RequestSizeLimit(4 * 1024 * 1024 + 65536)]
    public async Task<IActionResult> UploadPhoto(Guid id, IFormFile photo, [FromServices] DataAccessLayer.Data.AppDbContext db)
    {
        if (photo is null || photo.Length == 0)
            return BadRequest(new { message = "The file is empty." });

        if (User.IsInRole(SystemRoles.Examiner) && !await _roster.CanStudent(User, id)) return NotFound();
        var student = await _userService.GetByIdAsync(id);
        if (student is null) return NotFound();
        if (student.AnonymizedAt is not null)
            return Conflict(new { message = "Anonymized student accounts cannot be modified." });

        if (await EntityFrameworkQueryableExtensions.AnyAsync(db.Sessions, s => s.StudentId == id && !s.IsFinished))
            return Conflict(new { message = "Finish the active attempt before changing the reference photo." });
        var inferenceImages = GetInferenceImagesPath();
        Directory.CreateDirectory(inferenceImages);

        if (photo.Length > 4 * 1024 * 1024) return BadRequest(new { message = "Photo too large." });
        var bytes = new byte[photo.Length];
        await using (var input = photo.OpenReadStream()) await input.ReadExactlyAsync(bytes);
        var sanitized = await ImageSanitizer.JpegAsync(bytes, HttpContext.RequestAborted, 4 * 1024 * 1024);
        if (sanitized is null)
            return BadRequest(new { message = "Upload a JPEG photograph." });
        var filePathById = Path.Combine(inferenceImages, $"{id}.jpg");
        var temporary = filePathById + "." + Guid.NewGuid().ToString("N") + ".upload";
        await System.IO.File.WriteAllBytesAsync(temporary, sanitized);
        System.IO.File.Move(temporary, filePathById, true);

        // Save relative path in DB
        var photoUrl = $"images/{id}.jpg";
        await _userService.UpdatePhotoAsync(id, photoUrl);
        await _audit.RecordAsync(User, "StudentPhotoUploaded", subjectStudentId: id, resource: photoUrl, ipAddress: RemoteIp);

        return Ok(new { photoUrl });
    }

    [HttpGet("{id:guid}/photo")]
    [Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> GetPhoto(Guid id)
    {
        if (User.IsInRole(SystemRoles.Examiner) && !await _roster.CanStudent(User, id)) return NotFound();
        var student = await _userService.GetByIdAsync(id);
        if (student is null)
            return NotFound(new { message = "Student not found." });

        var inferenceImages = GetInferenceImagesPath();
        var filePathById = Path.Combine(inferenceImages, $"{id}.jpg");
        string? targetPath = System.IO.File.Exists(filePathById) ? filePathById : null;

        if (targetPath is null)
            return NotFound(new { message = "Select a photo to upload." });

        var bytes = await System.IO.File.ReadAllBytesAsync(targetPath);
        await _audit.RecordAsync(User, "StudentPhotoViewed", subjectStudentId: id, ipAddress: RemoteIp);
        return File(bytes, "image/jpeg");
    }

    [HttpDelete("{id:guid}/photo")]
    [Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> DeletePhoto(Guid id)
    {
        if (!await _roster.CanStudent(User, id)) return NotFound();
        var student = await _userService.GetByIdAsync(id);
        if (student is null) return NotFound();
        if (student.AnonymizedAt is not null)
            return Conflict(new { message = "Anonymized student accounts cannot be modified." });
        if (await _db.Sessions.AnyAsync(s => s.StudentId == id && !s.IsFinished))
            return Conflict(new { message = "Finish the active attempt before removing the reference photo." });

        SessionMediaPurge.DeleteReferencePhoto(id, _env, _config);
        await _userService.UpdatePhotoAsync(id, null);
        await _audit.RecordAsync(User, "StudentPhotoDeleted", subjectStudentId: id, ipAddress: RemoteIp);
        return NoContent();
    }

    [HttpGet("{id:guid}/personal-data-export")]
    [Authorize(Roles = $"{SystemRoles.Examiner},{SystemRoles.Student}")]
    public async Task<IActionResult> ExportPersonalData(Guid id, CancellationToken ct)
    {
        if (User.IsInRole(SystemRoles.Student) && SessionAccess.UserId(User) != id) return NotFound();
        if (User.IsInRole(SystemRoles.Examiner) && !await _roster.CanStudent(User, id)) return NotFound();

        var export = await _privacy.BuildPersonalDataExportAsync(id, User, RemoteIp, ct);
        if (export is null) return NotFound();

        Response.Headers.CacheControl = "no-store";
        Response.Headers.ContentDisposition = $"attachment; filename=\"personal-data-{id}.json\"";
        return Ok(export);
    }

    [HttpPost("{id:guid}/anonymize")]
    [Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Anonymize(Guid id, [FromBody] AnonymizeStudentRequest? request = null, CancellationToken ct = default)
    {
        if (!await _roster.IsAdmin(SessionAccess.UserId(User))) return Forbid();
        try
        {
            var result = await _privacy.AnonymizeStudentAsync(id, User, request?.Reason, RemoteIp, ct);
            return Ok(result);
        }
        catch (ArgumentException ex)
        {
            return BadRequest(new { message = ex.Message });
        }
        catch (KeyNotFoundException ex)
        {
            return NotFound(new { message = ex.Message });
        }
        catch (InvalidOperationException ex)
        {
            return Conflict(new { message = ex.Message });
        }
    }

    [HttpDelete("{id:guid}")]
    [Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Delete(Guid id)
    {
        if (!await _roster.CanStudent(User, id)) return NotFound();
        try
        {
            await using var tx = await _db.Database.BeginTransactionAsync();
            var privacy = $"privacy:{id:N}";
            await _db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(2,hashtext({privacy}))");
            var requests = await _db.AdmissionRequests.AsNoTracking().Where(r => r.StudentId == id).ToListAsync();
            await _userService.DeleteAsync(id);
            await tx.CommitAsync();
            var photos = new CheckInPhotos(_env, _config);
            foreach (var request in requests) photos.Remove(request);
            SessionMediaPurge.DeleteReferencePhoto(id, _env, _config);
            await _audit.RecordAsync(User, "StudentDeleted", subjectStudentId: id, ipAddress: RemoteIp);
            return NoContent();
        }
        catch (Microsoft.EntityFrameworkCore.DbUpdateException)
        {
            return Conflict(new { message = "Students with existing attempts cannot be deleted. Use anonymization to erase personal data while preserving academic integrity records." });
        }
        catch (KeyNotFoundException ex)
        {
            return NotFound(new { message = ex.Message });
        }
    }
}

public record AnonymizeStudentRequest(string? Reason = null);
