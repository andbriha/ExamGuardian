using BusinessLogicLayer.Interfaces;
using BusinessLogicLayer.Services.Sessions;
using BusinessLogicLayer.DTOs.ExamSession;
using Core.Services.Recordings;
using DataAccessLayer.Data;
using Microsoft.EntityFrameworkCore;

namespace Core.BackgroundWorkers;

public sealed class DeadlineWorker(IServiceScopeFactory scopes, ILogger<DeadlineWorker> logger) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        var nextAuthCleanup = DateTime.MinValue;
        using var timer = new PeriodicTimer(TimeSpan.FromSeconds(1));
        while (await timer.WaitForNextTickAsync(stoppingToken))
        {
            try
            {
                using var scope = scopes.CreateScope();
                var db = scope.ServiceProvider.GetRequiredService<AppDbContext>();
                var sessions = scope.ServiceProvider.GetRequiredService<IExamSessionService>();
                var cutoff = DateTime.UtcNow;
                if (cutoff >= nextAuthCleanup) {
                    await db.AuthSessions.Where(s => s.ExpiresAt < cutoff || (s.RevokedAt != null && s.RevokedAt < cutoff.AddDays(-1))).ExecuteDeleteAsync(stoppingToken);
                    await db.ConsumedAdmissions.Where(a => a.ConsumedAtUtc < cutoff.AddDays(-30)).ExecuteDeleteAsync(stoppingToken);
                    await db.AdmissionRequests.Where(r => r.ExpiresAtUtc < cutoff.AddHours(-1) || (r.ConsumedAtUtc != null && r.ConsumedAtUtc < cutoff.AddDays(-7))).ExecuteDeleteAsync(stoppingToken);
                    var env = scope.ServiceProvider.GetRequiredService<IWebHostEnvironment>();
                    var config = scope.ServiceProvider.GetRequiredService<IConfiguration>();
                    var staging = Path.Combine(SessionMediaPurge.ResolveInferenceImagesPath(env, config), "manual-checkin");
                    if (Directory.Exists(staging))
                    {
                        var staleCutoff = cutoff.AddHours(-1);
                        foreach (var file in Directory.EnumerateFiles(staging, "*.jpg"))
                        {
                            try
                            {
                                if (File.GetLastWriteTimeUtc(file) < staleCutoff)
                                    SessionMediaPurge.DeleteIfPresent(file);
                            }
                            catch (IOException) { }
                        }
                    }
                    nextAuthCleanup = cutoff.AddHours(1);
                }
                var expired = await db.Sessions.AsNoTracking().Where(s => !s.IsFinished && s.DeadlineUtc < cutoff &&
                        ((s.Status != "AwaitingReconnect" && s.Status != "ExtraTimeRequested") ||
                         s.DeadlineUtc <= cutoff.AddMinutes(-ExtraTime.WindowMinutes)) && s.ExamSnapshotJson != null)
                    .Select(s => new { s.Id, s.StudentId, s.ExamId }).Take(50).ToListAsync(stoppingToken);
                foreach (var s in expired)
                    await sessions.SubmitAsync(s.StudentId, s.ExamId, new SubmitAnswersDto { SessionId = s.Id, DeadlineSubmission = true });
            }
            catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested) { break; }
            catch (Exception ex) { logger.LogError(ex, "Deadline processing failed"); }
        }
    }
}
