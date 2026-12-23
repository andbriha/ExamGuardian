using BusinessLogicLayer.DTOs.Violation;

namespace BusinessLogicLayer.Interfaces
{
    public interface IViolationAlertService
    {
        Task<ViolationAlertDto?> GetByIdAsync(int violationId);
        Task<IEnumerable<ViolationAlertDto>> GetBySessionAsync(int sessionId);
        Task<IEnumerable<ViolationAlertDto>> GetUnreviewedAsync();
        Task<IEnumerable<ViolationAlertDto>> GetUnreviewedForSessionsAsync(List<int> ids);
        Task<ViolationAlertDto> CreateAsync(CreateViolationDto dto, bool fromClient = false);
        Task ReviewAsync(int violationId, Guid reviewerId, string decision, string? notes, string expectedVersion);
    }
}