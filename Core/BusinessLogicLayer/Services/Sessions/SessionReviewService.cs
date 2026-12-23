using System.Text.Json;
using BusinessLogicLayer.Interfaces;
using BusinessLogicLayer.Services.Proctoring;
using BusinessLogicLayer.DTOs.ExamSession;
using DataAccessLayer.Data;
using DataAccessLayer.Entities;
using Microsoft.EntityFrameworkCore;

namespace BusinessLogicLayer.Services.Sessions;

public sealed class SessionReviewService(AppDbContext db) : ISessionReviewService
{
    public async Task<WrittenResponse[]> WrittenResponsesAsync(int sessionId)
    {
        var s = await db.Sessions.AsNoTracking().SingleAsync(x => x.Id == sessionId);
        if (!SessionGrading.Pending(s)) return [];
        var answers = SessionGrading.ReadAnswers(s);
        return SessionSnapshot.Questions(s.ExamSnapshotJson).Where(q => q.Written)
            .Select(q => new WrittenResponse(q.Id, q.Text ?? "",
                answers.TryGetValue(q.Id, out var value) ? value.GetString()! : "", q.Points)).ToArray();
    }

    public async Task<ExamSessionDto> GradeAsync(int sessionId, Guid reviewerId, Dictionary<int, int> awards, string expectedVersion)
    {
        await using var tx = await db.Database.BeginTransactionAsync();
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{sessionId})");
        var s = await db.Sessions.WithDetails().SingleAsync(x => x.Id == sessionId);
        if (LateAnswerReview.Pending(s)) throw new InvalidOperationException("Review late answers before grading.");
        if (!SessionGrading.Pending(s) || s.IntegrityVerdict == ExamSession.Retake || ReviewStateVersion.Session(s) != expectedVersion)
            throw new InvalidOperationException("This attempt changed or is no longer awaiting marks. Refresh the attempt.");
        SessionGrading.ApplyMarks(s, awards);
        var history = JsonSerializer.Deserialize<List<object>>(s.IntegrityHistoryJson ?? "[]") ?? new();
        history.Add(new { reviewerId, verdict = "WrittenGraded", awards, at = DateTime.UtcNow });
        s.IntegrityHistoryJson = JsonSerializer.Serialize(history);
        await db.SaveChangesAsync();
        await tx.CommitAsync();
        return s.ToDto();
    }

    public async Task<ExamSessionDto> ReviewSessionAsync(int sessionId, Guid reviewerId, string verdict, string notes, string expectedVersion, bool acceptIncompleteEvidence = false) {
        if (verdict is not ("Accepted" or "Rejected" or "Inconclusive" or ExamSession.Retake) || string.IsNullOrWhiteSpace(notes) || notes.Length > 2000) throw new ArgumentException("A verdict and its reason are required.");
        await using var tx = await db.Database.BeginTransactionAsync();
        if (verdict == ExamSession.Retake)
        {
            // Serialize closing access with StartSessionAsync, in the same lock order.
            var key = await db.Sessions.Where(x => x.Id == sessionId)
                .Select(x => new { x.StudentId, x.ExamId }).SingleOrDefaultAsync()
                ?? throw new KeyNotFoundException("Session not found.");
            var lockName = $"attempt:{key.StudentId}:{key.ExamId}";
            await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(2,hashtext({lockName}))");
            if (await db.Sessions.AnyAsync(x => x.StudentId == key.StudentId && x.ExamId == key.ExamId && x.Id > sessionId))
                throw new InvalidOperationException("Close access from the most recent attempt.");
        }
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{sessionId})");
        var s = await db.Sessions.WithDetails().FirstOrDefaultAsync(s => s.Id == sessionId) ?? throw new KeyNotFoundException("Session not found.");
        if (LateAnswerReview.Pending(s) && verdict != ExamSession.Retake) throw new InvalidOperationException("Review late answers before deciding.");
        if (ReviewStateVersion.Session(s) != expectedVersion) throw new InvalidOperationException("The evidence or decision changed. Refresh the attempt before saving.");
        if (!s.IsFinished) throw new InvalidOperationException("Finish the attempt before reviewing it.");
        if (s.IntegrityVerdict == ExamSession.Retake)
            throw new InvalidOperationException("Access to this exam was already closed.");
        if (verdict == "Accepted" && SessionGrading.Pending(s)) throw new InvalidOperationException("Grade written responses first.");
        if (verdict == "Accepted" && s.AdmissionId?.StartsWith("dev_") == true) throw new InvalidOperationException("DEV attempt: identity verification was skipped. This result cannot be accepted.");
        if (verdict == "Accepted" && s.Violations.Any(v => ObservationPolicy.BlocksAcceptance(v.ViolationType, v.ReviewDecision))) throw new InvalidOperationException("Resolve every warning or intervention observation as a detection error or no violation before accepting the attempt.");
        if (verdict == "Accepted" && s.EvidenceStatus != "Delivered")
        {
            if (s.EvidenceStatus == "Expired")
                throw new InvalidOperationException("Evidence expired before review and cannot be accepted.");
            if (!acceptIncompleteEvidence)
                throw new InvalidOperationException("Complete evidence is required for acceptance. Confirm accepting a documented recording gap or use Inconclusive.");
        }
        if (verdict == "Rejected" && !s.Violations.Any(v => v.ReviewDecision == "Confirmed")) throw new InvalidOperationException("Rejection requires a confirmed observation. Use Inconclusive for insufficient evidence.");
        var now = DateTime.UtcNow;
        var acceptedWithGap = verdict == "Accepted" && s.EvidenceStatus != "Delivered";
        var history = JsonSerializer.Deserialize<List<object>>(s.IntegrityHistoryJson ?? "[]") ?? new();
        history.Add(new { reviewerId, verdict, notes, at = now, evidenceStatus = s.EvidenceStatus, acceptedWithGap });
        s.IntegrityHistoryJson = JsonSerializer.Serialize(history);
        s.AcceptedWithGap = acceptedWithGap;
        s.IntegrityVerdict = verdict; s.IntegrityReviewedBy = reviewerId; s.IntegrityReviewedAt = now; s.IntegrityNotes = notes;
        await db.SaveChangesAsync(); await tx.CommitAsync(); return s.ToDto();
    }

}
