using System.Text.Json.Serialization;
namespace BusinessLogicLayer.DTOs.ExamSession;

public class StartSessionDto
{
    public int? ExpectedPolicyVersion { get; set; }
    public Guid StudentId { get; set; }
    public bool SupportsAnswerRevisions { get; set; }
    public bool SupportsRecordingOptions { get; set; }
    public bool DeskCameraReady { get; set; }
    public int QuestionFormatVersion { get; set; }
    public int ExamId { get; set; }
    public string AdmissionToken { get; set; } = "";
    public bool? ConsentAccepted { get; set; }
    public string? ConsentPolicyVersion { get; set; }
    [JsonIgnore] public string LoginSession { get; set; } = "";
    [JsonIgnore] public string? CurrentClientId { get; set; }
    public int? ProctoringVersion { get; set; }
    [JsonIgnore] public int? AdmissionPolicyVersion { get; set; }
    [JsonIgnore] public string AdmissionId { get; set; } = "";
}
