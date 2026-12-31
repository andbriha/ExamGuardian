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

public sealed class ExamLockedException(string message, string code = "attempts_exist") : InvalidOperationException(message)
{
    public string Code { get; } = code;
}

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

    private (string Policy, DateTime? ScheduledUtc) ValidateExamInput(CreateExamDto dto)
    {
        // Older clients selected late review implicitly by enabling the journal.
        ExamProctoring.Apply(dto);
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
        return (policy, scheduled);
    }

    public async Task<ExamDto> CreateAsync(CreateExamDto dto)
    {
        var (policy, scheduled) = ValidateExamInput(dto);
        if (dto.Questions.Any(q => q.PreserveAudioQuestionId is not null))
            throw new ArgumentException("Preserved audio references are only valid when updating an existing exam.");
        var now=DateTime.UtcNow;
        var repo = (IExamRepository)_unitOfWork.Repository<Exam>();

        var exam = new Exam
        {
            ProctoringJson = dto.Proctoring == null ? null : JsonSerializer.Serialize(dto.Proctoring),
            IsDraft = dto.IsDraft,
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

    public async Task<ExamAuthoringDto?> GetAuthoringAsync(int id)
    {
        var exam = await _db.Exams.AsNoTracking()
            .Include(e => e.Questions)
            .ThenInclude(q => q.Options)
            .FirstOrDefaultAsync(e => e.Id == id);
        if (exam is null) return null;

        var qIds = exam.Questions.Select(q => q.Id).ToArray();
        var audioSizes = qIds.Length == 0
            ? new Dictionary<int, int>()
            : await _db.QuestionAudio.AsNoTracking()
                .Where(a => qIds.Contains(a.QuestionId))
                .Select(a => new { a.QuestionId, Bytes = a.Content.Length })
                .ToDictionaryAsync(x => x.QuestionId, x => x.Bytes);

        var hasAttempts = await _db.Sessions.AsNoTracking().AnyAsync(s => s.ExamId == id);
        var timeZoneId = _config["Exam:TimeZone"] ?? "Europe/Chisinau";
        TimeZoneInfo zone;
        try { zone = TimeZoneInfo.FindSystemTimeZoneById(timeZoneId); }
        catch { zone = TimeZoneInfo.Utc; timeZoneId = "UTC"; }

        var utcStart = DateTime.SpecifyKind(exam.ScheduledStartTime ?? exam.CreatedAt, DateTimeKind.Utc);
        var localStart = TimeZoneInfo.ConvertTimeFromUtc(utcStart, zone)
            .ToString("yyyy-MM-ddTHH:mm", CultureInfo.InvariantCulture);

        return new ExamAuthoringDto
        {
            Proctoring = ProctoringPolicy.For(exam),
            Id = exam.Id, IsDraft = exam.IsDraft, PolicyVersion = exam.PolicyVersion,
            Title = exam.Title,
            Description = exam.Description,
            ScheduledStartTime = utcStart,
            ScheduledStartLocal = localStart,
            TimeZoneId = timeZoneId,
            DurationMinutes = exam.DurationMinutes,
            AllowedGroup = exam.AllowedGroup,
            MaxAttempts = exam.MaxAttempts,
            PassingScore = exam.PassingScore,
            EntryWindowMinutes = exam.EntryWindowMinutes,
            LobbyMinutes = exam.LobbyMinutes,
            RecordScreen = exam.RecordScreen,
            EstimateGaze = exam.EstimateGaze,
            DisconnectPolicy = exam.DisconnectPolicy,
            RecordQuestionActivity = exam.RecordQuestionActivity,
            RequireDeskCamera = exam.RequireDeskCamera,
            AllowDigitalScratchpad = exam.AllowDigitalScratchpad,
            AllowSpeech = exam.AllowSpeech,
            FlagHeadMovement = exam.FlagHeadMovement,
            ShuffleQuestions = exam.ShuffleQuestions,
            ShuffleOptions = exam.ShuffleOptions,
            AllowedObjects = JsonSerializer.Deserialize<List<string>>(exam.AllowedObjectsJson) ?? new(),
            GlassesStudentIds = [.. exam.GlassesStudentIds],
            HasAttempts = hasAttempts,
            Questions = exam.Questions
                .OrderBy(q => q.OrderIndex)
                .ThenBy(q => q.Id)
                .Select(q =>
                {
                    var orderedOptions = q.Options
                        .OrderBy(o => o.OrderIndex)
                        .ThenBy(o => o.Id)
                        .Select(o => o.Text)
                        .ToList();
                    var interaction = InteractionKey.Read(q.InteractionJson);
                    var written = orderedOptions.Count == 0 && interaction is null;
                    int[]? indices = q.MultipleAnswers
                        ? Enumerable.Range(0, orderedOptions.Count)
                            .Where(idx => (q.CorrectIndex & (1 << idx)) != 0)
                            .ToArray()
                        : null;
                    return new AuthoringQuestionDto
                    {
                        Id = q.Id,
                        Text = q.Text,
                        Points = q.Points,
                        ReportCategory = q.ReportCategory.Trim(),
                        Written = written,
                        MultipleAnswers = q.MultipleAnswers,
                        CorrectIndex = q.MultipleAnswers ? 0 : q.CorrectIndex,
                        CorrectIndices = indices,
                        Interaction = interaction,
                        HasAudio = q.AudioHash is not null,
                        AudioBytes = audioSizes.GetValueOrDefault(q.Id, 0),
                        OrderIndex = q.OrderIndex,
                        Options = orderedOptions,
                    };
                })
                .ToList()
        };
    }

    public async Task<ExamDto> UpdateAsync(int id, CreateExamDto dto)
    {
        var (policy, scheduled) = ValidateExamInput(dto);
        await using var tx = await _db.Database.BeginTransactionAsync();
        await _db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(3, {id})");

        var exam = await _db.Exams
            .Include(e => e.Questions).ThenInclude(q => q.Options)
            .Include(e => e.Questions).ThenInclude(q => q.Audio)
            .FirstOrDefaultAsync(e => e.Id == id)
            ?? throw new KeyNotFoundException($"Exam {id} not found.");

        if (await _db.Sessions.AnyAsync(s => s.ExamId == id))
            throw new ExamLockedException("Exams with started or completed attempts cannot be edited. Duplicate the exam to schedule a new sitting.", "attempts_exist");

        if ((dto.ExpectedPolicyVersion ?? 1) != exam.PolicyVersion)
            throw new ExamLockedException("Another edit was saved. Reload the exam before editing again.", "exam_updated");
        if (exam.ProctoringJson != null && dto.Proctoring == null)
            throw new ArgumentException("Reload the exam in a client that supports proctoring profiles.");
        exam.ProctoringJson = dto.Proctoring == null ? null : JsonSerializer.Serialize(dto.Proctoring);
        exam.PolicyVersion++;
        exam.IsDraft = dto.IsDraft;

        var preservedByQuestion = exam.Questions
            .Where(q => q.Audio is not null && q.AudioHash is not null)
            .ToDictionary(q => q.Id, q => (Hash: q.AudioHash!, Bytes: q.Audio!.Content));

        long totalAudioBytes = 0;
        foreach (var q in dto.Questions)
        {
            if (q.AudioWav is not null)
            {
                totalAudioBytes += q.AudioWav.Length;
            }
            else if (q.PreserveAudioQuestionId is int keepId)
            {
                if (!preservedByQuestion.TryGetValue(keepId, out var preserved))
                    throw new ArgumentException("Preserved audio reference does not belong to this exam.");
                totalAudioBytes += preserved.Bytes.Length;
            }
            if (totalAudioBytes > 12 * 1024 * 1024)
                throw new ArgumentException("Audio exceeds the 12 MiB exam limit.");
        }

        _db.Questions.RemoveRange(exam.Questions);
        await _db.SaveChangesAsync();

        exam.Title = dto.Title;
        exam.Description = dto.Description;
        exam.LobbyMinutes = dto.LobbyMinutes;
        exam.EntryWindowMinutes = dto.EntryWindowMinutes;
        exam.RecordScreen = dto.RecordScreen;
        exam.EstimateGaze = dto.EstimateGaze;
        exam.GlassesStudentIds = dto.GlassesStudentIds.Distinct().ToArray();
        exam.DisconnectPolicy = policy;
        exam.RecordQuestionActivity = dto.RecordQuestionActivity;
        exam.RequireDeskCamera = dto.RequireDeskCamera;
        exam.AllowDigitalScratchpad = dto.AllowDigitalScratchpad;
        exam.AllowSpeech = dto.AllowSpeech;
        exam.FlagHeadMovement = dto.FlagHeadMovement;
        exam.ShuffleQuestions = dto.ShuffleQuestions;
        exam.ShuffleOptions = dto.ShuffleOptions;
        exam.AllowedObjectsJson = JsonSerializer.Serialize(dto.AllowedObjects.Distinct());
        if (scheduled is not null)
            exam.ScheduledStartTime = scheduled;
        exam.DurationMinutes = dto.DurationMinutes;
        exam.AllowedGroup = string.IsNullOrWhiteSpace(dto.AllowedGroup) ? null : dto.AllowedGroup.Trim();
        exam.MaxAttempts = dto.MaxAttempts;
        exam.PassingScore = dto.PassingScore;

        exam.Questions = dto.Questions.Select((q, i) =>
        {
            byte[]? audioBytes = q.AudioWav;
            string? audioHash = audioBytes is null
                ? null
                : Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(audioBytes));
            if (audioBytes is null && q.PreserveAudioQuestionId is int keepId && preservedByQuestion.TryGetValue(keepId, out var preserved))
            {
                audioBytes = [.. preserved.Bytes];
                audioHash = preserved.Hash;
            }
            return new Question
            {
                ExamId = exam.Id,
                Text = q.Text,
                Points = q.Points,
                ReportCategory = q.ReportCategory.Trim(),
                MultipleAnswers = q.CorrectIndices != null,
                InteractionJson = q.Interaction == null ? null : JsonSerializer.Serialize(q.Interaction),
                CorrectIndex = AnswerKey(q),
                AudioHash = audioHash,
                Audio = audioBytes == null ? null : new QuestionAudio { Content = audioBytes },
                OrderIndex = i,
                Options = q.Options.Select((o, j) => new QuestionOption
                {
                    Text = o,
                    OrderIndex = j,
                }).ToList()
            };
        }).ToList();

        await _db.SaveChangesAsync();
        await tx.CommitAsync();
        return MapToDto(exam);
    }

    public async Task<ExamDto> DuplicateAsync(int id, Guid creatorId)
    {
        var source = await _db.Exams.AsNoTracking()
            .Include(e => e.Questions).ThenInclude(q => q.Options)
            .Include(e => e.Questions).ThenInclude(q => q.Audio)
            .FirstOrDefaultAsync(e => e.Id == id)
            ?? throw new KeyNotFoundException($"Exam {id} not found.");

        var now = DateTime.UtcNow;
        var nextDay = now.AddDays(1);
        var defaultStart = new DateTime(nextDay.Year, nextDay.Month, nextDay.Day, nextDay.Hour, nextDay.Minute, 0, DateTimeKind.Utc);
        const string suffix = " (Copy)";
        var baseTitle = source.Title.Trim();
        var copyTitle = baseTitle.Length + suffix.Length <= 200
            ? baseTitle + suffix
            : baseTitle[..(200 - suffix.Length)] + suffix;

        var clone = new Exam
        {
            ProctoringJson = source.ProctoringJson,
            IsDraft = true,
            Title = copyTitle,
            Description = source.Description,
            LobbyMinutes = source.LobbyMinutes,
            EntryWindowMinutes = source.EntryWindowMinutes,
            RecordScreen = source.RecordScreen,
            EstimateGaze = source.EstimateGaze,
            GlassesStudentIds = [.. source.GlassesStudentIds],
            DisconnectPolicy = source.DisconnectPolicy,
            RecordQuestionActivity = source.RecordQuestionActivity,
            RequireDeskCamera = source.RequireDeskCamera,
            AllowDigitalScratchpad = source.AllowDigitalScratchpad,
            RawContent = string.Empty,
            AllowSpeech = source.AllowSpeech,
            FlagHeadMovement = source.FlagHeadMovement,
            ShuffleQuestions = source.ShuffleQuestions,
            ShuffleOptions = source.ShuffleOptions,
            AllowedObjectsJson = source.AllowedObjectsJson,
            CreatorId = creatorId,
            CreatedAt = now,
            ScheduledStartTime = defaultStart,
            DurationMinutes = source.DurationMinutes,
            AllowedGroup = source.AllowedGroup,
            MaxAttempts = source.MaxAttempts,
            PassingScore = source.PassingScore,
            Questions = source.Questions
                .OrderBy(q => q.OrderIndex)
                .ThenBy(q => q.Id)
                .Select((q, i) => new Question
                {
                    Text = q.Text,
                    Points = q.Points,
                    ReportCategory = q.ReportCategory,
                    MultipleAnswers = q.MultipleAnswers,
                    InteractionJson = q.InteractionJson,
                    CorrectIndex = q.CorrectIndex,
                    AudioHash = q.Audio is null ? null : q.AudioHash,
                    Audio = q.Audio is null ? null : new QuestionAudio { Content = [.. q.Audio.Content] },
                    OrderIndex = i,
                    Options = q.Options
                        .OrderBy(o => o.OrderIndex)
                        .ThenBy(o => o.Id)
                        .Select((o, j) => new QuestionOption
                        {
                            Text = o.Text,
                            OrderIndex = j,
                        }).ToList()
                }).ToList()
        };

        _db.Exams.Add(clone);
        await _db.SaveChangesAsync();
        return MapToDto(clone);
    }

    public async Task<ExtendExamTimeResultDto> ExtendActiveSessionsAsync(int examId, Guid reviewerId, int minutes, string reason, Guid operationId, string? ip)
    {
        if (operationId == Guid.Empty) throw new ArgumentException("Provide an operation ID.");
        if (minutes is < 1 or > 30)
            throw new ArgumentException("Time extension must be between 1 and 30 minutes.");
        var trimmedReason = reason?.Trim() ?? "";
        if (trimmedReason.Length is < 1 or > 500 || trimmedReason.Any(char.IsControl))
            throw new ArgumentException("Provide a printable reason (1 to 500 characters) for the time extension.");

        await using var tx = await _db.Database.BeginTransactionAsync();
        await _db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(3, {examId})");

        var exam = await _db.Exams.AsNoTracking().FirstOrDefaultAsync(e => e.Id == examId)
            ?? throw new KeyNotFoundException($"Exam {examId} not found.");

        var prior = await _db.ExamTimeExtensions.SingleOrDefaultAsync(x => x.ExamId == examId && x.OperationId == operationId);
        if (prior != null)
        {
            if (prior.ReviewerId != reviewerId || prior.Minutes != minutes || prior.Reason != trimmedReason)
                throw new ExamLockedException("This extension was already applied with different details.");
            return JsonSerializer.Deserialize<ExtendExamTimeResultDto>(prior.ResultJson)!;
        }
        if (exam.IsDraft) throw new ExamLockedException("Publish this exam before extending it.");

        var candidateIds = await _db.Sessions.AsNoTracking()
            .Where(s => s.ExamId == examId && !s.IsFinished)
            .OrderBy(s => s.Id)
            .Select(s => s.Id)
            .ToListAsync();

        foreach (var sid in candidateIds)
            await _db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1, {sid})");

        var now = DateTime.UtcNow;
        now = now.AddTicks(-(now.Ticks % TimeSpan.TicksPerMicrosecond));
        var skipped = new List<SkippedSession>();
        var sessions = await _db.Sessions
                .Where(s => s.ExamId == examId)
                .OrderBy(s => s.Id)
                .ToListAsync();

        var affected = new List<ExtendedSessionAudit>();
        foreach (var s in sessions)
        {
            var currentDeadline = s.DeadlineUtc ?? s.StartTime.AddMinutes(exam.DurationMinutes);
            if (s.IsFinished || currentDeadline <= now)
            {
                skipped.Add(new(s.Id, s.IsFinished ? "AlreadySubmitted" : "DeadlineAlreadyElapsed"));
                continue;
            }

            var newDeadline = currentDeadline.AddMinutes(minutes);
            s.DeadlineUtc = newDeadline;

            var history = string.IsNullOrWhiteSpace(s.IntegrityHistoryJson)
                ? new List<JsonElement>()
                : JsonSerializer.Deserialize<List<JsonElement>>(s.IntegrityHistoryJson) ?? new List<JsonElement>();
            var entries = history.Cast<object>().ToList();
            entries.Add(new
            {
                verdict = "GroupTimeExtended",
                at = now,
                reviewerId,
                addedMinutes = minutes,
                deadlineUtc = newDeadline,
                notes = trimmedReason
            });
            s.IntegrityHistoryJson = JsonSerializer.Serialize(entries);
            s.EvidenceRevision++;
            affected.Add(new ExtendedSessionAudit(s.Id, s.StudentId, newDeadline));
        }

        var result = new ExtendExamTimeResultDto
        {
            ExamId = examId,
            AddedMinutes = minutes,
            UpdatedSessions = affected.Count,
            AffectedSessions = affected,
            SkippedSessions = skipped
        };
        _db.ExamTimeExtensions.Add(new()
        {
            ExamId = examId, OperationId = operationId, ReviewerId = reviewerId,
            Minutes = minutes, Reason = trimmedReason, AppliedAtUtc = now,
            ResultJson = JsonSerializer.Serialize(result)
        });
        foreach (var item in affected.DefaultIfEmpty())
            _db.DataAccessLogs.Add(new()
            {
                OccurredAtUtc = now, ActorUserId = reviewerId, ActorRole = "Examiner",
                SubjectStudentId = item?.StudentId, SessionId = item?.SessionId,
                Action = "ExamGroupExtended", Resource = $"exam:{examId};+{minutes}m;operation:{operationId}", IpAddress = ip
            });
        await _db.SaveChangesAsync();
        await tx.CommitAsync();
        return result;
    }

    public async Task DeleteAsync(int id)
    {
        await using var tx = await _db.Database.BeginTransactionAsync();
        await _db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(3, {id})");
        if (await _db.Sessions.AnyAsync(s => s.ExamId == id))
            throw new ExamLockedException("Exams with existing attempts cannot be deleted.");
        var repo = (IExamRepository)_unitOfWork.Repository<Exam>();
        var exam = await repo.GetByIdAsync(id) ?? throw new KeyNotFoundException($"Exam {id} not found.");

        repo.Delete(exam);
        await _unitOfWork.CompleteAsync();
        await tx.CommitAsync();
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
                HasAttempts = !forStudent && e.Sessions.Any(),
                ActiveDeadline = e.Sessions.Where(s => !s.IsFinished && (s.StudentId == userId || !forStudent))
                    .Max(s => s.DeadlineUtc)
            }).ToListAsync();
        var hasPortrait = forStudent && exams.Count > 0 &&
            await _db.Users.AnyAsync(u => u.Id == userId && u.PhotoUrl != null && u.PhotoUrl != "");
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
            dto.HasAttempts = row.HasAttempts;
            dto.ActiveDeadlineUtc = row.ActiveDeadline;
            dto.ServerTimeUtc = now;
            if (forStudent)
            {
                // Vary the local framing exercise. This is never an admission credential.
                if (e.RequireDeskCamera)
                    dto.DeskCheckHands = System.Security.Cryptography.RandomNumberGenerator.GetInt32(1, 3);
                dto.CorrectiveGlassesAllowed = dto.Proctoring!.AllowGlasses || e.GlassesStudentIds.Contains(userId);
                if (dto.Proctoring.CheckIn == "VerifiedProfile") dto.HasReferencePhoto = hasPortrait;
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
        Proctoring = ProctoringPolicy.For(e), RequiresPolicyClient = e.ProctoringJson != null,
        Id = e.Id, IsDraft = e.IsDraft, PolicyVersion = e.PolicyVersion,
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
