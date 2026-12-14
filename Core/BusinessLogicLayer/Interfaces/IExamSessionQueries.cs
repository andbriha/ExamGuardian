using BusinessLogicLayer.DTOs.Exam;
using BusinessLogicLayer.DTOs.ExamSession;

namespace BusinessLogicLayer.Interfaces;

public interface IExamSessionQueries
{
    Task<ExamDto?> GetExamForSessionAsync(Guid studentId, int examId, int sessionId, string clientId);
    Task<IEnumerable<ExamSessionDto>> GetByIdsAsync(List<int> ids);
    Task<ExamSessionDto?> GetByIdAsync(int id);
}
