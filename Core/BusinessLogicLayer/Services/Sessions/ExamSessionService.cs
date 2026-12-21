using System.Text.Json;
using BusinessLogicLayer.DTOs.Exam;
using BusinessLogicLayer.Interfaces;
using BusinessLogicLayer.Constants;
using BusinessLogicLayer.DTOs.ExamSession;
using DataAccessLayer.Data;
using DataAccessLayer.Entities;
using Microsoft.EntityFrameworkCore;

namespace BusinessLogicLayer.Services.Sessions;

public sealed class ResumeRequiredException(int sessionId) : InvalidOperationException("Teacher approval required after a restart.")
{
    public int SessionId { get; } = sessionId;
}

public class ExamSessionService(AppDbContext db) : IExamSessionService
{
    private IQueryable<ExamSession> Details => db.Sessions.WithDetails();

    public async Task<ExamSessionDto> StartSessionAsync(StartSessionDto dto)
    {
        await using var tx = await db.Database.BeginTransactionAsync();
        var lockName = $"attempt:{dto.StudentId}:{dto.ExamId}";
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(2,hashtext({lockName}))");
        var student = await db.Users.FindAsync(dto.StudentId) ?? throw new KeyNotFoundException("Student not found.");
        var exam = await db.Exams.Include(e => e.Questions).ThenInclude(q => q.Options).FirstOrDefaultAsync(e => e.Id == dto.ExamId)
            ?? throw new KeyNotFoundException("Exam not found.");
        if (student.Role != SystemRoles.Student) throw new InvalidOperationException("Student access required.");
        if (!string.IsNullOrWhiteSpace(exam.AllowedGroup) && exam.AllowedGroup != student.Group)
            throw new InvalidOperationException("This exam is not assigned to your group.");
        if (await db.Sessions.AnyAsync(s => s.StudentId == dto.StudentId && s.ExamId == dto.ExamId && s.IntegrityVerdict == ExamSession.Retake))
            throw new InvalidOperationException("Access to this exam has been closed.");
        var now = DateTime.UtcNow;
        if (dto.QuestionFormatVersion < 1 && exam.Questions.Any(q =>
            q.Options.Count == 0 || q.MultipleAnswers || q.AudioHash != null))
            throw new InvalidOperationException("Update the desktop client to use this exam's question formats.");
        var scheduledStart=exam.ScheduledStartTime ?? exam.CreatedAt;
        var scheduledEnd=scheduledStart.AddMinutes(exam.DurationMinutes);
        if (now >= scheduledEnd) throw new InvalidOperationException("The exam window has ended.");
        if (scheduledStart > now) throw new InvalidOperationException("The exam has not started yet.");
        var session = await Details.FirstOrDefaultAsync(s => s.StudentId == dto.StudentId && s.ExamId == dto.ExamId && !s.IsFinished);
        if (session is not null) {
            await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{session.Id})");
            await db.Entry(session).ReloadAsync();
            if (session.IntegrityVerdict == ExamSession.Retake)
                throw new InvalidOperationException("Access to this exam has been closed.");
            if (session.IsFinished) session=null;
        }
        if (session is null)
        {
            if (await db.Sessions.AnyAsync(s => s.AdmissionId == dto.AdmissionId)) throw new InvalidOperationException("This verification has already been used.");
            if (await db.Sessions.CountAsync(s => s.StudentId == dto.StudentId && s.ExamId == dto.ExamId) >= exam.MaxAttempts)
                throw new InvalidOperationException("The attempt limit has been reached.");
            if (exam.DurationMinutes is < 1 or > 480 || exam.Questions.Count == 0) throw new InvalidOperationException("The exam is not ready.");
            session = new ExamSession { Student = student, StudentId = student.Id, Exam = exam, ExamId = exam.Id,
                CorrectiveGlassesAllowed = exam.GlassesStudentIds.Contains(student.Id),
                PassingScoreAtStart = exam.PassingScore, StartTime = now, DeadlineUtc = scheduledEnd, AdmissionId = dto.AdmissionId,
                ExamSnapshotJson = SessionSnapshot.Create(exam), LastSeenAt = now };
            db.Sessions.Add(session);
        }
        else
        {
            if (session.DeadlineUtc <= now) throw new InvalidOperationException("The attempt has expired.");
            var approvedInterruption = session.Status == "ResumeApproved"
                && session.ActiveClientId == "resume:" + dto.LoginSession;
            var sameClient = session.Status == "InProgress" && dto.CurrentClientId == session.ActiveClientId;
            if (!sameClient && !approvedInterruption)
                throw new ResumeRequiredException(session.Id);
            session.Status = "InProgress";
            var history = JsonSerializer.Deserialize<List<object>>(session.IntegrityHistoryJson ?? "[]") ?? new();
            history.Add(new { verdict = "Resumed", at = now, approvedInterruption, lastSeenAt = session.LastSeenAt,
                              lastCameraAt = session.LastAnalysisAt, lastAudioAt = session.LastAudioAt });
            session.IntegrityHistoryJson = JsonSerializer.Serialize(history);
        }
        session.LastSeenAt = now;
        session.ActiveClientId = Guid.NewGuid().ToString("N");
        session.EvidenceClientId ??= Guid.NewGuid().ToString("N");
        // Once bypassed, a resumed attempt remains marked even after a normal verification.
        if (dto.AdmissionId?.StartsWith("dev_") == true) session.AdmissionId = dto.AdmissionId;
        session.AdmissionId ??= dto.AdmissionId;
        if(session.DeadlineUtc is null || session.DeadlineUtc > scheduledEnd) session.DeadlineUtc=scheduledEnd;
        session.ExamSnapshotJson ??= SessionSnapshot.Create(exam);
        if (!dto.SupportsRecordingOptions && !session.RecordsScreen())
            throw new InvalidOperationException("Update the desktop client before starting an exam with screen recording disabled.");
        if (session.RequiresDeskCamera() && !dto.DeskCameraReady)
            throw new InvalidOperationException("This exam requires two cameras. Check both cameras before starting.");
        await db.SaveChangesAsync();
        await tx.CommitAsync();
        return session.ToDto(includeWritten: true);
    }

    private async Task<ExamSession> OwnSession(Guid studentId, int id) {
        var session = await Details.FirstOrDefaultAsync(s => s.Id == id && s.StudentId == studentId) ?? throw new KeyNotFoundException("Session not found.");
        // An earlier controller read may already be tracked. Reload after the lock before checking lifecycle/lease.
        await db.Entry(session).ReloadAsync();
        return session;
    }

    public async Task<ExamSessionDto> SaveAnswersAsync(Guid studentId, int sessionId, Dictionary<int, JsonElement> answers, string clientId)
    {
        await using var tx = await db.Database.BeginTransactionAsync();
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{sessionId})");
        var s = await OwnSession(studentId, sessionId);
        if (s.ActiveClientId != clientId) throw new InvalidOperationException("The attempt was resumed in another client.");
        if (s.IsFinished || DateTime.UtcNow >= (s.DeadlineUtc ?? s.StartTime.AddMinutes(s.Exam.DurationMinutes)))
            throw new InvalidOperationException("The session no longer accepts answers.");
        SessionGrading.ValidateAnswers(SessionSnapshot.Questions(s.ExamSnapshotJson), answers);
        QuestionJournal.SaveAnswers(s, answers);
        s.LastSeenAt = DateTime.UtcNow;
        await db.SaveChangesAsync(); await tx.CommitAsync();
        return s.ToDto(includeWritten: true);
    }

    public async Task<ExamSessionDto> SubmitAsync(Guid studentId, int examId, SubmitAnswersDto dto)
    {
        await using var tx = await db.Database.BeginTransactionAsync();
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{dto.SessionId})");
        var s = await OwnSession(studentId, dto.SessionId);
        if (s.ExamId != examId) throw new ArgumentException("Session does not belong to this exam.");
        if (s.IsFinished)
        {
            LateAnswerReview.Capture(s, dto);
            await db.SaveChangesAsync();
            await tx.CommitAsync();
            return s.ToDto(includeWritten: true);
        }
        var deadline = s.DeadlineUtc ?? s.StartTime.AddMinutes(s.Exam.DurationMinutes);
        var now = DateTime.UtcNow;
        var timedOut = now >= deadline;
        if (dto.DeadlineSubmission && !timedOut) throw new InvalidOperationException("The deadline has not elapsed.");
        if (!dto.DeadlineSubmission && s.ActiveClientId != dto.ClientId) throw new InvalidOperationException("The attempt was resumed in another client.");
        if (ExtraTime.WaitForDecision(s, dto, deadline, now))
        {
            await db.SaveChangesAsync();
            await tx.CommitAsync();
            return s.ToDto(includeWritten: true);
        }
        if (timedOut && s.Status is "ResumeRequested" or "ResumeApproved")
        {
            s.Status = "AccessClosed";
            s.IsFinished = true;
            s.EndTime = deadline;
            s.IntegrityVerdict = ExamSession.Retake;
            s.IntegrityReviewedAt = DateTime.UtcNow;
            s.IntegrityNotes = "The attempt did not resume before the deadline.";
            await db.SaveChangesAsync();
            await tx.CommitAsync();
            return s.ToDto(includeWritten: true);
        }
        SessionGrading.Grade(s, dto.Answers, timedOut);
        s.SubmissionId = dto.SubmissionId == Guid.Empty ? Guid.NewGuid() : dto.SubmissionId;
        s.EndTime = timedOut ? deadline : DateTime.UtcNow;
        LateAnswerReview.Capture(s, dto);
        s.IsFinished = true;
        await db.SaveChangesAsync(); await tx.CommitAsync();
        return s.ToDto(includeWritten: true);
    }

    public async Task<ExamSessionDto> HeartbeatAsync(Guid studentId, int sessionId, string clientId)
    {
        await using var tx=await db.Database.BeginTransactionAsync();
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{sessionId})");
        var s = await OwnSession(studentId, sessionId);
        if (s.ActiveClientId != clientId) throw new InvalidOperationException("The attempt was resumed in another client.");
        if (!s.IsFinished && s.DeadlineUtc > DateTime.UtcNow) { s.LastSeenAt = DateTime.UtcNow; await db.SaveChangesAsync(); }
        await tx.CommitAsync(); return s.ToDto();
    }

    public async Task<ExamSessionDto> TerminateAsync(int sessionId)
    {
        await using var tx = await db.Database.BeginTransactionAsync();
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{sessionId})");
        var s = await Details.FirstOrDefaultAsync(s => s.Id == sessionId) ?? throw new KeyNotFoundException("Session not found.");
        if (s.Status is "ResumeRequested" or "ResumeApproved")
            throw new InvalidOperationException("Resolve the interruption request before stopping the attempt.");
        if (!s.IsFinished) { s.IsFinished = true; s.Status = "TerminatedByProctor"; s.EndTime = DateTime.UtcNow; await db.SaveChangesAsync(); }
        await tx.CommitAsync(); return s.ToDto();
    }
}
