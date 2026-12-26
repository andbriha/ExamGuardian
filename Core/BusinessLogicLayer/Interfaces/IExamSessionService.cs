using System.Text.Json;
using BusinessLogicLayer.DTOs.Exam;
using BusinessLogicLayer.DTOs.ExamSession;

namespace BusinessLogicLayer.Interfaces;

public interface IExamSessionService
{
    Task<ExamSessionDto> StartSessionAsync(StartSessionDto dto);
    Task<ExamSessionDto> SubmitAsync(Guid studentId, int examId, SubmitAnswersDto dto);
    Task<ExamSessionDto> SaveAnswersAsync(Guid studentId, int sessionId, Dictionary<int, JsonElement> answers, string clientId, long? revision);
    Task<ExamSessionDto> HeartbeatAsync(Guid studentId, int sessionId, string clientId);
    Task<ExamSessionDto> TerminateAsync(int sessionId);
}
