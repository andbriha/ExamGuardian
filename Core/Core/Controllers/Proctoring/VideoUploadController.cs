using BusinessLogicLayer.Constants;
using Core.Security;
using Core.Services.Privacy;
using Core.Services.Recordings;
using DataAccessLayer.Data;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace Core.Controllers.Proctoring;

[ApiController, Route("api/video"), Authorize]
public class VideoUploadController(SessionAccess access, MediaLinkSigner signer, RecordingStorage storage, RecordingService recordings, AppDbContext db, DataAccessAuditService audit) : ControllerBase
{
    private string? EvidenceToken => Request.Headers["X-Evidence-Token"];

    private IActionResult Respond(RecordingResult result) => result.Outcome switch
    {
        RecordingOutcome.Saved => Ok(result.Body),
        RecordingOutcome.Invalid => BadRequest(result.Body),
        RecordingOutcome.Forbidden => Forbid(),
        RecordingOutcome.Conflict => Conflict(result.Body),
        RecordingOutcome.InspectorUnavailable => StatusCode(StatusCodes.Status503ServiceUnavailable, result.Body),
        RecordingOutcome.StorageLow => StatusCode(StatusCodes.Status507InsufficientStorage, result.Body),
        _ => throw new ArgumentOutOfRangeException(nameof(result))
    };

    [HttpPost("upload-chunk"), Authorize(Roles = SystemRoles.Student)]
    [RequestSizeLimit(128 * 1024 * 1024), RequestFormLimits(MultipartBodyLengthLimit = 128 * 1024 * 1024)]
    public async Task<IActionResult> UploadChunk([FromForm] int sessionId, [FromForm] int chunkIndex, IFormFile file, [FromForm] string stream = "camera", [FromForm] double? startOffsetSeconds = null, [FromForm] double? durationSeconds = null)
    {
        if ((startOffsetSeconds is double offset && !double.IsFinite(offset)) || (durationSeconds is double length && !double.IsFinite(length))) return BadRequest();
        if (stream is not ("camera" or "screen" or "desk") || startOffsetSeconds < 0 || durationSeconds <= 0 || startOffsetSeconds > 86400 || durationSeconds > 180) return BadRequest();
        if (sessionId <= 0 || chunkIndex <= 0 || chunkIndex > 2048 || file is null || file.Length < 12 || file.Length > 128 * 1024 * 1024)
            return BadRequest(new { message = "Invalid video chunk." });
        if (!await access.OwnsSessionAsync(User, sessionId)) return NotFound();
        if (!await access.CanCommandAsync(User, sessionId, EvidenceToken, evidence: true)) return Forbid();
        return Respond(await recordings.UploadAsync(User, EvidenceToken, sessionId, chunkIndex, file,
            stream, startOffsetSeconds, durationSeconds, HttpContext.RequestAborted));
    }

    [HttpGet("{sessionId:int}/chunks")]
    public async Task<IActionResult> GetChunks(int sessionId, string stream = "camera")
    {
        if (!await access.CanReadEvidenceAsync(User, sessionId, EvidenceToken)) return NotFound();
        if (stream is not ("camera" or "screen" or "desk")) return BadRequest();
        var expires = DateTimeOffset.UtcNow.AddMinutes(10).ToUnixTimeSeconds();
        var showReview = (stream is "camera" or "desk") && User.IsInRole(SystemRoles.Examiner);
        if (showReview)
        {
            var snapshot = await db.Sessions.Where(s => s.Id == sessionId).Select(s => s.ExamSnapshotJson).SingleAsync();
            showReview = DataAccessLayer.Entities.ProctoringPolicy.FromSnapshot(snapshot).Analyzes(stream);
        }
        var chunks = storage.Clips(sessionId, stream).OrderBy(clip => clip.Index)
            .Select(clip => new
            {
                metadata = RecordingStorage.ReadMetadata(clip.Path),
                chunkIndex = clip.Index,
                cameraReview = showReview ? RecordingReview.Read(sessionId, clip.Index, stream) : null,
                fileName = Path.GetFileName(clip.Path),
                sizeBytes = new FileInfo(clip.Path).Length,
                url = $"/api/video/{sessionId}/{clip.Index}?expires={expires}&signature={signer.Sign(sessionId, clip.Index, expires, stream)}&stream={stream}"
            }).ToList();
        if (User.IsInRole(SystemRoles.Examiner))
        {
            var studentId = await db.Sessions.AsNoTracking().Where(s => s.Id == sessionId).Select(s => (Guid?)s.StudentId).SingleOrDefaultAsync();
            await audit.RecordAsync(User, "VideoChunkListViewed", subjectStudentId: studentId, sessionId: sessionId,
                resource: $"stream={stream};count={chunks.Count}", ipAddress: HttpContext.Connection.RemoteIpAddress?.ToString());
        }
        return Ok(chunks);
    }

    [HttpGet("{sessionId:int}/{chunkIndex:int}"), AllowAnonymous]
    public async Task<IActionResult> GetChunk(int sessionId, int chunkIndex, long expires, string? signature, string stream = "camera")
    {
        if (stream is not ("camera" or "screen" or "desk")) return BadRequest();
        var canRead = User.Identity?.IsAuthenticated == true &&
            await access.CanReadEvidenceAsync(User, sessionId, EvidenceToken);
        if (!canRead && !signer.Validate(sessionId, chunkIndex, expires, signature, stream))
            return Unauthorized();
        var path = storage.ChunkPath(sessionId, chunkIndex, stream);
        if (!System.IO.File.Exists(path) && stream == "camera")
            path = storage.LegacyCameraPath(sessionId, chunkIndex) ?? path;
        return System.IO.File.Exists(path) ? PhysicalFile(path, "video/mp4", enableRangeProcessing: true) : NotFound();
    }

    [HttpPost("{sessionId:int}/finalize"), Authorize(Roles = SystemRoles.Student)]
    public async Task<IActionResult> FinalizeEvidence(int sessionId, Dictionary<string,int> manifest) {
        if (!await access.OwnsSessionAsync(User, sessionId)) return NotFound();
        if (!await access.CanCommandAsync(User, sessionId, EvidenceToken, evidence: true)) return Forbid();
        if (manifest.Any(x => x.Key is not ("camera" or "screen" or "desk") || x.Value is < 0 or > 2048)) return BadRequest();
        return Respond(await recordings.FinalizeAsync(User, EvidenceToken, sessionId, manifest));
    }
}
