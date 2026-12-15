namespace DataAccessLayer.Entities;

// Load the media separately from the exam catalog and grading snapshot.
public sealed class QuestionAudio
{
    public int QuestionId { get; set; }
    public byte[] Content { get; set; } = [];
}
