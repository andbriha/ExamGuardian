using System.Security.Claims;
using Core.Security;
using DataAccessLayer.Data;
using DataAccessLayer.Entities;
using Microsoft.EntityFrameworkCore;

namespace Core.Services.Privacy;

public sealed class DataAccessAuditService(AppDbContext db)
{
    private static string? Truncate(string? value, int maxLength)
    {
        if (string.IsNullOrWhiteSpace(value)) return null;
        var trimmed = value.Trim();
        return trimmed.Length <= maxLength ? trimmed : trimmed[..maxLength];
    }

    public async Task RecordAsync(
        ClaimsPrincipal actor,
        string action,
        Guid? subjectStudentId = null,
        int? sessionId = null,
        string? resource = null,
        string? ipAddress = null,
        bool saveChanges = true,
        CancellationToken ct = default)
    {
        var role = actor.FindFirst(ClaimTypes.Role)?.Value ?? "Unknown";
        var entry = new DataAccessLog
        {
            OccurredAtUtc = DateTime.UtcNow,
            ActorUserId = SessionAccess.UserId(actor),
            ActorRole = Truncate(role, 50) ?? "Unknown",
            SubjectStudentId = subjectStudentId,
            SessionId = sessionId,
            Action = Truncate(action, 64) ?? "Unknown",
            Resource = Truncate(resource, 256),
            IpAddress = Truncate(ipAddress, 64),
        };
        db.DataAccessLogs.Add(entry);
        if (saveChanges)
            await db.SaveChangesAsync(ct);
    }

    public async Task<List<DataAccessLog>> QueryAsync(
        Guid? studentId = null,
        int? sessionId = null,
        int limit = 100,
        CancellationToken ct = default)
    {
        limit = Math.Clamp(limit, 1, 500);
        IQueryable<DataAccessLog> query = db.DataAccessLogs.AsNoTracking();
        if (studentId is Guid sid) query = query.Where(x => x.SubjectStudentId == sid);
        if (sessionId is int sessId) query = query.Where(x => x.SessionId == sessId);
        return await query
            .OrderByDescending(x => x.OccurredAtUtc)
            .ThenByDescending(x => x.Id)
            .Take(limit)
            .ToListAsync(ct);
    }
}
