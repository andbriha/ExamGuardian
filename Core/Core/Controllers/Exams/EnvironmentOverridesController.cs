using System.Text.Json;
using BusinessLogicLayer.Constants;
using BusinessLogicLayer.Services.Exams;
using Core.Security;
using DataAccessLayer.Data;
using DataAccessLayer.Entities;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace Core.Controllers.Exams;

[ApiController, Route("api/Exams/{examId:int}/environment-overrides"), Authorize(Roles = SystemRoles.Examiner)]
public sealed class EnvironmentOverridesController(AppDbContext db, SessionAccess access, RosterAccess roster) : ControllerBase
{
    public sealed record GrantRequest(Guid StudentId, string[] Scopes, string Reason);

    [HttpGet]
    public async Task<IActionResult> List(int examId, CancellationToken ct)
    {
        if (!await access.OwnsExamAsync(User, examId)) return NotFound();
        var examinerId = SessionAccess.UserId(User);
        var exam = await db.Exams.AsNoTracking()
            .Where(e => e.Id == examId)
            .Select(e => new { e.AllowedGroup })
            .SingleAsync(ct);
        var grants = await roster.Groups(examinerId);

        var rawOverrides = await db.EnvironmentOverrides.AsNoTracking()
            .Where(o => o.ExamId == examId && o.RevokedAt == null)
            .OrderByDescending(o => o.GrantedAt).ThenByDescending(o => o.Id)
            .Select(o => new
            {
                o.Id, o.ExamId, o.StudentId,
                StudentName = o.Student.FullName,
                StudentLogin = o.Student.Login,
                o.GrantedBy, o.GrantedAt, o.Reason, o.ControlsJson
            })
            .ToListAsync(ct);

        var overrides = rawOverrides.Select(o => new
        {
            o.Id, o.ExamId, o.StudentId, o.StudentName, o.StudentLogin,
            o.GrantedBy, o.GrantedAt, o.Reason,
            scopes = EnvironmentOverridePolicy.ParseScopes(o.ControlsJson)
        });

        var studentsQuery = db.Users.AsNoTracking().Where(u => u.Role == SystemRoles.Student && u.AnonymizedAt == null);
        if (!string.IsNullOrWhiteSpace(exam.AllowedGroup))
            studentsQuery = studentsQuery.Where(u => u.Group == exam.AllowedGroup);
        if (grants != null)
            studentsQuery = studentsQuery.Where(u => grants.Contains(u.Group ?? ""));

        var students = await studentsQuery
            .OrderBy(u => u.FullName).ThenBy(u => u.Id)
            .Select(u => new { u.Id, u.FullName, u.Login, u.Group })
            .ToListAsync(ct);

        Response.Headers.CacheControl = "no-store";
        return Ok(new { overrides, students });
    }

    [HttpPost]
    public async Task<IActionResult> Grant(int examId, [FromBody] GrantRequest request, CancellationToken ct)
    {
        if (!await access.OwnsExamAsync(User, examId)) return NotFound();
        var reason = request.Reason?.Trim() ?? "";
        if (request.StudentId == Guid.Empty || string.IsNullOrWhiteSpace(reason) || reason.Length > 1000)
            return BadRequest(new { message = "Select a student and provide a reason (up to 1000 characters)." });

        string[] scopes;
        try { scopes = EnvironmentOverridePolicy.NormalizeScopes(request.Scopes); }
        catch (ArgumentException ex) { return BadRequest(new { message = ex.Message }); }

        var examinerId = SessionAccess.UserId(User);
        var exam = await db.Exams.AsNoTracking()
            .Where(e => e.Id == examId)
            .Select(e => new { e.AllowedGroup })
            .SingleAsync(ct);
        if (!await roster.CanSelectStudents(examinerId, exam.AllowedGroup, [request.StudentId]))
            return BadRequest(new { message = "Select a student from the permitted exam roster." });

        await using var tx = await db.Database.BeginTransactionAsync(ct);
        var lockName = $"attempt:{request.StudentId}:{examId}";
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(2,hashtext({lockName}))", ct);

        var now = DateTime.UtcNow;
        var existing = await db.EnvironmentOverrides
            .Where(o => o.ExamId == examId && o.StudentId == request.StudentId && o.RevokedAt == null)
            .ToListAsync(ct);
        foreach (var old in existing)
        {
            old.RevokedAt = now;
            old.RevokedBy = examinerId;
        }

        var entry = new EnvironmentOverride
        {
            ExamId = examId,
            StudentId = request.StudentId,
            GrantedBy = examinerId,
            GrantedAt = now,
            Reason = reason,
            ControlsJson = JsonSerializer.Serialize(scopes)
        };
        db.EnvironmentOverrides.Add(entry);

        var activeSession = await db.Sessions
            .Where(s => s.ExamId == examId && s.StudentId == request.StudentId && !s.IsFinished)
            .FirstOrDefaultAsync(ct);
        if (activeSession is not null)
        {
            await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{activeSession.Id})", ct);
            var history = JsonSerializer.Deserialize<List<object>>(activeSession.IntegrityHistoryJson ?? "[]") ?? [];
            history.Add(new { verdict = "EnvironmentOverrideGranted", at = now, reviewerId = examinerId, scopes, notes = reason });
            activeSession.IntegrityHistoryJson = JsonSerializer.Serialize(history);
            activeSession.EvidenceRevision++;
        }

        await db.SaveChangesAsync(ct);
        await tx.CommitAsync(ct);

        var student = await db.Users.AsNoTracking()
            .Where(u => u.Id == request.StudentId)
            .Select(u => new { u.FullName, u.Login })
            .SingleAsync(ct);

        return Ok(new
        {
            entry.Id, entry.ExamId, entry.StudentId,
            studentName = student.FullName, studentLogin = student.Login,
            entry.GrantedBy, entry.GrantedAt, entry.Reason, scopes
        });
    }

    [HttpDelete("{studentId:guid}")]
    public async Task<IActionResult> Revoke(int examId, Guid studentId, CancellationToken ct)
    {
        if (!await access.OwnsExamAsync(User, examId)) return NotFound();
        var examinerId = SessionAccess.UserId(User);

        await using var tx = await db.Database.BeginTransactionAsync(ct);
        var lockName = $"attempt:{studentId}:{examId}";
        await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(2,hashtext({lockName}))", ct);

        var now = DateTime.UtcNow;
        var active = await db.EnvironmentOverrides
            .Where(o => o.ExamId == examId && o.StudentId == studentId && o.RevokedAt == null)
            .ToListAsync(ct);
        foreach (var item in active)
        {
            item.RevokedAt = now;
            item.RevokedBy = examinerId;
        }

        if (active.Count > 0)
        {
            var activeSession = await db.Sessions
                .Where(s => s.ExamId == examId && s.StudentId == studentId && !s.IsFinished)
                .FirstOrDefaultAsync(ct);
            if (activeSession is not null)
            {
                await db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{activeSession.Id})", ct);
                var history = JsonSerializer.Deserialize<List<object>>(activeSession.IntegrityHistoryJson ?? "[]") ?? [];
                history.Add(new { verdict = "EnvironmentOverrideRevoked", at = now, reviewerId = examinerId, notes = "Environment override revoked." });
                activeSession.IntegrityHistoryJson = JsonSerializer.Serialize(history);
                activeSession.EvidenceRevision++;
            }
            await db.SaveChangesAsync(ct);
        }

        await tx.CommitAsync(ct);
        return NoContent();
    }
}
