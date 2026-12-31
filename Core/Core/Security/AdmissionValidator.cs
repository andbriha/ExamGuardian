using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using Microsoft.IdentityModel.Tokens;

namespace Core.Security;

public record AdmissionProof(string Id, bool IsManual = false, int? PolicyVersion = null);

#if EXAMGUARDIAN_DEVELOPMENT
public sealed class AdmissionValidator(IConfiguration config, IWebHostEnvironment environment)
#else
public sealed class AdmissionValidator(IConfiguration config)
#endif
{
    private byte[] ManualSigningKey() =>
        HMACSHA256.HashData(Encoding.UTF8.GetBytes(config["Jwt:Key"]!), Encoding.UTF8.GetBytes("manual-admission:v1"));

    public string IssueManualToken(string admissionId, Guid studentId, int examId, string loginSession)
    {
        if (string.IsNullOrWhiteSpace(admissionId) || !admissionId.StartsWith("manual_", StringComparison.Ordinal))
            throw new ArgumentException("Manual admission ID must start with manual_.", nameof(admissionId));
        if (string.IsNullOrWhiteSpace(loginSession))
            throw new ArgumentException("Login session is required.", nameof(loginSession));

        var credentials = new SigningCredentials(new SymmetricSecurityKey(ManualSigningKey()), SecurityAlgorithms.HmacSha256);
        var now = DateTime.UtcNow;
        var token = new JwtSecurityToken(
            issuer: config["Jwt:Issuer"],
            audience: "ExamGuardianManualAdmission",
            claims:
            [
                new Claim("sub", studentId.ToString()),
                new Claim("exam_id", examId.ToString()),
                new Claim("sid", loginSession),
                new Claim("purpose", "manual-admission"),
                new Claim("jti", admissionId),
            ],
            notBefore: now.AddSeconds(-5),
            expires: now.AddSeconds(120),
            signingCredentials: credentials);
        return new JwtSecurityTokenHandler { MapInboundClaims = false }.WriteToken(token);
    }

    public string? Validate(string token, Guid studentId, int examId, string? loginSession = null) =>
        ValidateProof(token, studentId, examId, loginSession)?.Id;

    public AdmissionProof? ValidateProof(string token, Guid studentId, int examId, string? loginSession = null)
    {
        var normal = ValidateToken(token, studentId, examId, mode: "normal", loginSession: loginSession);
        if (normal is not null) return normal;

        if (!string.IsNullOrWhiteSpace(loginSession))
        {
            var manual = ValidateToken(token, studentId, examId, mode: "manual", loginSession: loginSession);
            if (manual is not null) return manual;
        }

#if EXAMGUARDIAN_DEVELOPMENT
        if (environment.IsDevelopment() && config.GetValue<bool>("Development:AllowIdentityBypass"))
        {
            var development = ValidateToken(token, studentId, examId, mode: "development", loginSession: null);
            if (development is not null) return development;
        }
#endif
        return null;
    }

    private AdmissionProof? ValidateToken(string token, Guid studentId, int examId, string mode, string? loginSession)
    {
        try
        {
            byte[] keyBytes = mode switch
            {
                "development" => Encoding.UTF8.GetBytes(config["Jwt:Key"]!),
                "manual" => ManualSigningKey(),
                _ => HMACSHA256.HashData(Encoding.UTF8.GetBytes(config["AiService:ApiKey"]!), Encoding.UTF8.GetBytes("admission:v1"))
            };
            string audience = mode switch
            {
                "development" => "ExamGuardianDevelopmentAdmission",
                "manual" => "ExamGuardianManualAdmission",
                _ => "ExamGuardianAdmission"
            };
            string purpose = mode switch
            {
                "development" => "development-admission",
                "manual" => "manual-admission",
                _ => "admission"
            };

            var principal = new JwtSecurityTokenHandler { MapInboundClaims = false }.ValidateToken(token, new TokenValidationParameters
            {
                ValidateIssuerSigningKey = true,
                IssuerSigningKey = new SymmetricSecurityKey(keyBytes),
                ValidateIssuer = true,
                ValidIssuer = config["Jwt:Issuer"],
                ValidateAudience = true,
                ValidAudience = audience,
                ValidateLifetime = true,
                ClockSkew = TimeSpan.FromSeconds(5),
                ValidAlgorithms = [SecurityAlgorithms.HmacSha256],
                NameClaimType = "sub"
            }, out _);

            if (principal.FindFirst("sub")?.Value != studentId.ToString()
                || principal.FindFirst("exam_id")?.Value != examId.ToString()
                || principal.FindFirst("purpose")?.Value != purpose)
                return null;
            if (mode == "development" && principal.FindFirst("override")?.Value != "biometricAdmission")
                return null;
            if (mode == "manual" && principal.FindFirst("sid")?.Value != loginSession)
                return null;

            if (mode == "normal" && principal.HasClaim(c => c.Type == "policy_version") &&
                (string.IsNullOrEmpty(loginSession) || principal.FindFirst("sid")?.Value != loginSession))
                return null;
            var id = principal.FindFirst("jti")?.Value;
            if (id is null || id.StartsWith("account_", StringComparison.Ordinal) || !Regex.IsMatch(id, @"^[a-zA-Z0-9_-]{16,128}$"))
                return null;

            var valid = mode switch
            {
                "development" => id.StartsWith("dev_", StringComparison.Ordinal),
                "manual" => id.StartsWith("manual_", StringComparison.Ordinal),
                _ => !id.StartsWith("dev_", StringComparison.Ordinal) && !id.StartsWith("manual_", StringComparison.Ordinal)
            };
            if (!valid) return null;
            return new(id, mode == "manual",
                int.TryParse(principal.FindFirst("policy_version")?.Value, out var version) ? version : null);
        }
        catch (Exception ex) when (ex is SecurityTokenException or ArgumentException) { return null; }
    }
}
