using BusinessLogicLayer.DTOs.Exam;
using DataAccessLayer.Entities;

namespace BusinessLogicLayer.Services.Exams;

public static class ExamProctoring
{
    // Only the authoring boundary maps the plan onto the existing scheduling and journal columns.
    public static void Apply(CreateExamDto dto)
    {
        if (dto.Proctoring is not { } p) return;
        if (p.Version != 1 || p.Profile is not ("Verified" or "Standard" or "Light") ||
            p.CheckIn is not ("AccountOnly" or "ManualOnly" or "VerifiedProfile") ||
            p.Identity is not ("Off" or "VerifiedProfile") ||
            p.FaceCamera is not ("Off" or "RecordOnly" or "RecordAndAnalyze") ||
            p.Microphone is not ("Off" or "RecordOnly" or "RecordAndFlagSpeech") ||
            p.DeskCamera is not ("Off" or "RecordOnly" or "RecordAndAnalyzePaper"))
            throw new ArgumentException("Unknown proctoring option or unsupported policy version.");
        if (!p.Camera && (p.Microphone != "Off" || p.Desk || !p.AccountOnly))
            throw new ArgumentException("Microphone, desk recording and identity check-in require a face camera.");
        if (p.Identity != "Off" && (!p.AnalyzeFace || p.CheckIn != "VerifiedProfile"))
            throw new ArgumentException("Periodic face matching requires verified check-in and camera analysis.");
        if (p.VerifySpeech && (p.Microphone == "Off" || p.CheckIn != "VerifiedProfile"))
            throw new ArgumentException("Spoken check-in requires a microphone and automatic identity verification.");
        if (p.ManualFallback && p.CheckIn != "VerifiedProfile")
            throw new ArgumentException("Manual fallback applies only to automatic check-in.");
        if (p.Lockdown && !p.CheckEnvironment)
            throw new ArgumentException("Keyboard restrictions require pre-exam device checks.");
        if (dto.EstimateGaze && !p.AnalyzeFace)
            throw new ArgumentException("Gaze estimation requires camera analysis.");
        if ((p.Desk || dto.EstimateGaze) && !p.RecordQuestionActivity)
            throw new ArgumentException("Desk and gaze playback require question activity. Enable the log first.");
        if (dto.AllowSpeech && p.Microphone == "RecordAndFlagSpeech")
            throw new ArgumentException("Choose record only or switch off the microphone when speech is allowed.");
        dto.RecordScreen = p.RecordScreen;
        dto.RequireDeskCamera = p.Desk;
        dto.RecordQuestionActivity = p.RecordQuestionActivity;
        dto.FlagHeadMovement &= p.AnalyzeFace;
    }
}
