using Core.Services.Recordings;

namespace Core.BackgroundWorkers;

public sealed class RetentionWorker(IServiceScopeFactory scopes, IConfiguration config, ILogger<RetentionWorker> logger) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        var days = config.GetValue<int>("Retention:Days", 0);
        if (days < 7)
        {
            if (days > 0)
                logger.LogWarning("Automatic media retention is inactive because Retention:Days ({Days}) is below the 7-day minimum.", days);
            return;
        }

        var initialDelaySeconds = Math.Clamp(config.GetValue<int>("Retention:InitialDelaySeconds", 120), 1, 3600);
        var intervalMinutes = Math.Clamp(config.GetValue<int>("Retention:CheckIntervalMinutes", 360), 1, 1440);
        logger.LogInformation("Automatic media retention enabled ({Days} days post-review; check interval {IntervalMinutes} min).", days, intervalMinutes);

        try
        {
            await Task.Delay(TimeSpan.FromSeconds(initialDelaySeconds), stoppingToken);
        }
        catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested)
        {
            return;
        }

        using var timer = new PeriodicTimer(TimeSpan.FromMinutes(intervalMinutes));
        do
        {
            try
            {
                using var scope = scopes.CreateScope();
                var maintenance = scope.ServiceProvider.GetRequiredService<RetentionMaintenance>();
                var summary = await maintenance.RunAsync(apply: true, emitConsole: false, stoppingToken);
                if (summary.PurgedSessionIds.Count > 0)
                {
                    logger.LogInformation(
                        "Expired recordings for {Count} reviewed sessions older than {Days} days ({FreedMiB:F2} MiB freed).",
                        summary.PurgedSessionIds.Count,
                        summary.RetentionDays,
                        summary.FreedBytes / (1024.0 * 1024.0));
                }
            }
            catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested)
            {
                break;
            }
            catch (Exception ex)
            {
                logger.LogError(ex, "Scheduled media retention run failed");
            }
        }
        while (await timer.WaitForNextTickAsync(stoppingToken));
    }
}
