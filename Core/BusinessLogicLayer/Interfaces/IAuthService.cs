using BusinessLogicLayer.Common;
using BusinessLogicLayer.DTOs.Auth;

namespace BusinessLogicLayer.Interfaces;

public interface IAuthService
{
    Task RevokeAsync(string? refreshToken, Guid? sessionId);
    Task<Result<AuthResponseDto>> LoginAsync(LoginRequestDto request, string? clientIp = null);
    Task<Result<AuthResponseDto>> RefreshTokenAsync(string currentRefreshToken);
}