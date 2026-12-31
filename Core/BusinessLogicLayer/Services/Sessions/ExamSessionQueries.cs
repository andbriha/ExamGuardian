using System.Text.Json;
using BusinessLogicLayer.DTOs.Exam;
using BusinessLogicLayer.Interfaces;
using BusinessLogicLayer.DTOs.ExamSession;
using DataAccessLayer.Data;
using DataAccessLayer.Entities;
using Microsoft.EntityFrameworkCore;

namespace BusinessLogicLayer.Services.Sessions;

public sealed class ExamSessionQueries(AppDbContext db) : IExamSessionQueries
{
    private IQueryable<ExamSession> Details => db.Sessions.AsNoTracking().WithDetails();

    public async Task<IEnumerable<ExamSessionDto>> GetByIdsAsync(List<int> ids, bool forExaminer = true)
    {
        var sessions = await Details.AsSplitQuery().Where(s => ids.Contains(s.Id))
            .OrderByDescending(s => s.StartTime).ToListAsync();
        return sessions.Select(s => s.ToDto(forExaminer: forExaminer));
    }

    public async Task<ExamSessionDto?> GetByIdAsync(int id, bool forExaminer = true)
    {
        var attempt = await Details.SingleOrDefaultAsync(s => s.Id == id);
        if (attempt == null) return null;
        var detail = attempt.ToDto(forExaminer: forExaminer);
        if (forExaminer)
        {
            detail.EvidenceManifestJson = attempt.EvidenceManifestJson;
            detail.LateAnswerCount = LateAnswerReview.PendingCount(attempt.LateAnswersJson);
        }
        detail.RecordScreen = attempt.RecordsScreen();
        detail.EstimateGaze = attempt.EstimatesGaze();
        detail.RecordQuestionActivity = attempt.RecordsQuestionActivity();
        detail.RequireDeskCamera = attempt.RequiresDeskCamera();
        return detail;
    }

    public async Task<ExamDto?> GetExamForSessionAsync(Guid studentId, int examId, int sessionId, string clientId)
    {
        var now = DateTime.UtcNow;
        var session = await db.Sessions
            .Where(s => s.StudentId == studentId && s.ExamId == examId && s.Id == sessionId
                && s.ActiveClientId == clientId && !s.IsFinished
                && (s.DeadlineUtc == null || s.DeadlineUtc > now)
                && s.IntegrityVerdict != ExamSession.Retake)
            .Select(s => new { s.CorrectiveGlassesAllowed, s.ExamSnapshotJson, s.Exam.Title, s.Exam.DurationMinutes, s.Exam.PassingScore })
            .SingleOrDefaultAsync();
        if (session is null) return null;

        using var doc = JsonDocument.Parse(session.ExamSnapshotJson ?? "[]");
        var root = doc.RootElement;
        return new ExamDto
        {
            Proctoring = ProctoringPolicy.FromSnapshot(root),
            Id = examId,
            Title = root.ValueKind == JsonValueKind.Object ? root.GetProperty("Title").GetString()! : session.Title,
            RecordScreen = ExamSession.ReadFlag(root, "RecordScreen", true),
            CorrectiveGlassesAllowed = session.CorrectiveGlassesAllowed,
            EstimateGaze = ExamSession.ReadFlag(root, "EstimateGaze", false),
            ShuffleQuestions = ExamSession.ReadFlag(root, "ShuffleQuestions", false),
            ShuffleOptions = ExamSession.ReadFlag(root, "ShuffleOptions", false),
            DisconnectPolicy = ExamSession.ReadPolicy(root),
            RecordQuestionActivity = ExamSession.ReadFlag(root, "RecordQuestionActivity", false),
            RequireDeskCamera = root.ValueKind == JsonValueKind.Object
                && root.TryGetProperty("RequireDeskCamera", out var desk) && desk.ValueKind == JsonValueKind.True,
            AllowDigitalScratchpad = root.ValueKind == JsonValueKind.Object
                && root.TryGetProperty("AllowDigitalScratchpad", out var pad)
                && pad.ValueKind == JsonValueKind.True,
            EntryWindowMinutes = root.ValueKind == JsonValueKind.Object && root.TryGetProperty("EntryWindowMinutes", out var window)
                ? window.GetInt32() : 0,
            DurationMinutes = session.DurationMinutes,
            PassingScore = session.PassingScore,
            Questions = SessionSnapshot.Questions(root).Select((q, index) => new QuestionDto
            {
                Id = q.Id,
                Written = q.Written,
                Interaction = q.Interaction?.PublicView(q.ShuffledChoices),
                MultipleAnswers = q.MultipleAnswers,
                HasAudio = q.AudioHash != null,
                Text = q.Text ?? "Legacy question",
                Points = q.Points,
                ReportCategory = q.ReportCategory,
                OrderIndex = index,
                Options = (q.Options ?? []).Select((text, i) =>
                    new QuestionOptionDto { Text = text, OrderIndex = i }).ToList()
            }).ToList()
        };
    }
}
