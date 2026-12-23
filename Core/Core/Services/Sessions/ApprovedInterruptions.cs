using System.Text.Json;
using DataAccessLayer.Entities;

namespace Core.Services.Sessions;

public static class ApprovedInterruptions
{
    public record Window(double LastContact, double Resumed)
    {
        // Same three-second tolerance as the recording boundaries.
        public bool Covers(double gapStart, double gapEnd) =>
            gapStart >= LastContact - 3 && gapEnd <= Resumed + 3;
    }

    public static List<Window> Read(ExamSession attempt)
    {
        var windows = new List<Window>();
        if (attempt.IntegrityHistoryJson is null) return windows;
        using var history = JsonDocument.Parse(attempt.IntegrityHistoryJson);
        foreach (var entry in history.RootElement.EnumerateArray())
        {
            if (!entry.TryGetProperty("approvedInterruption", out var approved) || !approved.GetBoolean())
                continue;
            if (!entry.TryGetProperty("lastSeenAt", out var contact) || contact.ValueKind != JsonValueKind.String)
                continue;
            var lastContact = contact.GetDateTime();
            var resumed = entry.GetProperty("at").GetDateTime();
            if (lastContact >= attempt.StartTime && resumed > lastContact)
                windows.Add(new((lastContact - attempt.StartTime).TotalSeconds, (resumed - attempt.StartTime).TotalSeconds));
        }
        return windows;
    }

    public static bool HasUnresolvedInterruption(ExamSession attempt)
    {
        if (string.IsNullOrWhiteSpace(attempt.IntegrityHistoryJson)) return false;
        using var history = JsonDocument.Parse(attempt.IntegrityHistoryJson);
        foreach (var entry in history.RootElement.EnumerateArray())
        {
            if (entry.TryGetProperty("verdict", out var verdict) && verdict.ValueKind == JsonValueKind.String
                && verdict.GetString() == "InterruptionUnresolved")
                return true;
        }
        return false;
    }
}
