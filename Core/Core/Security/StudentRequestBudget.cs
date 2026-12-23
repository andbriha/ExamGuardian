using System.Threading.RateLimiting;
using Microsoft.Extensions.Configuration;

namespace Core.Security;

public sealed class StudentRequestBudget : IDisposable
{
    private readonly PartitionedRateLimiter<Guid> concurrency;
    private readonly PartitionedRateLimiter<Guid> rate;

    public StudentRequestBudget(IConfiguration configuration)
    {
        var maxConcurrent = Math.Clamp(configuration.GetValue<int?>("Security:MaxConcurrentRequestsPerStudent") ?? 6, 1, 32);
        var burst = Math.Clamp(configuration.GetValue<int?>("Security:StudentBurstLimit") ?? 60, 10, 500);
        var perSecond = Math.Clamp(configuration.GetValue<int?>("Security:StudentRequestsPerSecond") ?? 15, 2, 200);

        concurrency = PartitionedRateLimiter.Create<Guid, Guid>(
            id => RateLimitPartition.GetConcurrencyLimiter(id, _ => new ConcurrencyLimiterOptions
            {
                PermitLimit = maxConcurrent,
                QueueLimit = 0
            }));

        rate = PartitionedRateLimiter.Create<Guid, Guid>(
            id => RateLimitPartition.GetTokenBucketLimiter(id, _ => new TokenBucketRateLimiterOptions
            {
                TokenLimit = burst,
                TokensPerPeriod = perSecond,
                ReplenishmentPeriod = TimeSpan.FromSeconds(1),
                AutoReplenishment = true,
                QueueLimit = 0
            }));
    }

    public RateLimitLease? TryAcquire(Guid studentId)
    {
        var concurrencyLease = concurrency.AttemptAcquire(studentId);
        if (!concurrencyLease.IsAcquired)
        {
            concurrencyLease.Dispose();
            return null;
        }
        using var rateLease = rate.AttemptAcquire(studentId);
        if (!rateLease.IsAcquired)
        {
            concurrencyLease.Dispose();
            return null;
        }
        return concurrencyLease;
    }

    public void Dispose()
    {
        concurrency.Dispose();
        rate.Dispose();
    }
}
