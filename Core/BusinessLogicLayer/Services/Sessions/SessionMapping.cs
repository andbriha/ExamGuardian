using System.Text.Json;
using BusinessLogicLayer.Services.Proctoring;
using BusinessLogicLayer.DTOs.ExamSession;
using DataAccessLayer.Entities;
using Microsoft.EntityFrameworkCore;

namespace BusinessLogicLayer.Services.Sessions;

internal static class SessionMapping
{
    public static IQueryable<ExamSession> WithDetails(this IQueryable<ExamSession> sessions) =>
        sessions.Include(s => s.Student).Include(s => s.Exam).Include(s => s.Violations);

    // Text and interactive drafts belong only in the student's save, resume and submission receipts.
    // Examiners fetch submitted text separately for grading.
    private static Dictionary<int, JsonElement> ReceiptAnswers(ExamSession s, bool includeWritten)
    {
        var answers = SessionGrading.ReadAnswers(s);
        if (!includeWritten)
            foreach (var id in answers.Where(a => a.Value.ValueKind is JsonValueKind.String or JsonValueKind.Array).Select(a => a.Key).ToArray())
                answers.Remove(id);
        return answers;
    }

    public static ExamSessionDto ToDto(this ExamSession s, bool includeWritten = false, bool forExaminer = true) => new() {
        Proctoring = forExaminer ? s.Proctoring() : null,
        ReviewVersion = forExaminer ? ReviewStateVersion.Session(s) : "",
        IdentityVerificationSkipped = s.AdmissionId?.StartsWith("dev_") == true,
        Id = s.Id,
        ActiveClientId = s.ActiveClientId,
        EvidenceClientId = s.EvidenceClientId,
        CorrectiveGlassesAllowed = s.CorrectiveGlassesAllowed,
        StudentId = s.StudentId,
        StudentName = s.Student?.FullName ?? "",
        ExamId = s.ExamId,
        ExamTitle = s.Exam?.Title ?? "",
        StartTime = s.StartTime,
        EndTime = s.EndTime,
        Score = s.Score,
        ScoreCalculated = s.IsFinished && (s.Status is "Completed" or "TimedOut"),
        PassingScoreAtStart = s.PassingScoreAtStart,
        IsFinished = s.IsFinished,
        ViolationCount = forExaminer ? s.Violations.Count : 0,
        PendingObservationCount = forExaminer ? s.Violations.Count(v => v.ReviewDecision is "Pending" or "LegacyReviewed" or "InsufficientEvidence") : 0,
        BlockingPendingObservationCount = forExaminer ? s.Violations.Count(v => ObservationPolicy.RequiresDecision(v.ViolationType) && v.ReviewDecision is "Pending" or "LegacyReviewed" or "InsufficientEvidence") : 0,
        ConfirmedObservationCount = forExaminer ? s.Violations.Count(v => v.ReviewDecision == "Confirmed") : 0,
        DeadlineUtc = s.DeadlineUtc ?? s.StartTime.AddMinutes(s.Exam?.DurationMinutes ?? 0),
        ServerTimeUtc = DateTime.UtcNow,
        LastSeenAt = s.LastSeenAt,
        LastAnalysisAt = forExaminer ? s.LastAnalysisAt : null,
        LastAudioAt = forExaminer ? s.LastAudioAt : null,
        LastIdentityVerifiedAt = forExaminer ? s.LastIdentityVerifiedAt : null,
        IdentityChecksCount = forExaminer ? s.IdentityChecksCount : 0,
        Status = s.IsFinished && s.Status == "InProgress" ? "Completed" : s.Status,
        IntegrityHistoryJson = forExaminer ? s.IntegrityHistoryJson : null,
        IntegrityVerdict = s.IntegrityVerdict,
        IntegrityReviewedBy = forExaminer ? s.IntegrityReviewedBy : null,
        IntegrityReviewedAt = s.IntegrityReviewedAt,
        IntegrityNotes = s.IntegrityVerdict == "UnderReview" ? null : s.IntegrityNotes,
        EvidenceStatus = s.EvidenceStatus,
        AcceptedWithGap = s.AcceptedWithGap,
        ConsentAcceptedAtUtc = s.ConsentAcceptedAtUtc,
        ConsentPolicyVersion = s.ConsentPolicyVersion,
        CheckInMethod = CheckInAccess.MethodForReport(s.AdmissionId, s.PreviousAdmissionIds),
        ConsentSummaryJson = s.ConsentSummaryJson,
        AnswerRevision = s.AnswerRevision,
        SavedAnswers = ReceiptAnswers(s, includeWritten)
    };
}
