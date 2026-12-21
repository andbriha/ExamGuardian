using System.Security.Claims;
using DataAccessLayer.Data;
using DataAccessLayer.Entities;
using Microsoft.EntityFrameworkCore;
using BusinessLogicLayer.Constants;

namespace Core.Security;

public sealed class SessionAccess(AppDbContext db, AttemptTokens tokens)
{
    public static Guid UserId(ClaimsPrincipal user) =>
        Guid.TryParse(user.FindFirst("id")?.Value, out var id) ? id : Guid.Empty;

    public IQueryable<ExamSession> VisibleSessions(ClaimsPrincipal user)
    {
        var id = UserId(user);
        if (id == Guid.Empty) return db.Sessions.Where(_ => false);
        return user.IsInRole(SystemRoles.Examiner)
            ? db.Sessions.Where(s => s.Exam.CreatorId == id)
            : db.Sessions.Where(s => s.StudentId == id);
    }

    public Task<bool> CanReadAsync(ClaimsPrincipal user, int sessionId) =>
        VisibleSessions(user).AnyAsync(s => s.Id == sessionId);

    public Task<bool> OwnsExamAsync(ClaimsPrincipal user, int examId) =>
        db.Exams.AnyAsync(e => e.Id == examId && e.CreatorId == UserId(user));

    public Task<bool> OwnsSessionAsync(ClaimsPrincipal user, int sessionId) =>
        db.Sessions.AnyAsync(s => s.Id == sessionId && s.StudentId == UserId(user));

    public Task<List<int>> AvailableExamsAsync(ClaimsPrincipal user) =>
        AvailableExams(UserId(user)).Select(e => e.Id).ToListAsync();

    public IQueryable<Exam> AvailableExams(Guid id) {
        var student = db.Users.Where(u => u.Id == id && u.Role == SystemRoles.Student);
        // Catalog includes upcoming exams; StartAsync still enforces the admission window.
        var now = DateTime.UtcNow;
        return db.Exams.Where(e => student.Any(u => e.AllowedGroup == null || e.AllowedGroup == "" || e.AllowedGroup == u.Group)
            && (e.ScheduledStartTime ?? e.CreatedAt).AddMinutes(e.DurationMinutes) > now
            && !e.Sessions.Any(s => s.StudentId == id && s.IntegrityVerdict == ExamSession.Retake)
            && (e.Sessions.Any(s => s.StudentId == id && !s.IsFinished) || e.Sessions.Count(s => s.StudentId == id) < e.MaxAttempts));
    }

    private sealed record ClientAccess(int Id, string ActiveClientId, string? EvidenceClientId, string Verdict);

    private IQueryable<ClientAccess> Clients(IQueryable<ExamSession> sessions) =>
        sessions.Select(s => new ClientAccess(s.Id, s.ActiveClientId, s.EvidenceClientId, s.IntegrityVerdict));

    private bool Valid(ClaimsPrincipal user, ClientAccess session, string? token, bool evidence)
    {
        var login = user.FindFirst("sid")?.Value;
        if (!evidence && (string.IsNullOrEmpty(login) || session.Verdict == ExamSession.Retake)) return false;
        var client = evidence ? session.EvidenceClientId : session.ActiveClientId;
        return tokens.Validate(token, UserId(user), session.Id, client, evidence, login);
    }

    public async Task<(int Id, string ClientId)?> LatestAttemptAsync(
        ClaimsPrincipal user, int examId, string? token, bool activeOnly = false)
    {
        var attempts = db.Sessions.Where(s => s.StudentId == UserId(user) && s.ExamId == examId);
        if (activeOnly) attempts = attempts.Where(s => !s.IsFinished);
        var session = await Clients(attempts.OrderByDescending(s => s.StartTime).ThenByDescending(s => s.Id))
            .FirstOrDefaultAsync();
        if (session is null || !Valid(user, session, token, false)) return null;
        return (session.Id, session.ActiveClientId);
    }

    private Task<ClientAccess?> ClientAsync(ClaimsPrincipal user, int sessionId) =>
        Clients(db.Sessions.Where(s => s.Id == sessionId && s.StudentId == UserId(user))).SingleOrDefaultAsync();

    public async Task<string?> CommandClientIdAsync(ClaimsPrincipal user, int sessionId, string? token)
    {
        var session = await ClientAsync(user, sessionId);
        return session is not null && Valid(user, session, token, false) ? session.ActiveClientId : null;
    }

    public async Task<bool> CanCommandAsync(ClaimsPrincipal user, int sessionId, string? token, bool evidence = false)
    {
        var session = await ClientAsync(user, sessionId);
        return session is not null && Valid(user, session, token, evidence);
    }

    public async Task<bool> CanReadEvidenceAsync(ClaimsPrincipal user,int sessionId,string? token) =>
        user.IsInRole(SystemRoles.Examiner) ? await CanReadAsync(user,sessionId) : await CanCommandAsync(user,sessionId,token,true);
}
