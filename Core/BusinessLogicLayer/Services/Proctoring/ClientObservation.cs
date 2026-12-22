using System.Text.Json;
using BusinessLogicLayer.DTOs.Violation;

namespace BusinessLogicLayer.Services.Proctoring;

public static class ClientObservation
{
    // Only these types originate in the desktop client. AI episode revisions
    // and evidence references are reserved for the internal ingestion route.
    public static readonly string[] Types = [
        "app_switched", "prohibited_app", "spoofed_process", "virtual_machine",
        "virtual_camera", "multiple_monitors", "remote_session", "environment_unavailable",
        "environment_restored", "vm_runtime", "recording_gap", "recording_resumed"
    ];
    public const string Overflow = "device_report_limit";
    public const int MaxPerAttempt = 120;

    public static bool IsClientType(string violationType) =>
        Types.Contains(violationType) || violationType == Overflow;

    public static void Normalize(CreateViolationDto dto)
    {
        if (dto.EventId == Guid.Empty || !Types.Contains(dto.ViolationType))
            throw new ArgumentException("Invalid device report.");
        dto.EvidenceUrl = null;
        dto.Confidence = 0;
        string? details = null;
        if (!string.IsNullOrEmpty(dto.Metadata))
        {
            try
            {
                using var json = JsonDocument.Parse(dto.Metadata);
                var root = json.RootElement;
                if (root.ValueKind != JsonValueKind.Object || root.TryGetProperty("episode", out _))
                    throw new ArgumentException("Invalid device metadata.");
                if (dto.ViolationType == "prohibited_app" && root.TryGetProperty("details", out var value)
                    && value.ValueKind == JsonValueKind.String && value.GetString() is { Length: > 0 and <= 80 } name
                    && name.All(c => char.IsAsciiLetterOrDigit(c) || " .-_()".Contains(c)))
                    details = name;
                else if (dto.ViolationType is "recording_gap" or "recording_resumed" && root.TryGetProperty("details", out var recValue)
                    && recValue.ValueKind == JsonValueKind.String && recValue.GetString() is { Length: > 0 and <= 120 } recDetails
                    && recDetails.All(c => char.IsAsciiLetterOrDigit(c) || " .,-_:()".Contains(c)))
                    details = recDetails;
            }
            catch (JsonException) { throw new ArgumentException("Invalid device metadata."); }
        }
        dto.Metadata = JsonSerializer.Serialize(new { source = "client", details });
    }
}
