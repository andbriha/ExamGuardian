using BusinessLogicLayer.DTOs.Exam;
using BusinessLogicLayer.DTOs.ExamSession;

namespace BusinessLogicLayer.Interfaces;

public record WrittenResponse(int Id, string Prompt, string Answer, int Maximum);

public interface ISessionReviewService
{
    Task<WrittenResponse[]> WrittenResponsesAsync(int sessionId);
    Task<ExamSessionDto> GradeAsync(int sessionId, Guid reviewerId, Dictionary<int, int> awards, string expectedVersion);
    Task<ExamSessionDto> ReviewSessionAsync(int sessionId, Guid reviewerId, string verdict, string notes, string expectedVersion, bool acceptIncompleteEvidence = false);
}
