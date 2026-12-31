using System.Text.Json;
using DataAccessLayer.Data;
using DataAccessLayer.Entities;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Caching.Memory;

namespace Core.Services.Sessions;

public sealed record AttemptPolicy(bool AllowSpeech, bool FlagHeadMovement, string[]? AllowedObjects, ProctoringPolicy Proctoring, bool EstimateGaze = false);

// Only the immutable policy is reusable. A resumed attempt gets a new client ID.
public sealed class AttemptPolicyCache : IDisposable
{
    private readonly MemoryCache cache = new(new MemoryCacheOptions { SizeLimit = 1024 });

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
            ProctoringPolicy.FromSnapshot(root), Field("EstimateGaze").ValueKind == JsonValueKind.True);
        // Older snapshots may depend on current exam settings. Never cache those fallbacks.
        if (speech.ValueKind != missing && movement.ValueKind != missing && objects.ValueKind != missing)
        {
            cache.Set(key, policy, Expiration());
            cache.Set((id, studentId), policy.Proctoring, Expiration());
        }
        return policy;
    }

    private static MemoryCacheEntryOptions Expiration() =>
        new() { Size = 1, AbsoluteExpirationRelativeToNow = TimeSpan.FromMinutes(10) };

    // A delayed AI receipt may outlive the client that submitted the original frame.
    // This lookup never authenticates a client. The update still checks ownership and time.
    public async Task<ProctoringPolicy?> ForReceiptAsync(AppDbContext db, int id, Guid studentId, CancellationToken ct)
    {
        var key = (id, studentId);
        if (cache.TryGetValue(key, out ProctoringPolicy? cached)) return cached;
        var attempt = await db.Sessions.Where(s => s.Id == id && s.StudentId == studentId)
            .Select(s => new { s.ExamSnapshotJson }).SingleOrDefaultAsync(ct);
        if (attempt is null) return null;
        var plan = ProctoringPolicy.FromSnapshot(attempt.ExamSnapshotJson);
        cache.Set(key, plan, Expiration());
        return plan;
    }

    public void Dispose() => cache.Dispose();
}
