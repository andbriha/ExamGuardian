using System.Text.Json;
using DataAccessLayer.Data;
using Microsoft.EntityFrameworkCore;

namespace Core.Services.Recordings;

// Explicit administrator maintenance command. Disabled until a retention period is configured.
public sealed class RetentionMaintenance(AppDbContext db, IWebHostEnvironment env, IConfiguration config)
{
    public async Task RunAsync(bool apply)
    {
        var days = config.GetValue<int>("Retention:Days");
        if (days < 7) throw new InvalidOperationException("Set Retention__Days to at least 7. No retention policy is enabled by default.");
        var cutoff = DateTime.UtcNow.AddDays(-days);
        var candidates = await db.Sessions.AsNoTracking()
            .Where(s => s.IsFinished && s.EndTime < cutoff && s.IntegrityReviewedAt < cutoff && s.IntegrityVerdict != "UnderReview" && s.EvidenceStatus != "Expired")
            .OrderBy(s => s.Id)
            .Select(s => s.Id)
            .ToListAsync();
        Console.WriteLine(JsonSerializer.Serialize(new { mode = apply ? "apply" : "preview", retentionDays = days, sessionIds = candidates }));
        if (!apply) return;
        foreach (var id in candidates)
        {
            await using var tx = await db.Database.BeginTransactionAsync();
            await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{id})");
            var session = await db.Sessions.Include(s => s.Violations).FirstAsync(s => s.Id == id);
            if (!session.IsFinished || session.EndTime >= cutoff || session.IntegrityReviewedAt >= cutoff || session.IntegrityVerdict == "UnderReview" || session.EvidenceStatus == "Expired") continue;
            SessionMediaPurge.PurgeSessionMedia(session, env, config);
            await db.SaveChangesAsync();
            await tx.CommitAsync();
            Console.WriteLine($"Media expired for session {id}; answers, score and review history retained.");
        }
    }
}
