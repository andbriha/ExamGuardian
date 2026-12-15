using System.Globalization;
using System.Text.Json;

namespace Core.Services.Recordings;

// Core publishes a job only after the immutable camera clip has been validated.
public static class RecordingReview
{
    public static bool Enabled => Environment.GetEnvironmentVariable("RECORDING_REVIEW") == "1";

    private static string Folder => Path.Combine(Environment.GetEnvironmentVariable("INFERENCE_IMAGES_PATH")
        ?? throw new InvalidOperationException("Missing shared image volume"), "recording-review");

    private static string Prefix(int session, int index, string stream) =>
        Path.Combine(Folder, stream == "desk" ? $"{session}-desk-{index}" : $"{session}-{index}");

    public static void Queue(int session, int index, double duration, string stream)
    {
        if (!Enabled) return;
        Directory.CreateDirectory(Folder);
        var prefix = Prefix(session, index, stream);
        if (File.Exists(prefix + ".json") || File.Exists(prefix + ".pending")) return;
        File.WriteAllText(prefix + ".writing", duration.ToString(CultureInfo.InvariantCulture));
        File.Move(prefix + ".writing", prefix + ".pending", true);
    }

    public static JsonElement? Read(int session, int index, string stream)
    {
        if (!Enabled) return null;
        var path = Prefix(session, index, stream) + ".json";
        if (File.Exists(path)) return JsonSerializer.Deserialize<JsonElement>(File.ReadAllText(path));
        return JsonSerializer.SerializeToElement(new { status = File.Exists(Path.ChangeExtension(path, ".pending"))
            ? "pending" : "unavailable", intervals = Array.Empty<object>() });
    }

    public static (bool Pending, List<string> Flagged) Summarize(int session, string? manifest)
    {
        var counts = JsonSerializer.Deserialize<Dictionary<string, int>>(manifest ?? "{}") ?? [];
        var flagged = new List<string>();
        foreach (var stream in new[] { "camera", "desk" })
        {
            for (var index = 1; index <= counts.GetValueOrDefault(stream); index++)
            {
                var status = Read(session, index, stream)?.GetProperty("status").GetString();
                if (status == "pending") return (true, flagged);
                if (status != "clear") flagged.Add($"{stream} {index}");
            }
        }
        return (false, flagged);
    }
}
