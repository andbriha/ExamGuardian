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

    public static void Queue(int session, int index, double duration, string stream, bool paired)
    {
        if (!Enabled) return;
        Directory.CreateDirectory(Folder);
        var prefix = Prefix(session, index, stream);
        if (File.Exists(prefix + ".json") || File.Exists(prefix + ".pending")) return;
        var job = paired ? JsonSerializer.Serialize(new { duration, paired }) : duration.ToString(CultureInfo.InvariantCulture);
        File.WriteAllText(prefix + ".writing", job);
        File.Move(prefix + ".writing", prefix + ".pending", true);
    }

    public static JsonElement? Read(int session, int index, string stream)
    {
        if (!Enabled) return null;
        var path = Prefix(session, index, stream) + ".json";
        try
        {
            if (File.Exists(path))
            {
                var data = JsonSerializer.Deserialize<JsonElement>(File.ReadAllText(path));
                if (data.ValueKind == JsonValueKind.Object && data.TryGetProperty("status", out var status)
                    && status.ValueKind == JsonValueKind.String) return data;
            }
        }
        catch (Exception ex) when (ex is IOException or JsonException or UnauthorizedAccessException)
        {
            // An unreadable result requires manual review, never a clean bill of health.
        }
        return JsonSerializer.SerializeToElement(new { status = File.Exists(Path.ChangeExtension(path, ".pending"))
            ? "pending" : "unavailable", intervals = Array.Empty<object>() });
    }

}
