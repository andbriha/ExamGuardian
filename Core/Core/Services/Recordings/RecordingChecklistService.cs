using System.Security.Cryptography;
using DataAccessLayer.Entities;
using System.Text.Json;
using BusinessLogicLayer.DTOs.ExamSession;
using Core.Services.Sessions;
using Microsoft.Extensions.Caching.Memory;

namespace Core.Services.Recordings;

public sealed class RecordingChecklistService(RecordingStorage storage) : IDisposable
{
    // Roster polls share counts only. Opening or accepting a decision always reads fresh results.
    private readonly MemoryCache roster = new(new MemoryCacheOptions { SizeLimit = 1024 });
    public void Dispose() => roster.Dispose();

    public record Counts(int Pending, int Required);

    public Counts? ForRoster(int id, long revision, DateTime start, string? history, string? manifest,
        ProctoringPolicy plan, bool finished, string evidenceStatus, string verdict)
    {
        if (!finished || evidenceStatus is "Expired" or "NotRequired" ||
            verdict is "Accepted" or "Rejected" or "Retake") return null;

        // Finalization can publish a manifest without changing the clip revision.
        var key = (id, revision, manifest);
        if (roster.TryGetValue(key, out Counts? cached) && cached != null) return cached;
        var checklist = Inspect(id, start, history, manifest, plan);
        var counts = new Counts(checklist.Pending, checklist.Clips.Count + (checklist.Interruption ? 1 : 0));
        if (manifest == null || counts.Pending > 0) return counts;
        return roster.Set(key, counts, new MemoryCacheEntryOptions
        {
            Size = 1, AbsoluteExpirationRelativeToNow = TimeSpan.FromSeconds(30)
        });
    }

    public RecordingChecklist Inspect(int id, DateTime start, string? history, string? manifest, ProctoringPolicy plan)
    {
        var interruption = plan.HasMedia && ApprovedInterruptions.RequiresReview(start, history);
        var clips = new List<RecordingCheck>();
        var pending = 0;
        if (RecordingReview.Enabled && manifest != null)
        {
            var counts = JsonSerializer.Deserialize<Dictionary<string, int>>(manifest) ?? [];
            foreach (var stream in new[] { "camera", "desk" })
            {
                if (!plan.Analyzes(stream)) continue;
                for (var index = 1; index <= counts.GetValueOrDefault(stream); index++)
                {
                    var result = RecordingReview.Read(id, index, stream);
                    var status = result?.GetProperty("status").GetString();
                    if (status == "clear") continue;
                    if (status == "pending") { pending++; continue; }

                    var reason = "unavailable";
                    double offset = 0;
                    if (status == "review" && result is JsonElement review &&
                        review.TryGetProperty("intervals", out var intervals) &&
                        intervals.ValueKind == JsonValueKind.Array && intervals.GetArrayLength() > 0 &&
                        intervals[0].ValueKind == JsonValueKind.Object)
                    {
                        var first = intervals[0];
                        reason = first.TryGetProperty("reason", out var label) && label.ValueKind == JsonValueKind.String
                            ? label.GetString()! : "unclear";
                        if (first.TryGetProperty("start", out var time) && time.ValueKind == JsonValueKind.Number
                            && time.TryGetDouble(out var seconds) && seconds is >= 0 and <= 180) offset = seconds;
                    }
                    var metadata = RecordingStorage.ReadMetadata(storage.ChunkPath(id, index, stream));
                    clips.Add(new(stream, index, reason, metadata?.StartOffsetSeconds + offset));
                }
            }
        }
        var version = Convert.ToHexString(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(
            new { id, interruption, pending, clips })));
        return new(pending, interruption, clips, version);
    }
}
