using System.Security.Claims;
using System.Text.Json;
using BusinessLogicLayer.Constants;
using Core.Security;
using Core.Services.Recordings;
using DataAccessLayer.Data;
using DataAccessLayer.Entities;
using Microsoft.EntityFrameworkCore;

namespace Core.Services.Privacy;

public sealed record AnonymizationResult(Guid StudentId, DateTime AnonymizedAtUtc, int PurgedSessionCount);

public sealed class StudentPrivacyService(
    AppDbContext db,
    IWebHostEnvironment env,
    IConfiguration config,
    DataAccessAuditService audit,
    RosterAccess roster)
{
    private static JsonElement? ParseJsonOrNull(string? json)
    {
        if (string.IsNullOrWhiteSpace(json)) return null;
        try
        {
            using var doc = JsonDocument.Parse(json);
            return doc.RootElement.Clone();
        }
        catch (JsonException)
        {
            return null;
        }
    }

    private static string ParseViolationSource(string? metadata)
    {
        if (string.IsNullOrWhiteSpace(metadata)) return "ai";
        try
        {
            using var doc = JsonDocument.Parse(metadata);
            if (doc.RootElement.ValueKind == JsonValueKind.Object &&
                doc.RootElement.TryGetProperty("source", out var src) &&
                src.ValueKind == JsonValueKind.String)
                return src.GetString() ?? "ai";
        }
        catch (JsonException) { }
        return "ai";
    }

    public async Task<object?> BuildPersonalDataExportAsync(
        Guid studentId,
        ClaimsPrincipal caller,
        string? ipAddress,
        CancellationToken ct = default)
    {
        var student = await db.Users.AsNoTracking()
            .SingleOrDefaultAsync(u => u.Id == studentId && u.Role == SystemRoles.Student, ct);
        if (student is null) return null;

        var callerId = SessionAccess.UserId(caller);
        var isExaminer = caller.IsInRole(SystemRoles.Examiner);
        var isAdmin = isExaminer && await roster.IsAdmin(callerId);
        var scopedExaminer = isExaminer && !isAdmin;

        var sessionsQuery = db.Sessions.AsNoTracking()
            .Include(s => s.Exam)
            .Include(s => s.Violations)
            .Where(s => s.StudentId == studentId);
        if (scopedExaminer)
            sessionsQuery = sessionsQuery.Where(s => s.Exam.CreatorId == callerId);
        var sessions = await sessionsQuery
            .OrderByDescending(s => s.StartTime)
            .ToListAsync(ct);

        var overridesQuery = db.EnvironmentOverrides.AsNoTracking()
            .Where(o => o.StudentId == studentId);
        if (scopedExaminer)
            overridesQuery = overridesQuery.Where(o => o.Exam.CreatorId == callerId);
        var overrides = await overridesQuery
            .OrderByDescending(o => o.GrantedAt)
            .Select(o => new
            {
                o.Id,
                o.ExamId,
                controls = ParseJsonOrNull(o.ControlsJson),
                o.Reason,
                grantedAtUtc = o.GrantedAt,
                revokedAtUtc = o.RevokedAt
            })
            .ToListAsync(ct);

        var activeAuthSessions = scopedExaminer
            ? Array.Empty<object>()
            : (await db.AuthSessions.AsNoTracking()
                .Where(a => a.UserId == studentId && a.RevokedAt == null && a.ExpiresAt > DateTime.UtcNow)
                .Select(a => (object)new { a.Id, expiresAtUtc = a.ExpiresAt })
                .ToArrayAsync(ct));

        var visibleSessionIds = sessions.Select(s => s.Id).ToHashSet();
        var accessHistoryQuery = db.DataAccessLogs.AsNoTracking()
            .Where(l => l.SubjectStudentId == studentId);
        if (scopedExaminer)
            accessHistoryQuery = accessHistoryQuery.Where(l => l.SessionId != null && visibleSessionIds.Contains(l.SessionId.Value));
        var accessHistory = await accessHistoryQuery
            .OrderByDescending(l => l.OccurredAtUtc)
            .ThenByDescending(l => l.Id)
            .Take(200)
            .ToListAsync(ct);

        await audit.RecordAsync(
            caller,
            "StudentDataExported",
            subjectStudentId: studentId,
            resource: isAdmin ? "admin-dsar" : (isExaminer ? "examiner-scoped-dsar" : "student-self-dsar"),
            ipAddress: ipAddress,
            saveChanges: true,
            ct: ct);

        return new
        {
            schemaVersion = "2026-12-gdpr-dsar-v1",
            exportedAtUtc = DateTime.UtcNow,
            legalBasisNote = "GDPR Art. 15 (Right of Access) and Art. 20 (Data Portability). For active unfinished exams, live AI observations are withheld under Art. 15(4) to protect exam integrity.",
            account = new
            {
                student.Id,
                student.FullName,
                student.Login,
                student.Role,
                student.Group,
                hasReferencePhoto = SessionMediaPurge.HasReferencePhoto(studentId, env, config),
                anonymizedAtUtc = student.AnonymizedAt
            },
            activeAuthSessions,
            environmentOverrides = overrides,
            attempts = sessions.Select(s =>
            {
                // Art. 15(4): do not expose live detector internals to students during an active exam.
                var includeObservations = isExaminer || s.IsFinished;
                var observations = includeObservations
                    ? s.Violations
                        .OrderBy(v => v.RelativeTimestampSeconds)
                        .ThenBy(v => v.Id)
                        .Select(v => (object)(isExaminer
                            ? new
                            {
                                v.Id,
                                v.EventId,
                                v.ViolationType,
                                v.RelativeTimestampSeconds,
                                source = ParseViolationSource(v.Metadata),
                                v.Confidence,
                                v.ReviewDecision,
                                v.ReviewNotes,
                                v.ReviewedAt,
                                timestampUtc = v.Timestamp
                            }
                            : new
                            {
                                v.Id,
                                v.ViolationType,
                                v.RelativeTimestampSeconds,
                                source = ParseViolationSource(v.Metadata),
                                v.ReviewDecision,
                                timestampUtc = v.Timestamp
                            }))
                        .ToArray()
                    : Array.Empty<object>();

                return new
                {
                    sessionId = s.Id,
                    s.ExamId,
                    examTitle = s.Exam?.Title ?? "",
                    startTimeUtc = s.StartTime,
                    endTimeUtc = s.EndTime,
                    deadlineUtc = s.DeadlineUtc,
                    s.Status,
                    s.IsFinished,
                    policy = new
                    {
                        recordScreen = s.RecordsScreen(),
                        requireDeskCamera = s.RequiresDeskCamera(),
                        recordQuestionActivity = s.RecordsQuestionActivity(),
                        estimateGaze = s.EstimatesGaze(),
                        disconnectPolicy = s.DisconnectPolicy(),
                        correctiveGlassesAllowed = s.CorrectiveGlassesAllowed
                    },
                    consent = new
                    {
                        acceptedAtUtc = s.ConsentAcceptedAtUtc,
                        policyVersion = s.ConsentPolicyVersion,
                        summary = ParseJsonOrNull(s.ConsentSummaryJson)
                    },
                    academicRecord = new
                    {
                        score = s.IsFinished ? (double?)s.Score : null,
                        passingScoreAtStart = s.PassingScoreAtStart,
                        savedAnswers = ParseJsonOrNull(s.SavedAnswersJson)
                    },
                    review = new
                    {
                        s.IntegrityVerdict,
                        integrityReviewedAtUtc = s.IntegrityReviewedAt,
                        s.AcceptedWithGap,
                        integrityNotes = isExaminer ? s.IntegrityNotes : (s.IntegrityVerdict == "UnderReview" ? null : s.IntegrityNotes),
                        s.EvidenceStatus
                    },
                    storedMedia = SessionMediaPurge.InspectSessionMedia(s.Id, env, config),
                    observations
                };
            }).ToArray(),
            dataAccessHistory = accessHistory.Select(l => (object)(isAdmin
                ? new
                {
                    l.Id,
                    l.OccurredAtUtc,
                    l.ActorUserId,
                    l.ActorRole,
                    l.SessionId,
                    l.Action,
                    l.Resource,
                    l.IpAddress
                }
                : new
                {
                    l.OccurredAtUtc,
                    l.ActorRole,
                    l.SessionId,
                    l.Action,
                    l.Resource
                })).ToArray()
        };
    }

    public async Task<AnonymizationResult> AnonymizeStudentAsync(
        Guid studentId,
        ClaimsPrincipal actor,
        string? reason,
        string? ipAddress,
        CancellationToken ct = default)
    {
        if (reason is { Length: > 500 })
            throw new ArgumentException("Reason must be at most 500 characters.");

        await using var tx = await db.Database.BeginTransactionAsync(ct);
        var lockKey = $"privacy:{studentId:N}";
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(2, hashtext({lockKey}))", ct);

        var student = await db.Users.SingleOrDefaultAsync(u => u.Id == studentId && u.Role == SystemRoles.Student, ct)
            ?? throw new KeyNotFoundException($"Student {studentId} was not found.");

        if (student.AnonymizedAt is not null)
            throw new InvalidOperationException("Student account is already anonymized.");

        if (await db.Sessions.AnyAsync(s => s.StudentId == studentId && !s.IsFinished, ct))
            throw new InvalidOperationException("Finish active attempts before anonymizing this student.");

        var now = DateTime.UtcNow;
        var actorId = SessionAccess.UserId(actor);

        var sessions = await db.Sessions
            .Include(s => s.Violations)
            .Where(s => s.StudentId == studentId)
            .ToListAsync(ct);

        foreach (var session in sessions)
        {
            await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1, {session.Id})", ct);
            SessionMediaPurge.PurgeSessionMedia(session, env, config);
        }

        // Redact accommodation/override reasons (potential Art. 9 special-category notes) and revoke.
        var overrides = await db.EnvironmentOverrides.Where(o => o.StudentId == studentId).ToListAsync(ct);
        foreach (var ov in overrides)
        {
            ov.Reason = "[Redacted on student anonymization]";
            ov.RevokedAt ??= now;
            ov.RevokedBy ??= actorId;
        }

        // Revoke active auth sessions and purge refresh credentials.
        var authSessionIds = await db.AuthSessions.Where(a => a.UserId == studentId).Select(a => a.Id).ToListAsync(ct);
        if (authSessionIds.Count > 0)
        {
            await db.RefreshCredentials.Where(r => authSessionIds.Contains(r.SessionId)).ExecuteDeleteAsync(ct);
            await db.AuthSessions.Where(a => authSessionIds.Contains(a.Id) && a.RevokedAt == null)
                .ExecuteUpdateAsync(s => s.SetProperty(x => x.RevokedAt, now), ct);
        }

        // Replace direct personal identifiers while retaining referential integrity for academic records.
        student.FullName = $"Anonymized Student ({studentId.ToString("N")[..8]})";
        student.Login = $"anon_{studentId:N}";
        student.PasswordHash = BCrypt.Net.BCrypt.HashPassword(Guid.NewGuid().ToString("N") + Guid.NewGuid().ToString("N"));
        student.IssuedPasswordProtected = null;
        student.Group = null;
        var requests = await db.AdmissionRequests.Where(r => r.StudentId == studentId).ToListAsync(ct);
        db.AdmissionRequests.RemoveRange(requests);
        student.PhotoUrl = null;
        student.BioVector = null;
        student.RefreshToken = null;
        student.RefreshTokenExpiryTime = null;
        student.AnonymizedAt = now;

        await audit.RecordAsync(
            actor,
            "StudentAnonymized",
            subjectStudentId: studentId,
            resource: string.IsNullOrWhiteSpace(reason) ? "erasure-request" : reason.Trim(),
            ipAddress: ipAddress,
            saveChanges: false,
            ct: ct);

        await db.SaveChangesAsync(ct);
        await tx.CommitAsync(ct);

        // Delete biometric reference photo from shared volume after transaction commit.
        var photos = new CheckInPhotos(env, config);
        foreach (var request in requests) photos.Remove(request);
        SessionMediaPurge.DeleteReferencePhoto(studentId, env, config);

        return new AnonymizationResult(studentId, now, sessions.Count);
    }
}
