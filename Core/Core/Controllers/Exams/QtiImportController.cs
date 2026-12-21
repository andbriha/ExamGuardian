using Core.Importing.Qti;
using BusinessLogicLayer.Constants;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
namespace Core.Controllers.Exams;

[ApiController, Route("api/exams/import-qti"), Authorize(Roles = SystemRoles.Examiner)]
public class QtiImportController(QtiPackageReader reader) : ControllerBase
{
    private const int Limit = 10 * 1024 * 1024;
    [HttpPost, RequestSizeLimit(Limit + 65536), RequestFormLimits(MultipartBodyLengthLimit = Limit + 65536)]
    public async Task<IActionResult> Preview(IFormFile file)
    {
        if (file.Length is 0 or > Limit) return BadRequest(new { message = "Choose an XML or ZIP file up to 10 MB." });
        using var input = new MemoryStream();
        await file.CopyToAsync(input);
        try { return Ok(reader.Read(input, file.FileName)); }
        catch (InvalidDataException ex) { return BadRequest(new { message = ex.Message }); }
    }
}
