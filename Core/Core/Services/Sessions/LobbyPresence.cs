using Microsoft.Extensions.Caching.Memory;

namespace Core.Services.Sessions;

// Display only. No cached presence entry can authorize an attempt.
public sealed class LobbyPresence : IDisposable
{
    private readonly MemoryCache cache = new(new MemoryCacheOptions { SizeLimit = 10000 });

    public void Observe(int examId, Guid studentId, DateTime start)
    {
        var expiry = DateTime.UtcNow.AddSeconds(25);
        cache.Set((examId, studentId), true, new MemoryCacheEntryOptions
        {
            Size = 1, AbsoluteExpiration = expiry < start ? expiry : start
        });
    }

    public Guid[] Students(int examId) => cache.Keys.OfType<(int Exam, Guid Student)>()
        .Where(key => key.Exam == examId && cache.TryGetValue(key, out _))
        .Select(key => key.Student).ToArray();

    public void Dispose() => cache.Dispose();
}
