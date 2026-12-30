using BusinessLogicLayer.Constants;
using DataAccessLayer.Data;
using DataAccessLayer.Entities;

namespace BusinessLogicLayer.Services.Exams;

/// <summary>Entry is half-open. Once started, an attempt owns its deadline.</summary>
public readonly record struct ExamSchedule(DateTime Start, int DurationMinutes, int EntryWindowMinutes)
{
    public static ExamSchedule For(Exam exam) =>
        new(exam.ScheduledStartTime ?? exam.CreatedAt, exam.DurationMinutes, exam.EntryWindowMinutes);

    public DateTime EntryClosesUtc => Start.AddMinutes(EntryWindowMinutes == 0 ? DurationMinutes : EntryWindowMinutes);
    public DateTime LatestScheduledEndUtc => Start.AddMinutes(EntryWindowMinutes + DurationMinutes);
    public bool AllowsStart(DateTime now) => now >= Start && now < EntryClosesUtc;
    public DateTime DeadlineFor(DateTime startedAt) =>
        (EntryWindowMinutes == 0 ? Start : startedAt).AddMinutes(DurationMinutes);
}

public static class ExamAvailability
{
    // Keep this predicate translatable to SQL for both the catalog and the AI lobby.
    public static IQueryable<Exam> ForStudent(AppDbContext db, Guid id, DateTime now)
    {
        var student = db.Users.Where(u => u.Id == id && u.Role == SystemRoles.Student && u.AnonymizedAt == null);
        return db.Exams.Where(e => !e.IsDraft && student.Any(u => e.AllowedGroup == null || e.AllowedGroup == "" || e.AllowedGroup == u.Group)
            && !e.Sessions.Any(s => s.StudentId == id && s.IntegrityVerdict == ExamSession.Retake)
            && (e.Sessions.Any(s => s.StudentId == id && !s.IsFinished && s.DeadlineUtc > now)
                || ((e.ScheduledStartTime ?? e.CreatedAt).AddMinutes(
                        e.EntryWindowMinutes == 0 ? e.DurationMinutes : e.EntryWindowMinutes) > now
                    && e.Sessions.Count(s => s.StudentId == id) < e.MaxAttempts)));
    }
}
