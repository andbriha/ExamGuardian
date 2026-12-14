using System.Globalization;
using System.Text.Json;

namespace Core.Services.Recordings;

// Core publishes a job only after the immutable camera clip has been validated.
public static class RecordingReview
{
    public static bool Enabled => Environment.GetEnvironmentVariable("RECORDING_REVIEW") == "1";

    private static string Folder => Path.Combine(Environment.GetEnvironmentVariable("INFERENCE_IMAGES_PATH")
        ?? throw new InvalidOperationException("Missing shared image volume"), "recording-review");

    public static void Queue(int session, int index, double duration)
    {
        if (!Enabled) return;
        Directory.CreateDirectory(Folder);
        var prefix = Path.Combine(Folder, $"{session}-{index}");
        if (File.Exists(prefix + ".json") || File.Exists(prefix + ".pending")) return;
        File.WriteAllText(prefix + ".writing", duration.ToString(CultureInfo.InvariantCulture));
        File.Move(prefix + ".writing", prefix + ".pending", true);
    }

    public static JsonElement? Read(int session, int index)
    {
        if (!Enabled) return null;
        var path = Path.Combine(Folder, $"{session}-{index}.json");
        if (File.Exists(path)) return JsonSerializer.Deserialize<JsonElement>(File.ReadAllText(path));
        return JsonSerializer.SerializeToElement(new { status = File.Exists(Path.ChangeExtension(path, ".pending"))
            ? "pending" : "unavailable", intervals = Array.Empty<object>() });
    }

    public static (bool Pending, List<int> Flagged) Summarize(int session, string? manifest)
    {
        var count = JsonSerializer.Deserialize<Dictionary<string, int>>(manifest ?? "{}")?.GetValueOrDefault("camera") ?? 0;
        var flagged = new List<int>();
        for (int index = 1; index <= count; index++)
        {
            var status = Read(session, index)?.GetProperty("status").GetString();
            if (status == "pending") return (true, flagged);
            if (status != "clear") flagged.Add(index);
        }
        return (false, flagged);
    }
}
