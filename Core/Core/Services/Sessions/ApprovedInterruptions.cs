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

    public static List<Window> Read(ExamSession attempt) => Read(attempt.StartTime, attempt.IntegrityHistoryJson);

    private static List<Window> Read(DateTime start, string? json)
    {
        var windows = new List<Window>();
        if (string.IsNullOrWhiteSpace(json)) return windows;
        using var history = JsonDocument.Parse(json);
        foreach (var entry in history.RootElement.EnumerateArray())
        {
            if (!entry.TryGetProperty("approvedInterruption", out var approved) || !approved.GetBoolean())
                continue;
            if (!entry.TryGetProperty("lastSeenAt", out var contact) || contact.ValueKind != JsonValueKind.String)
                continue;
            var lastContact = contact.GetDateTime();
            var resumed = entry.GetProperty("at").GetDateTime();
            if (lastContact >= start && resumed > lastContact)
                windows.Add(new((lastContact - start).TotalSeconds, (resumed - start).TotalSeconds));
        }
        return windows;
    }

    public static bool RequiresReview(DateTime start, string? json)
    {
        if (string.IsNullOrWhiteSpace(json)) return false;
        if (Read(start, json).Count > 0) return true;
        using var history = JsonDocument.Parse(json);
        foreach (var entry in history.RootElement.EnumerateArray())
        {
            if (entry.TryGetProperty("verdict", out var verdict) && verdict.ValueKind == JsonValueKind.String
                && verdict.GetString() == "InterruptionUnresolved")
                return true;
        }
        return false;
    }
}
