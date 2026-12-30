using System.Text.Json;
using DataAccessLayer.Data;
using Microsoft.EntityFrameworkCore;

namespace Core.Services.Recordings;

public sealed record RetentionRunSummary(
    string Mode,
    int RetentionDays,
    IReadOnlyList<int> CandidateSessionIds,
    IReadOnlyList<int> PurgedSessionIds,
    long EstimatedFreedBytes,
    long FreedBytes);

public sealed record ExamMediaPurgeSummary(
    string Mode,
    int ExamId,
    string ExamTitle,
    bool CanApply,
    IReadOnlyList<int> EligibleSessionIds,
    IReadOnlyList<int> PurgedSessionIds,
    IReadOnlyList<int> SkippedSessionIds,
    IReadOnlyList<int> ActiveSessionIds,
    IReadOnlyList<int> AlreadyExpiredSessionIds,
    long EstimatedFreedBytes,
    long FreedBytes);

// Scheduled and explicit administrator media retention commands. Disabled until Retention:Days >= 7 or an explicit exam purge is requested.
public sealed class RetentionMaintenance(AppDbContext db, IWebHostEnvironment env, IConfiguration config)
{
    public async Task<RetentionRunSummary> RunAsync(bool apply, bool emitConsole = true, CancellationToken cancellationToken = default)
    {
        var days = config.GetValue<int>("Retention:Days");
        if (days < 7) throw new InvalidOperationException("Set Retention__Days to at least 7. No retention policy is enabled by default.");
        var cutoff = DateTime.UtcNow.AddDays(-days);
        var candidateSessions = await db.Sessions.AsNoTracking()
            .Include(s => s.Violations)
            .Where(s => s.IsFinished
                && s.EndTime < cutoff
                && s.IntegrityReviewedAt < cutoff
                && s.IntegrityVerdict != "UnderReview"
                && s.Status != "PendingGrading"
                && s.Status != "TimedOutPendingGrading"
                && s.EvidenceStatus != "Expired")
            .OrderBy(s => s.Id)
            .ToListAsync(cancellationToken);
        var candidates = candidateSessions.Select(s => s.Id).ToList();
        var estimatedBytes = candidateSessions.Sum(s => SessionMediaPurge.EstimateSessionMediaBytes(s, env, config));
        if (emitConsole)
        {
            Console.WriteLine(JsonSerializer.Serialize(new
            {
                mode = apply ? "apply" : "preview",
                retentionDays = days,
                sessionIds = candidates,
                estimatedFreedBytes = estimatedBytes
            }));
        }
        if (!apply)
            return new RetentionRunSummary("preview", days, candidates, Array.Empty<int>(), estimatedBytes, 0);

        var purged = new List<int>();
        long freedBytes = 0;
        foreach (var id in candidates)
        {
            await using var tx = await db.Database.BeginTransactionAsync(cancellationToken);
            await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{id})", cancellationToken);
            var session = await db.Sessions.Include(s => s.Violations).FirstAsync(s => s.Id == id, cancellationToken);
            if (!session.IsFinished
                || session.EndTime >= cutoff
                || session.IntegrityReviewedAt >= cutoff
                || session.IntegrityVerdict == "UnderReview"
                || session.Status is "PendingGrading" or "TimedOutPendingGrading"
                || session.EvidenceStatus == "Expired")
                continue;
            freedBytes += SessionMediaPurge.PurgeSessionMedia(session, env, config);
            await db.SaveChangesAsync(cancellationToken);
            await tx.CommitAsync(cancellationToken);
            purged.Add(id);
            if (emitConsole)
                Console.WriteLine($"Media expired for session {id}; answers, score and review history retained.");
        }
        return new RetentionRunSummary("apply", days, candidates, purged, estimatedBytes, freedBytes);
    }

    public async Task<ExamMediaPurgeSummary> PurgeExamAsync(int examId, bool apply, bool emitConsole = true, CancellationToken cancellationToken = default)
    {
        var exam = await db.Exams.AsNoTracking().FirstOrDefaultAsync(e => e.Id == examId, cancellationToken)
            ?? throw new InvalidOperationException($"Exam {examId} was not found.");
        var sessions = await db.Sessions.AsNoTracking()
            .Include(s => s.Violations)
            .Where(s => s.ExamId == examId)
            .OrderBy(s => s.Id)
            .ToListAsync(cancellationToken);

        var activeIds = sessions.Where(s => !s.IsFinished).Select(s => s.Id).ToList();
        var alreadyExpiredIds = sessions.Where(s => s.IsFinished && s.EvidenceStatus == "Expired").Select(s => s.Id).ToList();
        var eligibleSessions = sessions.Where(s =>
            s.IsFinished
            && s.EvidenceStatus != "Expired"
            && s.IntegrityVerdict != "UnderReview"
            && s.IntegrityReviewedAt != null
            && s.Status != "PendingGrading"
            && s.Status != "TimedOutPendingGrading").ToList();
        var eligibleIds = eligibleSessions.Select(s => s.Id).ToList();
        var eligibleSet = eligibleIds.ToHashSet();
        var skippedIds = sessions
            .Where(s => s.IsFinished && s.EvidenceStatus != "Expired" && !eligibleSet.Contains(s.Id))
            .Select(s => s.Id)
            .ToList();
        var estimatedBytes = eligibleSessions.Sum(s => SessionMediaPurge.EstimateSessionMediaBytes(s, env, config));
        var canApply = activeIds.Count == 0;

        if (!apply)
        {
            if (emitConsole)
            {
                Console.WriteLine(JsonSerializer.Serialize(new
                {
                    mode = "preview",
                    examId,
                    examTitle = exam.Title,
                    canApply,
                    sessionIds = eligibleIds,
                    skippedSessionIds = skippedIds,
                    activeSessionIds = activeIds,
                    alreadyExpiredSessionIds = alreadyExpiredIds,
                    estimatedFreedBytes = estimatedBytes
                }));
            }
            return new ExamMediaPurgeSummary("preview", examId, exam.Title, canApply, eligibleIds, Array.Empty<int>(), skippedIds, activeIds, alreadyExpiredIds, estimatedBytes, 0);
        }

        if (!canApply)
            throw new InvalidOperationException($"Exam {examId} still has active attempts ({string.Join(", ", activeIds)}). Wait until all attempts finish before purging exam media.");

        var purgedIds = new List<int>();
        long freedBytes = 0;
        foreach (var id in eligibleIds)
        {
            await using var tx = await db.Database.BeginTransactionAsync(cancellationToken);
            await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{id})", cancellationToken);
            var session = await db.Sessions.Include(s => s.Violations).FirstAsync(s => s.Id == id, cancellationToken);
            if (session.ExamId != examId
                || !session.IsFinished
                || session.EvidenceStatus == "Expired"
                || session.IntegrityVerdict == "UnderReview"
                || session.IntegrityReviewedAt == null
                || session.Status is "PendingGrading" or "TimedOutPendingGrading")
                continue;
            freedBytes += SessionMediaPurge.PurgeSessionMedia(session, env, config);
            await db.SaveChangesAsync(cancellationToken);
            await tx.CommitAsync(cancellationToken);
            purgedIds.Add(id);
        }

        if (emitConsole)
        {
            Console.WriteLine(JsonSerializer.Serialize(new
            {
                mode = "apply",
                examId,
                examTitle = exam.Title,
                canApply = true,
                sessionIds = purgedIds,
                skippedSessionIds = skippedIds,
                activeSessionIds = activeIds,
                alreadyExpiredSessionIds = alreadyExpiredIds,
                freedBytes
            }));
        }
        return new ExamMediaPurgeSummary("apply", examId, exam.Title, true, eligibleIds, purgedIds, skippedIds, activeIds, alreadyExpiredIds, estimatedBytes, freedBytes);
    }
}
