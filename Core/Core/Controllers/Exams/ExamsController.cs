using BusinessLogicLayer.DTOs.Exam;
using BusinessLogicLayer.Interfaces;
using BusinessLogicLayer.Constants;
using BusinessLogicLayer.DTOs.ExamSession;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using System.Security.Claims;
using Core.Security;

namespace Core.Controllers.Exams;

[ApiController]
[Route("api/[controller]")]
[Authorize]
public class ExamsController : ControllerBase
{
    private readonly IExamService _examService;
    private readonly SessionAccess _access;
    private readonly RosterAccess _roster;
    private readonly IExamSessionQueries _queries;
    private readonly IExamSessionService _sessionService;

    public ExamsController(
        IExamService examService,
        IExamSessionService sessionService, IExamSessionQueries queries,
        SessionAccess access, RosterAccess roster)
    {
        _examService = examService;
        _sessionService = sessionService;
        _queries = queries;
        _access = access; _roster = roster;
    }

    // Студент і викладач можуть отримати список доступних іспитів
    [HttpGet]
    [Authorize(Roles = $"{SystemRoles.Examiner},{SystemRoles.Student}")]
    public async Task<IActionResult> GetAll()
    {
        var exams = await _examService.GetAvailableAsync(User.IsInRole(SystemRoles.Student) ? SessionAccess.UserId(User) : null);
        if (User.IsInRole(SystemRoles.Examiner)) return Ok(exams.Where(e => e.CreatorId == SessionAccess.UserId(User)));
        var available = await _access.AvailableExamsAsync(User);
        return Ok(exams.Where(e => available.Contains(e.Id)));
    }

    // Отримати конкретний іспит з питаннями
    [HttpGet("{id:int}")]
    [Authorize(Roles = $"{SystemRoles.Examiner},{SystemRoles.Student}")]
    public async Task<IActionResult> GetById(int id)
    {
        if (User.IsInRole(SystemRoles.Student))
        {
            var attempt = await _access.LatestAttemptAsync(User, id, Request.Headers["X-Session-Token"], activeOnly: true);
            if (attempt is not { } current) return NotFound();
            var snapshot = await _queries.GetExamForSessionAsync(SessionAccess.UserId(User), id, current.Id, current.ClientId);
            return snapshot is null ? NotFound() : Ok(snapshot);
        }

        if (!await _access.OwnsExamAsync(User, id)) return NotFound();
        var exam = await _examService.GetForStudentAsync(id);
        return exam is null ? NotFound() : Ok(exam);
    }

    // Створення нового іспиту викладачем
    [HttpPost]
    [Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Create([FromBody] CreateExamDto dto)
    {
        dto.CreatorId = SessionAccess.UserId(User);
        if (!await _roster.CanGroup(dto.CreatorId, dto.AllowedGroup?.Trim())) return Forbid();
        if (dto.GlassesStudentIds is null || dto.GlassesStudentIds.Length > 500 ||
            !await _roster.CanSelectStudents(dto.CreatorId, dto.AllowedGroup?.Trim(), dto.GlassesStudentIds))
            return BadRequest(new { message = "Select up to 500 students from the permitted exam roster." });

        try
        {
            var created = await _examService.CreateAsync(dto);
            return CreatedAtAction(nameof(GetById), new { id = created.Id }, created);
        }
        catch (Exception ex)
        {
            return BadRequest(new { message = ex.Message });
        }
    }

    // Видалення іспиту викладачем
    [HttpDelete("{id:int}")]
    [Authorize(Roles = SystemRoles.Examiner)]
    public async Task<IActionResult> Delete(int id)
    {
        try
        {
            if (!await _access.OwnsExamAsync(User, id)) return NotFound();
            await _examService.DeleteAsync(id);
            return NoContent();
        }
        catch (Microsoft.EntityFrameworkCore.DbUpdateException) {
            return Conflict(new { message = "Exams with existing attempts cannot be deleted." });
        }
        catch (KeyNotFoundException ex)
        {
            return NotFound(new { message = ex.Message });
        }
    }

    // Студент здає відповіді — рахуємо бал і завершуємо сесію
    [HttpPost("{id:int}/submit")]
    [Authorize(Roles = SystemRoles.Student)]
    [RequestSizeLimit(4 * 1024 * 1024)]
    public async Task<IActionResult> Submit(
        int id, [FromBody] SubmitAnswersDto dto)
    {
        try
        {
            if (!await _access.OwnsSessionAsync(User, dto.SessionId)) return NotFound();
            dto.ClientId=await _access.CommandClientIdAsync(User,dto.SessionId,Request.Headers["X-Session-Token"]);
            if (dto.ClientId is null) return Forbid();
            var session = await _sessionService.SubmitAsync(SessionAccess.UserId(User), id, dto);
            double? score = !session.IsFinished || session.Status is "PendingGrading" or "TimedOutPendingGrading" ? null : session.Score;
            return Ok(new { score, session });
        }
        catch (BusinessLogicLayer.Services.Sessions.AnswerRevisionConflict ex)
        {
            return Conflict(new { code = "answer_revision_conflict", currentRevision = ex.Current });
        }
        catch (KeyNotFoundException ex)
        {
            return NotFound(new { message = ex.Message });
        }
        catch (Exception ex)
        {
            return BadRequest(new { message = ex.Message });
        }
    }
}
