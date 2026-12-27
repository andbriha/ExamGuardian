using System.Text.Json;
using DataAccessLayer.Data;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Caching.Memory;

namespace Core.Services.Sessions;

public sealed record AttemptPolicy(bool AllowSpeech, bool FlagHeadMovement, string[]? AllowedObjects, bool EstimateGaze = false);

// Only the immutable policy is reusable. A resumed attempt gets a new client ID.
public sealed class AttemptPolicyCache : IDisposable
{
    private readonly MemoryCache cache = new(new MemoryCacheOptions { SizeLimit = 512 });

    public async Task<AttemptPolicy?> ReadAsync(AppDbContext db, int id, Guid studentId,
        string clientId, CancellationToken cancellationToken, bool allowFinished = false)
    {
        var key = (id, studentId, clientId);
        if (cache.TryGetValue(key, out AttemptPolicy? cached)) return cached;

        var query = db.Sessions
            .Where(s => s.Id == id && s.StudentId == studentId && s.ActiveClientId == clientId);
        if (!allowFinished) query = query.Where(s => !s.IsFinished);
        var source = await query
            .Select(s => new { s.ExamSnapshotJson, s.Exam.AllowSpeech, s.Exam.FlagHeadMovement, s.Exam.AllowedObjectsJson })
            .SingleOrDefaultAsync(cancellationToken);
        if (source is null) return null;

        using var snapshot = JsonDocument.Parse(source.ExamSnapshotJson ?? "{}");
        var root = snapshot.RootElement;
        JsonElement Field(string name) =>
            root.ValueKind == JsonValueKind.Object && root.TryGetProperty(name, out var field) ? field : default;
        var speech = Field("AllowSpeech");
        var movement = Field("FlagHeadMovement");
        var objects = Field("AllowedObjects");
        const JsonValueKind missing = JsonValueKind.Undefined;
        var policy = new AttemptPolicy(
            speech.ValueKind == missing ? source.AllowSpeech : speech.GetBoolean(),
            movement.ValueKind == missing ? source.FlagHeadMovement : movement.GetBoolean(),
            objects.ValueKind == missing ? JsonSerializer.Deserialize<string[]>(source.AllowedObjectsJson) : objects.Deserialize<string[]>(),
            Field("EstimateGaze").ValueKind == JsonValueKind.True);
        // Older snapshots may depend on current exam settings. Never cache those fallbacks.
        if (speech.ValueKind != missing && movement.ValueKind != missing && objects.ValueKind != missing)
            cache.Set(key, policy, new MemoryCacheEntryOptions
                { Size = 1, AbsoluteExpirationRelativeToNow = TimeSpan.FromMinutes(10) });
        return policy;
    }

    public void Dispose() => cache.Dispose();
}
