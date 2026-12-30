using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Core.Controllers.Platform;

[ApiController, Route("api/system"), Authorize]
public class SystemController(IConfiguration config,IWebHostEnvironment env) : ControllerBase
{
    [HttpGet("capabilities")]
    public IActionResult Capabilities()
    {
        _ = config;
        const string flavor="shared";
        var enabled=false;
        var allowed=Array.Empty<string>();
#if EXAMGUARDIAN_DEVELOPMENT
        enabled = env.IsDevelopment() && config.GetValue<bool>("Development:AllowIdentityBypass");
        allowed = enabled ? [Core.Development.DevelopmentAdmission.Control] : [];
#endif
        return Ok(new {buildId=typeof(SystemController).Assembly.GetName().Version?.ToString(),environment=env.EnvironmentName,buildFlavor=flavor,protocolVersion=4,developmentToolsAvailable=enabled,allowedOverrides=allowed});
    }

    [HttpPost("preflight")]
    [RequestSizeLimit(256 * 1024)]
    public async Task<IActionResult> Preflight(CancellationToken ct)
    {
        Response.Headers.CacheControl = "no-store";
        long receivedBytes = 0;
        var buffer = new byte[8192];
        int read;
        while ((read = await Request.Body.ReadAsync(buffer, ct)) > 0)
        {
            receivedBytes += read;
            if (receivedBytes > 256 * 1024)
                return BadRequest(new { message = "Preflight probe exceeds 256 KiB." });
        }
        return Ok(new
        {
            ok = true,
            serverTimeUtc = DateTime.UtcNow,
            protocolVersion = 4,
            receivedBytes
        });
    }
}
