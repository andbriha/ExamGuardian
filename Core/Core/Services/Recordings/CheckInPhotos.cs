using BusinessLogicLayer.Services.Sessions;
using DataAccessLayer.Data;
using DataAccessLayer.Entities;
using Microsoft.EntityFrameworkCore;

namespace Core.Services.Recordings;

public sealed class CheckInPhotos(IWebHostEnvironment env, IConfiguration config)
{
    private readonly string root = SessionMediaPurge.ResolveInferenceImagesPath(env, config, createFallback: true);
    public string Prompt(int id) => Path.Combine(root, "manual-checkin", $"{id}.jpg");
    public string Face(int id) => Path.Combine(root, "manual-checkin", $"{id}_face.jpg");
    public string Profile(Guid student) => Path.Combine(root, $"{student}.jpg");
    public string Reference(string key) => Path.Combine(root, "references", $"{key}.jpg");

    public static async Task WriteAsync(string path, byte[] bytes, CancellationToken ct)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var tmp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            await File.WriteAllBytesAsync(tmp, bytes, ct);
            File.Move(tmp, path, true);
        }
        finally { File.Delete(tmp); }
    }

    public void Remove(AdmissionRequest row, bool reference = true)
    {
        SessionMediaPurge.DeleteIfPresent(Prompt(row.Id));
        SessionMediaPurge.DeleteIfPresent(Face(row.Id));
        if (reference && row.AdmissionId is { } key && key.StartsWith("manual_") && Path.GetFileName(key) == key)
            SessionMediaPurge.DeleteIfPresent(Reference(key));
    }

    public async Task CleanupAsync(AppDbContext db, DateTime now, CancellationToken ct)
    {
        var referenceGraceCutoff = now.AddMinutes(-2);
        var due = await db.AdmissionRequests.AsNoTracking()
            .Where(r => r.ExpiresAtUtc <= now ||
                        r.ExamPolicyVersion != r.Exam.PolicyVersion || r.Student.AnonymizedAt != null)
            .Where(r => r.AdmissionId == null || !db.Sessions.Any(s =>
                s.AdmissionId == r.AdmissionId && (!s.IsFinished || s.EndTime == null || s.EndTime > referenceGraceCutoff)))
            .OrderBy(r => r.Id).Take(100).ToListAsync(ct);
        foreach (var item in due)
        {
            await using var tx = await db.Database.BeginTransactionAsync(ct);
            await CheckInAccess.LockAsync(db, item.ExamId, item.StudentId);
            var row = await db.AdmissionRequests.SingleOrDefaultAsync(r => r.Id == item.Id &&
                (r.ExpiresAtUtc <= now ||
                 r.ExamPolicyVersion != r.Exam.PolicyVersion || r.Student.AnonymizedAt != null), ct);
            if (row == null || (row.AdmissionId != null && await db.Sessions.AnyAsync(
                    s => s.AdmissionId == row.AdmissionId && (!s.IsFinished || s.EndTime == null || s.EndTime > referenceGraceCutoff), ct))) continue;
            Remove(row);
            db.AdmissionRequests.Remove(row);
            await db.SaveChangesAsync(ct);
            await tx.CommitAsync(ct);
        }

        // Reconcile abandoned writes and cascading deletes. Never touch automatic AI references.
        foreach (var folder in new[] { "manual-checkin", "references" })
        {
            var dir = Path.Combine(root, folder);
            if (!Directory.Exists(dir)) continue;
            var refs = folder == "references";
            foreach (var path in Directory.EnumerateFiles(dir, refs ? "manual_*" : "*"))
            {
                if (File.GetLastWriteTimeUtc(path) > now.AddMinutes(-10)) continue;
                var key = Path.GetFileNameWithoutExtension(path);
                if (path.EndsWith(".jpg") && (refs
                    ? await db.AdmissionRequests.AnyAsync(r => r.AdmissionId == key, ct)
                      || await db.Sessions.AnyAsync(s => s.AdmissionId == key && (!s.IsFinished || s.EndTime == null || s.EndTime > referenceGraceCutoff), ct)
                    : int.TryParse(key.Split('_')[0], out var id) && await db.AdmissionRequests.AnyAsync(r => r.Id == id, ct)))
                    continue;
                if (path.EndsWith(".tmp") || path.EndsWith(".jpg")) SessionMediaPurge.DeleteIfPresent(path);
            }
        }
    }
}
