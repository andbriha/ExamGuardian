using BusinessLogicLayer.DTOs.Exam;
using BusinessLogicLayer.DTOs.ExamSession;

namespace BusinessLogicLayer.Interfaces;

public interface ISessionReviewService
{
    Task<ExamSessionDto> ReviewSessionAsync(int sessionId, Guid reviewerId, string verdict, string notes, string expectedVersion);
}
