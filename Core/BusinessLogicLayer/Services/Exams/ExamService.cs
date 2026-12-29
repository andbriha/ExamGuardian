using System.Text.Json;
using System.Globalization;
using Microsoft.Extensions.Configuration;
using BusinessLogicLayer.DTOs.Exam;
using BusinessLogicLayer.Interfaces;
using DataAccessLayer.Data;
using DataAccessLayer.Entities;
using DataAccessLayer.Interfaces;
using Microsoft.EntityFrameworkCore;

namespace BusinessLogicLayer.Services.Exams;

public class ExamService : IExamService
{
    private readonly IUnitOfWork _unitOfWork;
    private readonly IConfiguration _config;
    private readonly AppDbContext _db;

    public ExamService(IUnitOfWork unitOfWork, IConfiguration config, AppDbContext db)
    {
        _unitOfWork = unitOfWork;
        _config = config;
        _db = db;
    }

    public async Task<ExamDto?> GetByIdAsync(int id)
    {
        var repo = (IExamRepository)_unitOfWork.Repository<Exam>();
        var exam = await repo.GetByIdAsync(id);
        return exam is null ? null : MapToDto(exam);
    }

    public async Task<IEnumerable<ExamDto>> GetAllAsync()
    {
        var repo = (IExamRepository)_unitOfWork.Repository<Exam>();
        var exams = await repo.GetAllAsync();
        return exams.Select(MapToDto);
    }

    public async Task<IEnumerable<ExamDto>> GetByCreatorAsync(Guid creatorId)
    {
        var repo = (IExamRepository)_unitOfWork.Repository<Exam>();
        var exams = await repo.GetByCreatorAsync(creatorId);
        return exams.Select(MapToDto);
    }

    // A single answer remains a zero-based index. Multiple answers use one bit per option
    // so existing integer autosaves, recovery and deadline grading keep the same contract.
    private static int AnswerKey(CreateQuestionDto question)
    {
        if (question.CorrectIndices is not { } indices) return question.CorrectIndex;
        if (indices.Length < 2 || indices.Length > question.Options.Count ||
            indices.Distinct().Count() != indices.Length ||
            indices.Any(index => index < 0 || index >= question.Options.Count))
            throw new ArgumentException("Select at least two distinct correct options.");
        return indices.Aggregate(0, (mask, index) => mask | (1 << index));
    }

    private static void ValidateQuestion(CreateQuestionDto q)
    {
        if (string.IsNullOrWhiteSpace(q.Text) || q.Text.Length > 1500 || q.Points is < 1 or > 1000)
            throw new ArgumentException("Each question needs a prompt and a valid point value.");

        if (q.Written || q.Interaction != null)
        {
            if ((q.Written && q.Interaction != null) || q.Options.Count != 0 || q.CorrectIndices != null || q.CorrectIndex != 0)
                throw new ArgumentException("Choose one question type.");
            q.Interaction?.Validate(q.Text);
            return;
        }
        if (q.Options.Count is < 2 or > 10 || q.Options.Any(string.IsNullOrWhiteSpace) ||
            q.CorrectIndex < 0 || q.CorrectIndex >= q.Options.Count)
            throw new ArgumentException("Invalid question options or answer index.");
    }

    public async Task<ExamDto> CreateAsync(CreateExamDto dto)
    {
        // Older clients selected late review implicitly by enabling the journal.
        var policy = dto.DisconnectPolicy ?? (dto.RecordQuestionActivity ? "Balanced" : "Strict");
        if (policy == "Balanced" && !dto.RecordQuestionActivity)
            throw new ArgumentException("Balanced review requires question activity logging.");
        if (policy is not ("Strict" or "Balanced" or "Lenient"))
            throw new ArgumentException("Unknown disconnect policy.");
        if (dto.EntryWindowMinutes is < 0 or > 180)
            throw new ArgumentException("The entry window must be between 0 and 180 minutes.");
        if (dto.LobbyMinutes is < 0 or > 60)
            throw new ArgumentException("The waiting room must open between 0 and 60 minutes before the exam.");
        if (string.IsNullOrWhiteSpace(dto.Title) || dto.DurationMinutes is < 1 or > 480 || dto.Questions.Count == 0 || dto.Questions.Count > 500 || dto.MaxAttempts is < 1 or > 10 || dto.PassingScore is < 0 or > 100)
            throw new ArgumentException("Title, duration and at least one question are required.");
        foreach (var question in dto.Questions) ValidateQuestion(question);
        QuestionMedia.Validate(dto.Questions);
        if (dto.Questions.Any(q => string.IsNullOrWhiteSpace(q.ReportCategory) || q.ReportCategory.Length > 80 || q.ReportCategory.Any(char.IsControl))) throw new ArgumentException("Report category must contain 1 to 80 printable characters.");
        if (dto.AllowedObjects.Any(o => o is not ("book" or "laptop" or "cell_phone"))) throw new ArgumentException("Invalid allowed object type.");
        if (dto.ScheduledStartTime?.Kind == DateTimeKind.Unspecified) throw new ArgumentException("Scheduled time must include a UTC or timezone offset.");
        DateTime? scheduled = dto.ScheduledStartTime?.ToUniversalTime();
        if (!string.IsNullOrWhiteSpace(dto.ScheduledStartLocal)) {
            if (dto.ScheduledStartTime is not null) throw new ArgumentException("Use either local time with a timezone or an explicit UTC timestamp.");
            if (!DateTime.TryParseExact(dto.ScheduledStartLocal, new[]{"yyyy-MM-ddTHH:mm","yyyy-MM-ddTHH:mm:ss"}, CultureInfo.InvariantCulture, DateTimeStyles.None, out var local)) throw new ArgumentException("Invalid scheduled local time.");
            TimeZoneInfo zone;
            try { zone=TimeZoneInfo.FindSystemTimeZoneById(dto.TimeZoneId ?? _config["Exam:TimeZone"] ?? "Europe/Chisinau"); }
            catch (Exception ex) when (ex is TimeZoneNotFoundException or InvalidTimeZoneException) { throw new ArgumentException("Unknown exam timezone."); }
            local=DateTime.SpecifyKind(local,DateTimeKind.Unspecified);
            if(zone.IsInvalidTime(local) || zone.IsAmbiguousTime(local)) throw new ArgumentException("This local time is missing or ambiguous because of daylight saving. Choose another time or send an explicit UTC timestamp.");
            scheduled=TimeZoneInfo.ConvertTimeToUtc(local,zone);
        }
        var now=DateTime.UtcNow;
        var repo = (IExamRepository)_unitOfWork.Repository<Exam>();

        var exam = new Exam
        {
            Title = dto.Title,
            Description = dto.Description,
            LobbyMinutes = dto.LobbyMinutes,
            EntryWindowMinutes = dto.EntryWindowMinutes,
            RecordScreen = dto.RecordScreen,
            EstimateGaze = dto.EstimateGaze,
            GlassesStudentIds = dto.GlassesStudentIds.Distinct().ToArray(),
            DisconnectPolicy = policy,
            RecordQuestionActivity = dto.RecordQuestionActivity,
            RequireDeskCamera = dto.RequireDeskCamera,
            AllowDigitalScratchpad = dto.AllowDigitalScratchpad,
            RawContent = string.Empty, AllowSpeech = dto.AllowSpeech, FlagHeadMovement = dto.FlagHeadMovement, ShuffleQuestions = dto.ShuffleQuestions, ShuffleOptions = dto.ShuffleOptions, AllowedObjectsJson = JsonSerializer.Serialize(dto.AllowedObjects.Distinct()),
            CreatorId = dto.CreatorId,
            CreatedAt = now,
            ScheduledStartTime = scheduled ?? now,
            DurationMinutes = dto.DurationMinutes, AllowedGroup = string.IsNullOrWhiteSpace(dto.AllowedGroup) ? null : dto.AllowedGroup.Trim(), MaxAttempts = dto.MaxAttempts, PassingScore = dto.PassingScore,

            Questions = dto.Questions.Select((q, i) => new Question
            {
                Text = q.Text,
                Points = q.Points, ReportCategory = q.ReportCategory.Trim(),
                MultipleAnswers = q.CorrectIndices != null,
                InteractionJson = q.Interaction == null ? null : JsonSerializer.Serialize(q.Interaction),
                CorrectIndex = AnswerKey(q),
                AudioHash = q.AudioWav == null ? null : Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(q.AudioWav)),
                Audio = q.AudioWav == null ? null : new QuestionAudio { Content = q.AudioWav },
                OrderIndex = i,
                Options = q.Options.Select((o, j) => new QuestionOption
                {
                    Text = o,
                    OrderIndex = j,
                }).ToList()
            }).ToList()
        };

        await repo.AddAsync(exam);
        await _unitOfWork.CompleteAsync();

        return MapToDto(exam);
    }

    public async Task DeleteAsync(int id)
    {
        var repo = (IExamRepository)_unitOfWork.Repository<Exam>();
        var exam = await repo.GetByIdAsync(id) ?? throw new KeyNotFoundException($"Exam {id} not found.");

        repo.Delete(exam);
        await _unitOfWork.CompleteAsync();
    }

    public async Task<IEnumerable<ExamDto>> GetAvailableAsync(Guid userId, bool forStudent)
    {
        var now = DateTime.UtcNow;
        var query = forStudent ? ExamAvailability.ForStudent(_db, userId, now)
                               : _db.Exams.Where(e => e.CreatorId == userId);
        // A catalog refresh needs counts and deadlines, never question text or answer keys.
        var exams = await query.AsNoTracking().OrderByDescending(e => e.CreatedAt)
            .Select(e => new {
                Exam = e, QuestionCount = e.Questions.Count,
                ActiveDeadline = e.Sessions.Where(s => !s.IsFinished && (s.StudentId == userId || !forStudent))
                    .Max(s => s.DeadlineUtc)
            }).ToListAsync();
        Dictionary<int, string[]> overridesByExam = new();
        if (forStudent)
        {
            var rows = await _db.EnvironmentOverrides.AsNoTracking()
                .Where(o => o.StudentId == userId && o.RevokedAt == null)
                .OrderByDescending(o => o.GrantedAt).ThenByDescending(o => o.Id)
                .Select(o => new { o.ExamId, o.ControlsJson })
                .ToListAsync();
            foreach (var row in rows)
            {
                if (!overridesByExam.ContainsKey(row.ExamId))
                    overridesByExam[row.ExamId] = EnvironmentOverridePolicy.ParseScopes(row.ControlsJson);
            }
        }
        return exams.Select(row =>
        {
            var e = row.Exam;
            var dto = MapToDto(e);
            dto.QuestionCount = row.QuestionCount;
            dto.ActiveDeadlineUtc = row.ActiveDeadline;
            dto.ServerTimeUtc = now;
            if (forStudent)
            {
                // Vary the local framing exercise. This is never an admission credential.
                if (e.RequireDeskCamera)
                    dto.DeskCheckHands = System.Security.Cryptography.RandomNumberGenerator.GetInt32(1, 3);
                dto.CorrectiveGlassesAllowed = e.GlassesStudentIds.Contains(userId);
                if (overridesByExam.TryGetValue(e.Id, out var scopes))
                    dto.EnvironmentOverrides = [.. scopes];
            }
            dto.RawContent = string.Empty;
            return dto;
        });
    }

    public async Task<ExamDto?> GetForStudentAsync(int id)
    {
        var repo = (IExamRepository)_unitOfWork.Repository<Exam>();
        var exam = await repo.GetWithQuestionsAsync(id);
        return exam is null ? null : MapToDto(exam);
    }

    private ExamDto MapToDto(Exam e) => new()
    {
        Id = e.Id,
        Title = e.Title,
        Description = e.Description,
        LobbyMinutes = e.LobbyMinutes,
        EntryWindowMinutes = e.EntryWindowMinutes,
        RecordScreen = e.RecordScreen,
        EstimateGaze = e.EstimateGaze,
        DisconnectPolicy = e.DisconnectPolicy,
        RecordQuestionActivity = e.RecordQuestionActivity,
        RequireDeskCamera = e.RequireDeskCamera,
        AllowDigitalScratchpad = e.AllowDigitalScratchpad,
        RawContent = e.RawContent, AllowSpeech = e.AllowSpeech, FlagHeadMovement = e.FlagHeadMovement, ShuffleQuestions = e.ShuffleQuestions, ShuffleOptions = e.ShuffleOptions, AllowedObjects = JsonSerializer.Deserialize<List<string>>(e.AllowedObjectsJson) ?? new(),
        CreatedAt = e.CreatedAt,
        ScheduledStartTime = e.ScheduledStartTime ?? e.CreatedAt,
        EntryClosesUtc = ExamSchedule.For(e).EntryClosesUtc,
        ScheduledEndTime = ExamSchedule.For(e).LatestScheduledEndUtc,
        ServerTimeUtc = DateTime.UtcNow,
        TimeZoneId = _config["Exam:TimeZone"] ?? "Europe/Chisinau",
        QuestionCount = e.Questions.Count,
        DurationMinutes = e.DurationMinutes, AllowedGroup = e.AllowedGroup, MaxAttempts = e.MaxAttempts, PassingScore = e.PassingScore,
        CreatorId = e.CreatorId,

        // Додаємо мапінг питань, якщо вони підвантажені з бази
        Questions = e.Questions?.Select(q => new QuestionDto
        {
            Id = q.Id,
            Written = q.Options.Count == 0 && q.InteractionJson == null,
            Interaction = InteractionKey.Read(q.InteractionJson)?.PublicView(),
            MultipleAnswers = q.MultipleAnswers,
            HasAudio = q.AudioHash != null,
            Text = q.Text,
            Points = q.Points, ReportCategory = q.ReportCategory.Trim(),
            OrderIndex = q.OrderIndex,
            Options = q.Options?.Select(o => new QuestionOptionDto
            {
                Id = o.Id,
                Text = o.Text,
                OrderIndex = o.OrderIndex
            }).ToList() ?? []
        }).ToList() ?? []
    };
}
