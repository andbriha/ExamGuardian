namespace BusinessLogicLayer.DTOs.Exam;

public class CreateQuestionDto
{
    public string Text { get; set; } = null!;
    public InteractionKey? Interaction { get; set; }
    public bool Written { get; set; }
    public int Points { get; set; } = 1;
    public string ReportCategory { get; set; } = "General";
    public int[]? CorrectIndices { get; set; }
    public byte[]? AudioWav { get; set; }
    public int? PreserveAudioQuestionId { get; set; }
    public int CorrectIndex { get; set; }
    public int OrderIndex { get; set; }
    public List<string> Options { get; set; } = new();
}
