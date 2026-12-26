using BusinessLogicLayer.Constants;
using Core.Security;
using Core.Exports;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
namespace Core.Controllers.Reports;

[ApiController, Authorize(Roles = SystemRoles.Examiner)]
public class GradeExportsController(SessionAccess access, RosterAccess roster, GradeExportService exports) : ControllerBase
{
    [HttpGet("api/grade-exports")]
    public async Task<IActionResult> Catalog()
    {
        Response.Headers.CacheControl = "no-store";
        return Ok(await exports.Catalog(User));
    }
    [HttpGet("api/exams/{examId:int}/grades")]
    public async Task<IActionResult> Export(int examId, [FromQuery] string? group)
    {
        if (!await access.OwnsExamAsync(User, examId)) return NotFound();
        if (!Request.Query.ContainsKey("group")) return BadRequest(new { message = "Select a group to export." });
        group ??= "";
        if (!await roster.CanGroup(SessionAccess.UserId(User), group)) return NotFound();
        var latest = (await exports.Latest(User, examId)).Where(r => r.Group == group).ToList();
        var rows = latest.Where(r => GradeExportService.BlockReason(r) is null).ToList();
        if (rows.Count == 0) return Conflict(new { message = latest.Count == 0 ? "No one in this group has attempted this exam." :
            "Grades unavailable. " + string.Join("; ", latest.Select(GradeExportService.BlockReason).Distinct().Select(c => GradeExportService.ReasonText(c!))) });
        Response.Headers.CacheControl = "no-store";
        return File(GradeExportService.Csv(rows), "text/csv; charset=utf-8", $"exam-{examId}-grades.csv");
    }
}
