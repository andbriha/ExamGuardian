using System.Text.Json;
using BusinessLogicLayer.DTOs.Exam;
using BusinessLogicLayer.Services.Exams;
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
        await CheckInAccess.LockAsync(db, dto.ExamId, dto.StudentId);
        var student = await db.Users.FindAsync(dto.StudentId) ?? throw new KeyNotFoundException("Student not found.");
        var exam = await db.Exams.Include(e => e.Questions).ThenInclude(q => q.Options).FirstOrDefaultAsync(e => e.Id == dto.ExamId)
            ?? throw new KeyNotFoundException("Exam not found.");
        if (exam.IsDraft) throw new KeyNotFoundException();
        if ((dto.ExpectedPolicyVersion ?? 1) != exam.PolicyVersion) throw new ExamUpdatedException(exam.PolicyVersion);
        if (student.Role != SystemRoles.Student) throw new InvalidOperationException("Student access required.");
        if (student.AnonymizedAt is not null) throw new InvalidOperationException("This account has been anonymized.");
        if (dto.ConsentAccepted == false)
            throw new ArgumentException("Explicit privacy and recording consent is required before starting the exam.");
        string? consentPolicyVersion = null;
        if (dto.ConsentAccepted == true)
        {
            var rawVersion = dto.ConsentPolicyVersion?.Trim();
            if (!string.IsNullOrEmpty(rawVersion))
            {
                if (rawVersion.Length > 64 || rawVersion.Any(char.IsControl))
                    throw new ArgumentException("Invalid consent policy version.");
                consentPolicyVersion = rawVersion;
            }
            else
            {
                consentPolicyVersion = "2026-12-v1";
            }
        }
        if (!string.IsNullOrWhiteSpace(exam.AllowedGroup) && exam.AllowedGroup != student.Group)
            throw new InvalidOperationException("This exam is not assigned to your group.");
        if (await db.Sessions.AnyAsync(s => s.StudentId == dto.StudentId && s.ExamId == dto.ExamId && s.IntegrityVerdict == ExamSession.Retake))
            throw new InvalidOperationException("Access to this exam has been closed.");
        if (dto.QuestionFormatVersion < 1 && exam.Questions.Any(q =>
            q.Options.Count == 0 || q.MultipleAnswers || q.AudioHash != null))
            throw new InvalidOperationException("Update the desktop client to use this exam's question formats.");
        var schedule = ExamSchedule.For(exam);
        var session = await Details.FirstOrDefaultAsync(s => s.StudentId == dto.StudentId && s.ExamId == dto.ExamId && !s.IsFinished);
        if (session is not null) {
            await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{session.Id})");
            await db.Entry(session).ReloadAsync();
            if (session.IntegrityVerdict == ExamSession.Retake)
                throw new InvalidOperationException("Access to this exam has been closed.");
            if (session.IsFinished) session=null;
        }
        // Match PostgreSQL microsecond precision on the first receipt and every resume.
        var now = DateTime.UtcNow;
        now = now.AddTicks(-(now.Ticks % TimeSpan.TicksPerMicrosecond));
        if (now < schedule.Start) throw new InvalidOperationException("The exam has not started yet.");
        if (session is null && !schedule.AllowsStart(now)) throw new InvalidOperationException("The exam window has ended.");
        var plan = session?.ExamSnapshotJson is null ? ProctoringPolicy.For(exam) : session.Proctoring();
        if (exam.ProctoringJson != null && (dto.ProctoringVersion != plan.Version ||
            dto.ExpectedPolicyVersion == null || dto.ConsentAccepted != true ||
            string.IsNullOrWhiteSpace(dto.ConsentPolicyVersion) || string.IsNullOrWhiteSpace(dto.LoginSession)))
            throw new ArgumentException("Update the student app and review this exam's requirements.");
        var admissionId = dto.AdmissionId;
        if (plan.AccountOnly)
        {
            if (admissionId.Length != 0)
                throw new ArgumentException("This exam uses account sign-in only.");
            // Server-owned audit identifier. Never issue or accept this as a bearer credential.
            admissionId = "account_" + Guid.NewGuid().ToString("N");
        }
        else if (string.IsNullOrWhiteSpace(admissionId))
            throw new ArgumentException("A fresh identity verification is required.");
        else if (admissionId.StartsWith("manual_", StringComparison.Ordinal))
        {
            if (plan.CheckIn != "ManualOnly" && !plan.ManualFallback)
                throw new ArgumentException("Examiner check-in is not enabled.");
        }
        else if (plan.CheckIn == "ManualOnly" ||
            (exam.ProctoringJson != null && !admissionId.StartsWith("dev_", StringComparison.Ordinal)
                && dto.AdmissionPolicyVersion != exam.PolicyVersion))
            throw new ArgumentException("Repeat the check-in for the current exam rules.");
        if (await db.ConsumedAdmissions.AnyAsync(a => a.AdmissionId == admissionId)
            || await db.Sessions.AnyAsync(s => s.AdmissionId == admissionId))
            throw new InvalidOperationException("This verification has already been used.");
        AdmissionRequest? manualRequest = null;
        if (admissionId.StartsWith("manual_", StringComparison.Ordinal))
        {
            manualRequest = await db.AdmissionRequests
                .SingleOrDefaultAsync(r => r.AdmissionId == admissionId && r.StudentId == dto.StudentId && r.ExamId == dto.ExamId);
            if (manualRequest is null || manualRequest.Status != "ApprovedReady"
                || manualRequest.ExamPolicyVersion != exam.PolicyVersion
                || manualRequest.ReviewedBy != exam.CreatorId
                || !await CheckInAccess.IsCurrentAsync(db, manualRequest, exam.CreatorId, now)
                || manualRequest.AuthSessionId != dto.LoginSession
                || manualRequest.ConsumedAtUtc is not null
                || manualRequest.ExpiresAtUtc <= now)
                throw new InvalidOperationException("Manual check-in approval is invalid, expired, or belongs to another login session.");
        }
        var activeOverride = await ActiveOverrideAsync(exam.Id, dto.StudentId);
        var overrideScopes = EnvironmentOverridePolicy.ParseScopes(activeOverride?.ControlsJson);
        if (session is null)
        {
            if (await db.Sessions.CountAsync(s => s.StudentId == dto.StudentId && s.ExamId == dto.ExamId) >= exam.MaxAttempts)
                throw new InvalidOperationException("The attempt limit has been reached.");
            if (exam.DurationMinutes is < 1 or > 480 || exam.Questions.Count == 0) throw new InvalidOperationException("The exam is not ready.");
            session = new ExamSession { Student = student, StudentId = student.Id, Exam = exam, ExamId = exam.Id,
                EvidenceStatus = plan.HasMedia ? "Pending" : "NotRequired",
                CorrectiveGlassesAllowed = plan.AllowGlasses || exam.GlassesStudentIds.Contains(student.Id),
                PassingScoreAtStart = exam.PassingScore, StartTime = now, DeadlineUtc = schedule.DeadlineFor(now), AdmissionId = admissionId,
                ExamSnapshotJson = SessionSnapshot.Create(exam), LastSeenAt = now };
            if (dto.ConsentAccepted == true)
            {
                session.ConsentAcceptedAtUtc = now;
                session.ConsentPolicyVersion = consentPolicyVersion;
                session.ConsentSummaryJson = BuildConsentSummaryJson(exam, plan, consentPolicyVersion!, manualRequest != null);
            }
            if (activeOverride is not null)
            {
                session.IntegrityHistoryJson = JsonSerializer.Serialize(new[]
                {
                    new { verdict = "EnvironmentOverrideActive", at = now, reviewerId = activeOverride.GrantedBy,
                          scopes = overrideScopes, notes = activeOverride.Reason }
                });
            }
            db.Sessions.Add(session);
        }
        else
        {
            session.DeadlineUtc ??= schedule.DeadlineFor(session.StartTime);
            if (session.DeadlineUtc <= now) throw new InvalidOperationException("The attempt has expired.");
            var wasExtended = ExtraTime.WasExtended(session);
            var approvedInterruption = session.Status == "ResumeApproved"
                && session.ActiveClientId == "resume:" + dto.LoginSession;
            var sameClient = session.Status is "InProgress" or "Extended" && dto.CurrentClientId == session.ActiveClientId;
            if (!sameClient && !approvedInterruption)
                throw new ResumeRequiredException(session.Id);
            ExtraTime.RecordContact(session, now);
            session.Status = wasExtended ? "Extended" : "InProgress";
            var history = JsonSerializer.Deserialize<List<object>>(session.IntegrityHistoryJson ?? "[]") ?? new();
            history.Add(new { verdict = "Resumed", at = now, approvedInterruption, lastSeenAt = session.LastSeenAt,
                              lastCameraAt = session.LastAnalysisAt, lastAudioAt = session.LastAudioAt });
            session.IntegrityHistoryJson = JsonSerializer.Serialize(history);
            if (session.ConsentAcceptedAtUtc is null && dto.ConsentAccepted == true)
            {
                session.ConsentAcceptedAtUtc = now;
                session.ConsentPolicyVersion = consentPolicyVersion;
                session.ConsentSummaryJson = BuildConsentSummaryJson(exam, plan, consentPolicyVersion!, manualRequest != null);
            }
        }
        session.LastSeenAt = now;
        // Once negotiated, a resumed client must keep ordering its writes.
        if (dto.SupportsAnswerRevisions) session.AnswerRevision ??= 0;
        else if (session.AnswerRevision.HasValue)
            throw new InvalidOperationException("Update the student app to resume this attempt.");
        session.ActiveClientId = Guid.NewGuid().ToString("N");
        session.EvidenceClientId ??= Guid.NewGuid().ToString("N");
        // Once bypassed, a resumed attempt remains marked even after a normal verification.
        if (session.AdmissionId != admissionId && session.AdmissionId?.StartsWith("dev_") != true)
        {
            if (session.AdmissionId is { } old) session.PreviousAdmissionIds = [.. session.PreviousAdmissionIds, old];
            session.AdmissionId = admissionId;
        }
        session.ExamSnapshotJson ??= SessionSnapshot.Create(exam);
        if (!dto.SupportsRecordingOptions && !session.RecordsScreen())
            throw new InvalidOperationException("Update the desktop client before starting an exam with screen recording disabled.");
        if (session.RequiresDeskCamera() && !dto.DeskCameraReady)
            throw new InvalidOperationException("This exam requires two cameras. Check both cameras before starting.");
        if (manualRequest is not null)
        {
            manualRequest.Status = "Consumed";
            manualRequest.ConsumedAtUtc = now;
            var history = JsonSerializer.Deserialize<List<object>>(session.IntegrityHistoryJson ?? "[]") ?? new();
            history.Add(new
            {
                verdict = "ManualCheckInApproved", checkInMethod = "ManualExaminerReview", manualRequest.VerificationBasis,
                at = now,
                reviewerId = manualRequest.ReviewedBy,
                verificationCode = manualRequest.VerificationCode,
                notes = manualRequest.ReviewerNotes
            });
            session.IntegrityHistoryJson = JsonSerializer.Serialize(history);
        }
        db.ConsumedAdmissions.Add(new ConsumedAdmission
        {
            AdmissionId = admissionId,
            StudentId = dto.StudentId,
            ExamId = dto.ExamId,
            ConsumedAtUtc = now
        });
        await db.SaveChangesAsync();
        await tx.CommitAsync();
        var startedDto = session.ToDto(includeWritten: true, forExaminer: false);
        startedDto.EnvironmentOverrides = overrideScopes;
        startedDto.Proctoring = plan;
        return startedDto;
    }

    private static string BuildConsentSummaryJson(Exam exam, ProctoringPolicy plan, string policyVersion, bool manual) =>
        JsonSerializer.Serialize(new
        {
            policyVersion,
            examPolicyVersion = exam.PolicyVersion,
            proctoring = plan,
            requirements = plan.Summary(),
            periodicFaceMatching = plan.Identity != "Off",
            checkInMethod = plan.AccountOnly ? "AccountOnly" : manual ? "ManualExaminerReview" : "Automatic",
            biometricVerification = !plan.AccountOnly && !manual,
            faceCameraAndMicrophone = plan.Camera && plan.Microphone != "Off",
            faceCamera = plan.Camera,
            microphone = plan.Microphone != "Off",
            screenRecording = exam.RecordScreen,
            deskCamera = exam.RequireDeskCamera,
            questionActivityLog = exam.RecordQuestionActivity,
            gazeEstimation = exam.EstimateGaze,
            speechAllowed = exam.AllowSpeech,
            disconnectPolicy = exam.DisconnectPolicy
        });

    private Task<EnvironmentOverride?> ActiveOverrideAsync(int examId, Guid studentId) =>
        db.EnvironmentOverrides.AsNoTracking()
            .Where(o => o.ExamId == examId && o.StudentId == studentId && o.RevokedAt == null)
            .OrderByDescending(o => o.GrantedAt).ThenByDescending(o => o.Id)
            .FirstOrDefaultAsync();

    private async Task<ExamSession> OwnSession(Guid studentId, int id) {
        var session = await Details.FirstOrDefaultAsync(s => s.Id == id && s.StudentId == studentId) ?? throw new KeyNotFoundException("Session not found.");
        // An earlier controller read may already be tracked. Reload after the lock before checking lifecycle/lease.
        await db.Entry(session).ReloadAsync();
        return session;
    }

    public async Task<ExamSessionDto> SaveAnswersAsync(Guid studentId, int sessionId, Dictionary<int, JsonElement> answers, string clientId, long? revision)
    {
        await using var tx = await db.Database.BeginTransactionAsync();
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{sessionId})");
        var s = await OwnSession(studentId, sessionId);
        if (s.ActiveClientId != clientId) throw new InvalidOperationException("The attempt was resumed in another client.");
        if (s.IsFinished || DateTime.UtcNow >= (s.DeadlineUtc ?? s.StartTime.AddMinutes(s.Exam.DurationMinutes)))
            throw new InvalidOperationException("The session no longer accepts answers.");
        SessionGrading.ValidateAnswers(SessionSnapshot.Questions(s.ExamSnapshotJson), answers);
        if (!AnswerOrdering.Advance(s, revision, answers))
            return s.ToDto(includeWritten: true, forExaminer: false);
        QuestionJournal.SaveAnswers(s, answers);
        var now = DateTime.UtcNow;
        ExtraTime.RecordContact(s, now);
        s.LastSeenAt = now;
        await db.SaveChangesAsync(); await tx.CommitAsync();
        return s.ToDto(includeWritten: true, forExaminer: false);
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
            return s.ToDto(includeWritten: true, forExaminer: false);
        }
        var deadline = s.DeadlineUtc ?? s.StartTime.AddMinutes(s.Exam.DurationMinutes);
        var now = DateTime.UtcNow;
        var timedOut = now >= deadline;
        if (dto.DeadlineSubmission && !timedOut) throw new InvalidOperationException("The deadline has not elapsed.");
        if (!dto.DeadlineSubmission && s.ActiveClientId != dto.ClientId) throw new InvalidOperationException("The attempt was resumed in another client.");
        // A client offline during a group extension can reach its old bell first.
        // This is only a clock refresh. No answer or grade is changed by this request.
        if (dto.LocalTimerElapsed && !timedOut && !dto.DeadlineSubmission && s.Status is "InProgress" or "Extended")
            return s.ToDto(includeWritten: true, forExaminer: false);
        if (ExtraTime.WaitForDecision(s, dto, deadline, now))
        {
            await db.SaveChangesAsync();
            await tx.CommitAsync();
            return s.ToDto(includeWritten: true, forExaminer: false);
        }
        if (timedOut && s.Status is "ResumeRequested" or "ResumeApproved")
        {
            var priorStatus = s.Status;
            SessionGrading.Grade(s, dto.Answers, timedOut: true);
            s.SubmissionId = dto.SubmissionId == Guid.Empty ? Guid.NewGuid() : dto.SubmissionId;
            s.EndTime = deadline;
            s.IsFinished = true;
            s.IntegrityVerdict = "UnderReview";
            var history = JsonSerializer.Deserialize<List<object>>(s.IntegrityHistoryJson ?? "[]") ?? new();
            history.Add(new
            {
                verdict = "InterruptionUnresolved",
                at = now,
                priorStatus,
                lastSeenAt = s.LastSeenAt,
                notes = priorStatus == "ResumeApproved"
                    ? "Continuation was approved, but the attempt reached the deadline before resuming. Saved answers were graded for teacher review."
                    : "The interruption request reached the deadline before teacher review. Saved answers were graded for teacher review."
            });
            s.IntegrityHistoryJson = JsonSerializer.Serialize(history);
            s.EvidenceRevision++;
            await db.SaveChangesAsync();
            await tx.CommitAsync();
            return s.ToDto(includeWritten: true, forExaminer: false);
        }
        if (!timedOut) AnswerOrdering.Advance(s, dto.AnswerRevision, dto.Answers);
        SessionGrading.Grade(s, dto.Answers, timedOut);
        s.SubmissionId = dto.SubmissionId == Guid.Empty ? Guid.NewGuid() : dto.SubmissionId;
        s.EndTime = timedOut ? deadline : DateTime.UtcNow;
        LateAnswerReview.Capture(s, dto);
        s.IsFinished = true;
        await db.SaveChangesAsync(); await tx.CommitAsync();
        return s.ToDto(includeWritten: true, forExaminer: false);
    }

    public async Task<ExamSessionDto> HeartbeatAsync(Guid studentId, int sessionId, string clientId)
    {
        await using var tx=await db.Database.BeginTransactionAsync();
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{sessionId})");
        var s = await OwnSession(studentId, sessionId);
        if (s.ActiveClientId != clientId) throw new InvalidOperationException("The attempt was resumed in another client.");
        var now = DateTime.UtcNow;
        if (!s.IsFinished && s.DeadlineUtc > now) { ExtraTime.RecordContact(s, now); s.LastSeenAt = now; await db.SaveChangesAsync(); }
        var activeOverride = await ActiveOverrideAsync(s.ExamId, s.StudentId);
        await tx.CommitAsync();
        var dto = s.ToDto(forExaminer: false);
        dto.EnvironmentOverrides = EnvironmentOverridePolicy.ParseScopes(activeOverride?.ControlsJson);
        return dto;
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
