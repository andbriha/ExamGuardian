using BusinessLogicLayer.DTOs.Exam;

namespace BusinessLogicLayer.Interfaces;

public interface IExamService
{
    Task<ExamDto?> GetByIdAsync(int id);
    Task<IEnumerable<ExamDto>> GetAllAsync();
    Task<IEnumerable<ExamDto>> GetByCreatorAsync(Guid creatorId);
    Task<ExamDto> CreateAsync(CreateExamDto dto);
    Task DeleteAsync(int id);

    Task<IEnumerable<ExamDto>> GetAvailableAsync(Guid userId, bool forStudent);
    Task<ExamDto?> GetForStudentAsync(int id);

}
