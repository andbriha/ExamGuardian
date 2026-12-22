using System.Threading.RateLimiting;

namespace Core.Security;

[AttributeUsage(AttributeTargets.Method)]
public sealed class DeviceReportAttribute : Attribute { }

public sealed class DeviceReportBudget : IDisposable
{
    // A signed student id is stable across renewals and shared classroom networks.
    private readonly PartitionedRateLimiter<Guid> limiter = PartitionedRateLimiter.Create<Guid, Guid>(
        id => RateLimitPartition.GetTokenBucketLimiter(id, _ => new TokenBucketRateLimiterOptions
        {
            TokenLimit = 24, TokensPerPeriod = 2, ReplenishmentPeriod = TimeSpan.FromSeconds(1),
            AutoReplenishment = true, QueueLimit = 0
        }));

    public bool TryAcquire(Guid id)
    {
        using var lease = limiter.AttemptAcquire(id);
        return lease.IsAcquired;
    }

    public void Dispose() => limiter.Dispose();
}
