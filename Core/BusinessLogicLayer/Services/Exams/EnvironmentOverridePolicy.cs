using System.Text.Json;

namespace BusinessLogicLayer.Services.Exams;

public static class EnvironmentOverridePolicy
{
    public static readonly string[] ValidScopes = ["vm", "displays", "camera", "programs"];

    public static string[] NormalizeScopes(IEnumerable<string>? scopes)
    {
        if (scopes is null)
            throw new ArgumentException("Select at least one environment check to override.");

        var normalized = new SortedSet<string>(StringComparer.Ordinal);
        foreach (var raw in scopes)
        {
            var value = raw?.Trim().ToLowerInvariant() ?? "";
            if (!ValidScopes.Contains(value, StringComparer.Ordinal))
                throw new ArgumentException($"Unknown environment override scope: {raw}");
            normalized.Add(value);
        }

        if (normalized.Count == 0)
            throw new ArgumentException("Select at least one environment check to override.");

        return normalized.ToArray();
    }

    public static string[] ParseScopes(string? json)
    {
        if (string.IsNullOrWhiteSpace(json)) return [];
        try
        {
            var values = JsonSerializer.Deserialize<string[]>(json);
            if (values is null) return [];
            return values
                .Select(v => v?.Trim().ToLowerInvariant() ?? "")
                .Where(v => ValidScopes.Contains(v, StringComparer.Ordinal))
                .Distinct(StringComparer.Ordinal)
                .OrderBy(v => v, StringComparer.Ordinal)
                .ToArray();
        }
        catch (JsonException)
        {
            return [];
        }
    }
}
