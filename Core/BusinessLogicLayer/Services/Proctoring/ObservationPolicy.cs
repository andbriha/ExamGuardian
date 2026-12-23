using System.Text.Json;

namespace BusinessLogicLayer.Services.Proctoring;

public static class ObservationPolicy
{
    public static readonly string[] ContextualTypes =
    [
        "looking_away_left", "looking_away_right", "looking_down", "looking_away",
        "camera_off_center", "app_switched", "environment_restored", "recording_resumed",
        "spoofed_process", "background_noise"
    ];

    public static bool IsCleared(string decision) => decision is "Dismissed" or "NoViolation";
    public static bool ValidDecision(string decision) => decision is "Confirmed" or "Dismissed" or "NoViolation" or "InsufficientEvidence";
    public static bool RequiresDecision(string type) => !ContextualTypes.Contains(type);
    public static bool BlocksAcceptance(string type, string decision) =>
        decision == "Confirmed" || (RequiresDecision(type) && !IsCleared(decision));
    public static string Priority(string type) => type switch
    {
        "identity_uncertain" or "analysis_unavailable" or "device_report_limit" or "remote_session" => "Intervention",
        "cell_phone" or "book" or "laptop" or "multiple_faces" or "extra_person" or "face_missing" or "prohibited_app" or "voice_activity" or "recording_gap"
            or "virtual_machine" or "vm_detected" or "vm_runtime" or "virtual_camera" or "multiple_monitors" or "environment_unavailable" => "Warning",
        _ => "Observation"
    };
    public static int EpisodeRevision(string? metadata)
    {
        try {
            using var document = JsonDocument.Parse(metadata ?? "{}");
            return document.RootElement.ValueKind == JsonValueKind.Object && document.RootElement.TryGetProperty("episode", out var episode) &&
                   episode.ValueKind == JsonValueKind.Object && episode.TryGetProperty("revision", out var revision) &&
                   revision.ValueKind == JsonValueKind.Number && revision.TryGetInt32(out var value) ? Math.Max(0, value) : 0;
        } catch (JsonException) { return 0; }
    }

    public static bool HasNewEpisodeEvidence(string? existingMetadata, string? incomingMetadata)
    {
        static (bool HasLast, double Last, bool HasSamples, int Samples) ParseEpisode(string? metadata)
        {
            try
            {
                using var doc = JsonDocument.Parse(metadata ?? "{}");
                if (doc.RootElement.ValueKind != JsonValueKind.Object ||
                    !doc.RootElement.TryGetProperty("episode", out var ep) ||
                    ep.ValueKind != JsonValueKind.Object)
                    return (false, 0, false, 0);
                var hasLast = ep.TryGetProperty("last_observed", out var lastEl) &&
                    lastEl.ValueKind == JsonValueKind.Number && lastEl.TryGetDouble(out var lastVal) && double.IsFinite(lastVal);
                var hasSamples = ep.TryGetProperty("samples", out var samplesEl) &&
                    samplesEl.ValueKind == JsonValueKind.Number && samplesEl.TryGetInt32(out var samplesVal);
                return (hasLast, hasLast ? ep.GetProperty("last_observed").GetDouble() : 0,
                        hasSamples, hasSamples ? ep.GetProperty("samples").GetInt32() : 0);
            }
            catch (JsonException) { return (false, 0, false, 0); }
        }

        var oldEp = ParseEpisode(existingMetadata);
        var newEp = ParseEpisode(incomingMetadata);
        if ((oldEp.HasLast && newEp.HasLast) || (oldEp.HasSamples && newEp.HasSamples))
            return (oldEp.HasLast && newEp.HasLast && newEp.Last > oldEp.Last) ||
                   (oldEp.HasSamples && newEp.HasSamples && newEp.Samples > oldEp.Samples);
        return EpisodeRevision(incomingMetadata) > EpisodeRevision(existingMetadata);
    }
}
