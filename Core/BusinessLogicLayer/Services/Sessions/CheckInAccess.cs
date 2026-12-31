using DataAccessLayer.Data;
using DataAccessLayer.Entities;
using Microsoft.EntityFrameworkCore;

namespace BusinessLogicLayer.Services.Sessions;

public sealed class ExamUpdatedException(int version) : InvalidOperationException("Exam updated. Review the new rules and consent again.")
{
    public int Version => version;
}

public static class CheckInAccess
{
    // A later automatic re-entry must not hide an earlier manual decision in reports.
    public static string? MethodForReport(string? admission, string[] previous)
    {
        if (admission?.StartsWith("account_", StringComparison.Ordinal) == true) return "AccountOnly";
        if (admission?.StartsWith("dev_", StringComparison.Ordinal) == true) return "Development";
        if (admission?.StartsWith("manual_", StringComparison.Ordinal) == true ||
            previous.Any(id => id.StartsWith("manual_", StringComparison.Ordinal))) return "ManualExaminerReview";
        return string.IsNullOrWhiteSpace(admission) ? null : "Automatic";
    }

    public static async Task LockAsync(AppDbContext db, int examId, Guid studentId)
    {
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock_shared(3,{examId})");
        var privacy = $"privacy:{studentId:N}";
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock_shared(2,hashtext({privacy}))");
        var key = $"attempt:{studentId}:{examId}";
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(2,hashtext({key}))");
    }

    public static Task<bool> IsCurrentAsync(AppDbContext db, AdmissionRequest request, Guid owner, DateTime now)
    {
        if (!Guid.TryParse(request.AuthSessionId, out var sid)) return Task.FromResult(false);
        return db.AuthSessions.AnyAsync(s => s.Id == sid && s.UserId == request.StudentId &&
            s.RevokedAt == null && s.ExpiresAt > now && s.User.Role == "Student" && s.User.AnonymizedAt == null &&
            db.Users.Any(u => u.Id == owner && u.Role == "Examiner" && u.AnonymizedAt == null &&
                (u.CanManageRoster || db.ExaminerGroupGrants.Any(g => g.ExaminerId == owner && g.Group == (s.User.Group ?? "")))));
    }
}
