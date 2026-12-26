using BusinessLogicLayer.Common;
using BusinessLogicLayer.DTOs.Auth;
using BusinessLogicLayer.Interfaces;
using BusinessLogicLayer.Security;
using DataAccessLayer.Data;
using DataAccessLayer.Entities;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Configuration;
using Microsoft.IdentityModel.Tokens;
using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using System.Security.Cryptography;
using System.Text;

namespace BusinessLogicLayer.Services.Authentication;
public class AuthService(AppDbContext db, IConfiguration config, AccessTokenKeys keys) : IAuthService {
    private static readonly System.Collections.Concurrent.ConcurrentDictionary<string, (DateTime Start, int Count)> attempts = new();
    private static readonly System.Collections.Concurrent.ConcurrentDictionary<string, (DateTime Start, int Count)> globalLoginAttempts = new();
    private static readonly object attemptLock = new();
    private static readonly string DummyPasswordHash = BCrypt.Net.BCrypt.HashPassword("examguardian-timing-equalizer-dummy-2026");
    private const int MaxFailuresPerLoginIp = 10;
    private const int MaxFailuresPerLoginGlobal = 60;
    private const int MaxTrackedKeys = 10000;
    private static readonly TimeSpan LockoutWindow = TimeSpan.FromMinutes(5);

    private static string LoginKey(string login) => Hash(login.Trim().ToUpperInvariant());
    private static string LoginIpKey(string login, string? clientIp) =>
        Hash($"{login.Trim().ToUpperInvariant()}|{(clientIp ?? "unknown").Trim()}");

    private static void PruneExpired(System.Collections.Concurrent.ConcurrentDictionary<string, (DateTime Start, int Count)> map, DateTime now)
    {
        foreach (var item in map.Where(x => now - x.Value.Start > LockoutWindow).ToArray())
            map.TryRemove(item.Key, out _);
    }

    private static void EvictOldestIfFull(System.Collections.Concurrent.ConcurrentDictionary<string, (DateTime Start, int Count)> map)
    {
        if (map.Count < MaxTrackedKeys) return;
        foreach (var item in map.OrderBy(x => x.Value.Start).Take(MaxTrackedKeys / 10).ToArray())
            map.TryRemove(item.Key, out _);
    }

    private static bool IsIpLocked(string login, string? clientIp)
    {
        var now = DateTime.UtcNow;
        lock (attemptLock)
        {
            PruneExpired(attempts, now);
            var ipKey = LoginIpKey(login, clientIp);
            return attempts.TryGetValue(ipKey, out var ipState) && ipState.Count >= MaxFailuresPerLoginIp;
        }
    }

    private static bool IsGloballyLocked(string login)
    {
        var now = DateTime.UtcNow;
        lock (attemptLock)
        {
            PruneExpired(globalLoginAttempts, now);
            var loginKey = LoginKey(login);
            return globalLoginAttempts.TryGetValue(loginKey, out var globalState) && globalState.Count >= MaxFailuresPerLoginGlobal;
        }
    }

    private static void RecordFailure(string login, string? clientIp, bool recordGlobal = true)
    {
        var now = DateTime.UtcNow;
        lock (attemptLock)
        {
            PruneExpired(attempts, now);
            PruneExpired(globalLoginAttempts, now);
            var ipKey = LoginIpKey(login, clientIp);
            if (attempts.TryGetValue(ipKey, out var ipState))
                attempts[ipKey] = (ipState.Start, ipState.Count + 1);
            else
            {
                EvictOldestIfFull(attempts);
                attempts[ipKey] = (now, 1);
            }

            if (recordGlobal)
            {
                var loginKey = LoginKey(login);
                if (globalLoginAttempts.TryGetValue(loginKey, out var globalState))
                    globalLoginAttempts[loginKey] = (globalState.Start, globalState.Count + 1);
                else
                {
                    EvictOldestIfFull(globalLoginAttempts);
                    globalLoginAttempts[loginKey] = (now, 1);
                }
            }
        }
    }

    private static void ClearFailures(string login, string? clientIp)
    {
        lock (attemptLock)
        {
            attempts.TryRemove(LoginIpKey(login, clientIp), out _);
        }
    }

    public static string Hash(string value) => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(value)));
    public async Task<Result<AuthResponseDto>> LoginAsync(LoginRequestDto request, string? clientIp = null) {
        if (string.IsNullOrWhiteSpace(request.Login) || request.Login.Length > 100 || string.IsNullOrEmpty(request.Password) || request.Password.Length > 256)
            return Result.Failure<AuthResponseDto>("Invalid credentials");
        if (IsIpLocked(request.Login, clientIp)) return Result.Failure<AuthResponseDto>("Too many attempts. Retry later.");
        var user = await db.Users.SingleOrDefaultAsync(u => u.Login == request.Login);
        var isExaminer = user?.Role == BusinessLogicLayer.Constants.SystemRoles.Examiner;
        if (!isExaminer && IsGloballyLocked(request.Login))
            return Result.Failure<AuthResponseDto>("Too many attempts. Retry later.");
        var passwordValid = BCrypt.Net.BCrypt.Verify(request.Password, user?.PasswordHash ?? DummyPasswordHash);
        if (user is null || user.AnonymizedAt is not null || !passwordValid)
        {
            RecordFailure(request.Login, clientIp, recordGlobal: !isExaminer);
            return Result.Failure<AuthResponseDto>("Invalid credentials");
        }
        ClearFailures(request.Login, clientIp);
        var session = new AuthSession { Id = Guid.NewGuid(), UserId = user.Id, User = user, CredentialStamp = Hash(user.PasswordHash), ExpiresAt = DateTime.UtcNow.AddDays(7) };
        db.AuthSessions.Add(session);
        var result = Issue(user, session);
        await db.SaveChangesAsync();
        return result;
    }
    public async Task<Result<AuthResponseDto>> RefreshTokenAsync(string currentRefreshToken) {
        if (currentRefreshToken.Length > 200) return Result.Failure<AuthResponseDto>("Invalid refresh token");
        var hash = Hash(currentRefreshToken);
        var credential = await db.RefreshCredentials.AsNoTracking().SingleOrDefaultAsync(t => t.Hash == hash);
        if (credential is null) return Result.Failure<AuthResponseDto>("Invalid or expired refresh token");
        await using var tx = await db.Database.BeginTransactionAsync();
        var session = await db.AuthSessions.FromSqlInterpolated($"SELECT * FROM \"AuthSessions\" WHERE \"Id\" = {credential.SessionId} FOR UPDATE").SingleAsync();
        var current = await db.RefreshCredentials.SingleAsync(t => t.Hash == hash);
        var user = await db.Users.SingleAsync(u => u.Id == session.UserId);
        if (current.ConsumedAt is not null || session.RevokedAt is not null || session.ExpiresAt <= DateTime.UtcNow || user.AnonymizedAt is not null || session.CredentialStamp != Hash(user.PasswordHash)) {
            session.RevokedAt ??= DateTime.UtcNow;
            await db.SaveChangesAsync(); await tx.CommitAsync();
            return Result.Failure<AuthResponseDto>("Invalid or reused refresh token");
        }
        current.ConsumedAt = DateTime.UtcNow;
        var result = Issue(user, session);
        await db.SaveChangesAsync(); await tx.CommitAsync();
        return result;
    }
    public async Task RevokeAsync(string? refreshToken, Guid? sessionId) {
        if (refreshToken is { Length: <= 200 }) {
            var hash = Hash(refreshToken);
            sessionId = await db.RefreshCredentials.Where(t => t.Hash == hash).Select(t => (Guid?)t.SessionId).SingleOrDefaultAsync() ?? sessionId;
        }
        if (sessionId is not null) await db.AuthSessions.Where(s => s.Id == sessionId).ExecuteUpdateAsync(s => s.SetProperty(x => x.RevokedAt, DateTime.UtcNow));
    }
    private Result<AuthResponseDto> Issue(User user, AuthSession session) {
        var refresh = Convert.ToBase64String(RandomNumberGenerator.GetBytes(64));
        db.RefreshCredentials.Add(new RefreshCredential { Hash = Hash(refresh), SessionId = session.Id });
        var lifetime = int.TryParse(config["Jwt:LifetimeMinutes"], out var minutes) ? Math.Clamp(minutes, 1, 30) : 15;
        var token = new JwtSecurityToken(config["Jwt:Issuer"], config["Jwt:Audience"], [
            new Claim("sub", user.Id.ToString()), new Claim("id", user.Id.ToString()), new Claim("sid", session.Id.ToString()),
            new Claim("jti", Guid.NewGuid().ToString("N")), new Claim(ClaimTypes.NameIdentifier, user.Login),
            new Claim("login", user.Login), new Claim(ClaimTypes.Role, user.Role), new Claim("fullName", user.FullName)
        ], expires: DateTime.UtcNow.AddMinutes(lifetime), signingCredentials: new SigningCredentials(keys.Key, SecurityAlgorithms.RsaSha256));
        return Result.Success(new AuthResponseDto { AccessToken = new JwtSecurityTokenHandler().WriteToken(token), ExpiresAt = token.ValidTo,
            Login = user.Login, Role = user.Role, RefreshToken = refresh });
    }
}
