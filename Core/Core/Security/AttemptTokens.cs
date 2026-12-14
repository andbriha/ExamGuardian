using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using System.Text;
using Microsoft.IdentityModel.Tokens;
using DataAccessLayer.Entities;

namespace Core.Security;

public sealed class AttemptTokens(IConfiguration config)
{
    private SymmetricSecurityKey Key => new(System.Security.Cryptography.HMACSHA256.HashData(Encoding.UTF8.GetBytes(config["Jwt:Key"]!), Encoding.UTF8.GetBytes("attempt-capabilities:v1")));
    public string Issue(Guid student, int session, string clientId, bool evidence, string? login = null)
    {
        var purpose = evidence ? "evidence" : "attempt";
        var claims = new List<Claim> { new("sub",student.ToString()), new("session_id",session.ToString()), new("jti",clientId) };
        // Uploads survive reauthentication. Commands belong to a single login, including its refreshes.
        if (!evidence) claims.Add(new Claim("sid", login ?? throw new ArgumentNullException(nameof(login))));
        var token = new JwtSecurityToken(config["Jwt:Issuer"], "ExamGuardian:" + purpose, claims,
            expires: DateTime.UtcNow.AddDays(evidence ? 7 : 1), signingCredentials: new SigningCredentials(Key,SecurityAlgorithms.HmacSha256));
        return new JwtSecurityTokenHandler().WriteToken(token);
    }
    public bool Validate(string? token, ExamSession session, bool evidence, string? login) =>
        (evidence || !string.IsNullOrEmpty(login)) &&
        Validate(token, session.StudentId, session.Id, evidence ? session.EvidenceClientId : session.ActiveClientId, evidence, login);

    internal bool Validate(string? token, Guid studentId, int sessionId, string? clientId, bool evidence, string? login = null)
    {
        if (string.IsNullOrWhiteSpace(token) || string.IsNullOrWhiteSpace(clientId)) return false;
        try
        {
            var principal = new JwtSecurityTokenHandler {MapInboundClaims=false}.ValidateToken(token,new TokenValidationParameters {
                ValidateIssuerSigningKey=true, IssuerSigningKey=Key, ValidateIssuer=true,ValidIssuer=config["Jwt:Issuer"],
                ValidateAudience=true,ValidAudience="ExamGuardian:"+(evidence ? "evidence" : "attempt"), ValidateLifetime=true,
                ClockSkew=TimeSpan.FromSeconds(5), ValidAlgorithms=[SecurityAlgorithms.HmacSha256]
            },out _);
            return principal.FindFirst("sub")?.Value == studentId.ToString() && principal.FindFirst("session_id")?.Value == sessionId.ToString()
                && principal.FindFirst("jti")?.Value == clientId
                && (evidence || login == null || principal.FindFirst("sid")?.Value == login);
        }
        catch (Exception ex) when (ex is SecurityTokenException or ArgumentException) { return false; }
    }
}
