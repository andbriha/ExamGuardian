using System.Security.Claims;
using System.Text.Json;
using Core.Security;
using DataAccessLayer.Data;
using Microsoft.EntityFrameworkCore;

namespace Core.Services.Recordings;

public enum RecordingOutcome { Saved, Invalid, Forbidden, Conflict, InspectorUnavailable }

public sealed record RecordingResult(RecordingOutcome Outcome, object? Body = null);

public sealed class RecordingService(AppDbContext db, SessionAccess access, RecordingStorage storage, VideoInspector inspector)
{
    public async Task<RecordingResult> UploadAsync(
        ClaimsPrincipal user, string? token, int sessionId, int chunkIndex, IFormFile file,
        string stream, double? startOffsetSeconds, double? durationSeconds, CancellationToken ct)
    {
        var path = storage.ChunkPath(sessionId, chunkIndex, stream);
        if (stream == "camera") path = storage.LegacyCameraPath(sessionId, chunkIndex) ?? path;
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var temporary = path + "." + Guid.NewGuid().ToString("N") + ".upload";
        try
        {
            var hash = await RecordingStorage.StageChunkAsync(file, temporary, ct);
            if (hash is null) return new(RecordingOutcome.Invalid, new { message = "Expected an MP4 container." });
            double? actualDuration;
            try { actualDuration = await inspector.DurationAsync(temporary, ct); }
            catch (System.ComponentModel.Win32Exception) { return new(RecordingOutcome.InspectorUnavailable, new { message = "Video validation is not configured." }); }
            if (actualDuration is null) return new(RecordingOutcome.Invalid, new { message = "The file has no readable video track." });
            if (durationSeconds is not null && Math.Abs(durationSeconds.Value - actualDuration.Value) > 1) return new(RecordingOutcome.Invalid, new { message = "Duration does not match the video." });

            await using var transaction = await db.Database.BeginTransactionAsync();
            var lockKey = $"evidence:{sessionId}:{stream}:{chunkIndex}";
            await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(3,hashtext({lockKey}))");
            await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{sessionId})");
            if (!await access.CanCommandAsync(user, sessionId, token, evidence: true)) return new(RecordingOutcome.Forbidden);
            var metadata = new ChunkMetadata(startOffsetSeconds, actualDuration, stream, hash);
            var saved = await RecordingStorage.CommitAsync(temporary, path, metadata);
            if (saved.Conflict != null)
                return new(RecordingOutcome.Conflict, new { message = saved.Conflict });

            if (saved.Changed)
            {
                var session = await db.Sessions.FindAsync(sessionId);
                session!.EvidenceRevision++;
                session.EvidenceStatus = "Pending";
                session.ReopenReview();
                await db.SaveChangesAsync();
            }
            if (stream == "camera") RecordingReview.Queue(sessionId, chunkIndex, actualDuration.Value);
            await transaction.CommitAsync();
            return new(RecordingOutcome.Saved, new { status = "saved", sessionId, chunkIndex, stream, sha256 = hash, sizeBytes = file.Length });
        }
        finally
        {
            if (File.Exists(temporary)) File.Delete(temporary);
            if (File.Exists(temporary + ".json")) File.Delete(temporary + ".json");
        }
    }

    public async Task<RecordingResult> FinalizeAsync(
        ClaimsPrincipal user, string? token, int sessionId, Dictionary<string, int> manifest)
    {
        await using var tx = await db.Database.BeginTransactionAsync();
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{sessionId})");
        if (!await access.CanCommandAsync(user, sessionId, token, evidence: true)) return new(RecordingOutcome.Forbidden);
        var session = await db.Sessions.FindAsync(sessionId);
        if (session is null || !session.IsFinished) return new(RecordingOutcome.Conflict, new { message = "Submit answers before finalizing evidence." });
        // An earlier client can reconnect after a resumed attempt has already delivered
        // more clips. A stale manifest must never erase the higher known stream counts.
        if (session.EvidenceManifestJson is { } previous)
        {
            var known = JsonSerializer.Deserialize<Dictionary<string,int>>(previous)!;
            foreach (var stream in new[] { "camera", "screen" })
                manifest[stream] = Math.Max(manifest[stream], known.GetValueOrDefault(stream));
        }
        var complete = RecordingCoverage.IsComplete(storage, session, manifest);
        var normalized = JsonSerializer.Serialize(new Dictionary<string, int>
        {
            ["camera"] = manifest["camera"],
            ["screen"] = manifest["screen"]
        });
        var status = complete ? "Delivered" : "Partial";
        if (session.EvidenceManifestJson != normalized || session.EvidenceStatus != status) session.ReopenReview();
        session.EvidenceManifestJson = normalized;
        session.EvidenceStatus = status;
        await db.SaveChangesAsync();
        await tx.CommitAsync();
        return new(RecordingOutcome.Saved, new { status = session.EvidenceStatus, sessionId });
    }
}
