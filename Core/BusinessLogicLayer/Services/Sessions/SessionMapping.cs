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

    public static ExamSessionDto ToDto(this ExamSession s) => new() {
        ReviewVersion = ReviewStateVersion.Session(s),
        IdentityVerificationSkipped = s.AdmissionId?.StartsWith("dev_") == true,
        Id = s.Id,
        ActiveClientId = s.ActiveClientId,
        EvidenceClientId = s.EvidenceClientId,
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
        ViolationCount = s.Violations.Count,
        PendingObservationCount = s.Violations.Count(v => v.ReviewDecision is "Pending" or "LegacyReviewed" or "InsufficientEvidence"),
        ConfirmedObservationCount = s.Violations.Count(v => v.ReviewDecision == "Confirmed"),
        DeadlineUtc = s.DeadlineUtc ?? s.StartTime.AddMinutes(s.Exam?.DurationMinutes ?? 0),
        ServerTimeUtc = DateTime.UtcNow,
        LastSeenAt = s.LastSeenAt,
        LastAnalysisAt = s.LastAnalysisAt,
        LastAudioAt = s.LastAudioAt,
        Status = s.IsFinished && s.Status == "InProgress" ? "Completed" : s.Status,
        IntegrityHistoryJson = s.IntegrityHistoryJson,
        IntegrityVerdict = s.IntegrityVerdict,
        IntegrityReviewedBy = s.IntegrityReviewedBy,
        IntegrityReviewedAt = s.IntegrityReviewedAt,
        IntegrityNotes = s.IntegrityVerdict == "UnderReview" ? null : s.IntegrityNotes,
        EvidenceStatus = s.EvidenceStatus,
        SavedAnswers = JsonSerializer.Deserialize<Dictionary<int,int>>(s.SavedAnswersJson) ?? new()
    };
}
