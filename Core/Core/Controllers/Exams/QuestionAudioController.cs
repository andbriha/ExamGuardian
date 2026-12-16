using System.Security.Cryptography;
using System.Text.Json;
using BusinessLogicLayer.Constants;
using Core.Security;
using DataAccessLayer.Data;
using DataAccessLayer.Entities;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace Core.Controllers.Exams;

[ApiController, Authorize(Roles = SystemRoles.Student)]
[Route("api/Exams/{examId:int}/questions/{questionId:int}/audio")]
[ResponseCache(NoStore = true, Location = ResponseCacheLocation.None)]
public sealed class QuestionAudioController(AppDbContext db, SessionAccess access) : ControllerBase
{
    [HttpGet]
    public async Task<IActionResult> Get(int examId, int questionId, CancellationToken ct)
    {
        var attempt = await access.LatestAttemptAsync(User, examId, Request.Headers["X-Session-Token"], activeOnly: true);
        if (attempt is not { } current) return NotFound();
        var snapshot = await db.Sessions.Where(s => s.Id == current.Id && !s.IsFinished &&
            s.ActiveClientId == current.ClientId && s.DeadlineUtc > DateTime.UtcNow &&
            s.IntegrityVerdict != ExamSession.Retake)
            .Select(s => s.ExamSnapshotJson).SingleOrDefaultAsync(ct);
        if (snapshot == null) return NotFound();
        using var doc = JsonDocument.Parse(snapshot);
        if (doc.RootElement.ValueKind != JsonValueKind.Object ||
            !doc.RootElement.TryGetProperty("Questions", out var questions)) return NotFound();
        var item = questions.EnumerateArray().FirstOrDefault(q => q.GetProperty("Id").GetInt32() == questionId);
        if (item.ValueKind != JsonValueKind.Object || !item.TryGetProperty("AudioHash", out var hash)
            || hash.GetString() is not string expected) return NotFound();
        var bytes = await db.QuestionAudio.Where(a => a.QuestionId == questionId)
            .Select(a => a.Content).SingleOrDefaultAsync(ct);
        if (bytes == null || Convert.ToHexString(SHA256.HashData(bytes)) != expected) return NotFound();
        return File(bytes, "audio/wav");
    }
}
