using System.Security.Claims;
using System.Text.Json;
using Core.Security;
using DataAccessLayer.Data;
using DataAccessLayer.Entities;
using Microsoft.EntityFrameworkCore;

namespace Core.Services.Recordings;

public enum RecordingOutcome { Saved, Invalid, Forbidden, Conflict, InspectorUnavailable, StorageLow }

public sealed record RecordingResult(RecordingOutcome Outcome, object? Body = null);

public sealed class RecordingService(AppDbContext db, SessionAccess access, RecordingStorage storage, VideoInspector inspector)
{
    public async Task<RecordingResult> UploadAsync(
        ClaimsPrincipal user, string? token, int sessionId, int chunkIndex, IFormFile file,
        string stream, double? startOffsetSeconds, double? durationSeconds, CancellationToken ct)
    {
        if (!await access.CanCommandAsync(user, sessionId, token, evidence: true))
            return new(RecordingOutcome.Forbidden);
        var attempt = await db.Sessions.AsNoTracking().SingleOrDefaultAsync(s => s.Id == sessionId, ct);
        if (attempt is null) return new(RecordingOutcome.Forbidden);
        if (attempt.EvidenceStatus == "Expired")
            return new(RecordingOutcome.Invalid, new { message = "Evidence retention period has expired." });
        var plan = attempt.Proctoring();
        if (!plan.Records(stream))
            return new(RecordingOutcome.Forbidden);
        var elapsed = Math.Max(0, ((attempt.EndTime ?? DateTime.UtcNow) - attempt.StartTime).TotalSeconds);
        var maxChunkIndex = Math.Min(2048, (int)Math.Ceiling(elapsed / 5.0) + 12);
        if (chunkIndex > maxChunkIndex)
            return new(RecordingOutcome.Invalid, new { message = "Chunk index exceeds elapsed attempt duration." });
        if (startOffsetSeconds is double offset && offset > elapsed + 30)
            return new(RecordingOutcome.Invalid, new { message = "Chunk offset exceeds elapsed attempt duration." });
        if (!storage.HasSufficientDiskSpace(file.Length))
            return new(RecordingOutcome.StorageLow, new { message = "Server storage is low. Recording upload paused." });
        var path = storage.ChunkPath(sessionId, chunkIndex, stream);
        if (stream == "camera") path = storage.LegacyCameraPath(sessionId, chunkIndex) ?? path;
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var temporary = path + "." + Guid.NewGuid().ToString("N") + ".upload";
        try
        {
            var hash = await RecordingStorage.StageChunkAsync(file, temporary, ct);
            if (hash is null) return new(RecordingOutcome.Invalid, new { message = "Expected an MP4 container." });
            double? actualDuration;
            try { actualDuration = await inspector.DurationAsync(temporary, ct, allowAudio: stream == "camera" && plan.Microphone != "Off"); }
            catch (System.ComponentModel.Win32Exception) { return new(RecordingOutcome.InspectorUnavailable, new { message = "Video validation is not configured." }); }
            if (actualDuration is null) return new(RecordingOutcome.Invalid, new { message = "The recording is unreadable or includes an unexpected audio track." });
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
                if (session.IsFinalizedVerdict)
                {
                    // Preserve EvidenceStatus and AcceptedWithGap so late uploads never silently remove
                    // an already-accepted attempt from LMS grade export.
                    AppendLateRecordingHistory(session, $"Late {stream} recording clip #{chunkIndex} uploaded after verdict {session.IntegrityVerdict}.");
                }
                else
                {
                    session.EvidenceStatus = "Pending";
                    session.AcceptedWithGap = false;
                    session.ReopenReview();
                }
                await db.SaveChangesAsync();
            }
            if (plan.Analyzes(stream))
                RecordingReview.Queue(sessionId, chunkIndex, actualDuration.Value, stream, plan.AnalyzeFace && plan.AnalyzeDesk);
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
        var plan = session.Proctoring();
        if (!plan.HasMedia)
            return manifest.Count == 0 && session.EvidenceStatus == "NotRequired"
                ? new(RecordingOutcome.Saved, new { status = session.EvidenceStatus, sessionId })
                : new(RecordingOutcome.Invalid);
        // Older clients included a zero count for a disabled screen.
        if (!plan.RecordScreen && manifest.GetValueOrDefault("screen") == 0) manifest.Remove("screen");
        if (manifest.Keys.Any(stream => !plan.Records(stream)) ||
            (plan.Camera && !manifest.ContainsKey("camera")) || (plan.RecordScreen && !manifest.ContainsKey("screen")))
            return new(RecordingOutcome.Invalid);
        if (plan.Desk) manifest.TryAdd("desk", 0);
        // An earlier client can reconnect after a resumed attempt has already delivered
        // more clips. A stale manifest must never erase the higher known stream counts.
        if (session.EvidenceManifestJson is { } previous)
        {
            var known = JsonSerializer.Deserialize<Dictionary<string,int>>(previous)!;
            foreach (var stream in manifest.Keys.ToArray())
                manifest[stream] = Math.Max(manifest[stream], known.GetValueOrDefault(stream));
        }
        var complete = RecordingCoverage.IsComplete(storage, session, manifest);
        var normalized = JsonSerializer.Serialize(new SortedDictionary<string, int>(manifest, StringComparer.Ordinal));
        var status = complete ? "Delivered" : "Partial";
        if (session.IsFinalizedVerdict)
        {
            if (session.EvidenceManifestJson != normalized || session.EvidenceStatus != status)
            {
                AppendLateRecordingHistory(session, $"Late recording manifest ({status}) received after verdict {session.IntegrityVerdict}.");
                session.EvidenceRevision++;
                session.EvidenceManifestJson = normalized;
            }
        }
        else
        {
            if (session.EvidenceManifestJson != normalized || session.EvidenceStatus != status)
                session.ReopenReview();
            session.EvidenceManifestJson = normalized;
            session.EvidenceStatus = status;
        }
        await db.SaveChangesAsync();
        await tx.CommitAsync();
        return new(RecordingOutcome.Saved, new { status = session.EvidenceStatus, sessionId });
    }

    private static void AppendLateRecordingHistory(ExamSession session, string detail)
    {
        var history = JsonSerializer.Deserialize<List<object>>(session.IntegrityHistoryJson ?? "[]") ?? [];
        history.Add(new { verdict = "LateEvidenceReceived", at = DateTime.UtcNow, source = "recording", notes = detail });
        session.IntegrityHistoryJson = JsonSerializer.Serialize(history);
    }
}
