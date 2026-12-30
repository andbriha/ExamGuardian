using BusinessLogicLayer.DTOs.Exam;

namespace BusinessLogicLayer.Interfaces;

public interface IExamService
{
    Task<ExamDto?> GetByIdAsync(int id);
    Task<IEnumerable<ExamDto>> GetAllAsync();
    Task<IEnumerable<ExamDto>> GetByCreatorAsync(Guid creatorId);
    Task<ExamDto> CreateAsync(CreateExamDto dto);
    Task<ExamAuthoringDto?> GetAuthoringAsync(int id);
    Task<ExamDto> UpdateAsync(int id, CreateExamDto dto);
    Task<ExamDto> DuplicateAsync(int id, Guid creatorId);
    Task<ExtendExamTimeResultDto> ExtendActiveSessionsAsync(int examId, Guid reviewerId, int minutes, string reason, Guid operationId, string? ip);
    Task DeleteAsync(int id);

    Task<IEnumerable<ExamDto>> GetAvailableAsync(Guid userId, bool forStudent);
    Task<ExamDto?> GetForStudentAsync(int id);

}
