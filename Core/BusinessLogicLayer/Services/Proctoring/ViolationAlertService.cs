using System.Text.Json;
using Microsoft.EntityFrameworkCore;
using DataAccessLayer.Data;
// BusinessLogicLayer/Services/ViolationAlertService.cs
using BusinessLogicLayer.DTOs.Violation;
using BusinessLogicLayer.Interfaces;
using DataAccessLayer.Entities;
using DataAccessLayer.Interfaces;
using DataAccessLayer.Repositories.Interfaces;

namespace BusinessLogicLayer.Services.Proctoring;

public class ViolationAlertService : IViolationAlertService
{
    private readonly IUnitOfWork _unitOfWork;
    private readonly AppDbContext _db;

    public ViolationAlertService(IUnitOfWork unitOfWork, AppDbContext db)
    {
        _unitOfWork = unitOfWork;
        _db = db;
    }

    public async Task<ViolationAlertDto?> GetByIdAsync(int violationId)
    {
        var repo = (IViolationAlertRepository)_unitOfWork.Repository<ViolationAlert>();
        var violation = await repo.GetByIdAsync(violationId);
        return violation is null ? null : MapToDto(violation);
    }

    public async Task<IEnumerable<ViolationAlertDto>> GetBySessionAsync(int sessionId)
    {
        var repo = (IViolationAlertRepository)
            _unitOfWork.Repository<ViolationAlert>();
        var violations = await repo.GetBySessionAsync(sessionId);
        return violations.Select(MapToDto);
    }

    public async Task<IEnumerable<ViolationAlertDto>> GetUnreviewedForSessionsAsync(List<int> ids) => (await _db.Violations.AsNoTracking().Where(v => ids.Contains(v.ExamSessionId) && (v.ReviewDecision == "Pending" || v.ReviewDecision == "LegacyReviewed" || v.ReviewDecision == "InsufficientEvidence")).OrderBy(v => v.Timestamp).ToListAsync()).Select(MapToDto);

    public async Task<IEnumerable<ViolationAlertDto>> GetUnreviewedAsync()
    {
        var repo = (IViolationAlertRepository)
            _unitOfWork.Repository<ViolationAlert>();
        var violations = await repo.GetUnreviewedAsync();
        return violations.Select(MapToDto);
    }

    public async Task<ViolationAlertDto> CreateAsync(CreateViolationDto dto, bool fromClient = false)
    {
        if (fromClient) ClientObservation.Normalize(dto);
        if (string.IsNullOrWhiteSpace(dto.ViolationType) || dto.ViolationType.Length > 50 || !double.IsFinite(dto.Confidence) || dto.Confidence is < 0 or > 1 || dto.RelativeTimestampSeconds < 0 || dto.RelativeTimestampSeconds > 86400 || dto.Metadata?.Length > 16000)
            throw new ArgumentException("Invalid observation.");
        await using var transaction = await _db.Database.BeginTransactionAsync();
        await _db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{dto.ExamSessionId})");
        if (dto.EventId != Guid.Empty && await _db.Violations.FirstOrDefaultAsync(v => v.EventId == dto.EventId) is { } existing)
        {
            if (existing.ExamSessionId != dto.ExamSessionId || existing.ViolationType != dto.ViolationType && !(fromClient && existing.ViolationType == ClientObservation.Overflow)) throw new ArgumentException("Event id belongs to another observation.");
            if (!fromClient && ObservationPolicy.EpisodeRevision(dto.Metadata) > ObservationPolicy.EpisodeRevision(existing.Metadata))
            {
                var oldMetadata = existing.Metadata;
                existing.Metadata = dto.Metadata;
                existing.Confidence = Math.Max(existing.Confidence, dto.Confidence);
                var owner = await _db.Sessions.FindAsync(dto.ExamSessionId);
                if (ObservationPolicy.HasNewEpisodeEvidence(oldMetadata, dto.Metadata))
                {
                    if (owner?.IsFinalizedVerdict == true)
                    {
                        AppendLateEvidenceHistory(owner, "ai", $"Updated {existing.ViolationType} episode received after finalized verdict.");
                    }
                    else
                    {
                        // Preserve Confirmed and Dismissed decisions; only reset tentative reviews on new evidence.
                        if (existing.ReviewDecision is not ("Confirmed" or "Dismissed" or "Pending"))
                        {
                            existing.ReviewDecision = "Pending"; existing.IsReviewed = false;
                            existing.ReviewedBy = null; existing.ReviewedAt = null; existing.ReviewNotes = null;
                        }
                        owner?.ReopenReview();
                    }
                }
                await _db.SaveChangesAsync();
            }
            await transaction.CommitAsync(); return MapToDto(existing);
        }
        var session = await _db.Sessions.SingleOrDefaultAsync(s => s.Id == dto.ExamSessionId)
            ?? throw new KeyNotFoundException("Session not found.");
        var plan = session.Proctoring();
        bool enabled = (fromClient, dto.ViolationType) switch
        {
            (true, "recording_gap" or "recording_resumed") => plan.HasMedia,
            (true, _) => plan.CheckEnvironment,
            (false, "voice_activity") => plan.Microphone == "RecordAndFlagSpeech",
            (false, "identity_uncertain") => plan.Identity == "VerifiedProfile",
            _ => plan.AnalyzeFace
        };
        if (!enabled) throw new ArgumentException("Observation channel is disabled for this attempt.");
        if (fromClient)
        {
            var elapsed = ((session.EndTime ?? DateTime.UtcNow) - session.StartTime).TotalSeconds;
            if (dto.RelativeTimestampSeconds > elapsed + 5 || session.EvidenceStatus == "Expired")
                throw new ArgumentException("Report outside the attempt.");

            // The session lock serializes this bound across API instances and restarts.
            // Use event time so separate episodes can still arrive in one offline batch.
            var reports = _db.Violations.AsNoTracking().Where(v => v.ExamSessionId == dto.ExamSessionId);
            var bucket = dto.RelativeTimestampSeconds / 15;
            var same = await reports.FirstOrDefaultAsync(v => v.ViolationType == dto.ViolationType &&
                v.RelativeTimestampSeconds / 15 == bucket);
            if (same != null) return MapToDto(same);

            if (await reports.CountAsync(v => ClientObservation.Types.Contains(v.ViolationType)) >= ClientObservation.MaxPerAttempt)
            {
                var limit = await reports.FirstOrDefaultAsync(v => v.ViolationType == ClientObservation.Overflow);
                if (limit != null) return MapToDto(limit);
                dto.ViolationType = ClientObservation.Overflow;
                dto.Confidence = 0;
                dto.Metadata = JsonSerializer.Serialize(new { source = "client", details = (string?)null });
            }
        }

        var violation = new ViolationAlert
        {
            ExamSessionId = dto.ExamSessionId,
            EventId = dto.EventId == Guid.Empty ? Guid.NewGuid() : dto.EventId,
            ViolationType = dto.ViolationType,
            Confidence = dto.Confidence,
            RelativeTimestampSeconds = dto.RelativeTimestampSeconds,
            EvidenceUrl = dto.EvidenceUrl,
            Metadata = dto.Metadata,
            Timestamp = DateTime.UtcNow,
            IsReviewed = false,
        };

        if (session.IsFinalizedVerdict)
        {
            AppendLateEvidenceHistory(session, fromClient ? "client" : "ai",
                $"Late {(fromClient ? "client" : "AI")} observation ({violation.ViolationType}) received after verdict {session.IntegrityVerdict}.");
        }
        else
        {
            session.ReopenReview();
        }
        _db.Violations.Add(violation);
        await _db.SaveChangesAsync();
        await transaction.CommitAsync();

        return MapToDto(violation);
    }

    public async Task ReviewAsync(int violationId, Guid reviewerId, string decision, string? notes, string expectedVersion)
    {
        if (!ObservationPolicy.ValidDecision(decision) || string.IsNullOrWhiteSpace(notes) || notes.Length > 2000) throw new ArgumentException("A review decision and its reason are required.");
        var v = await _db.Violations.FindAsync(violationId) ?? throw new KeyNotFoundException("Observation not found.");
        await using var transaction = await _db.Database.BeginTransactionAsync();
        await _db.Database.ExecuteSqlInterpolatedAsync($"SELECT pg_advisory_xact_lock(1,{v.ExamSessionId})");
        await _db.Entry(v).ReloadAsync();
        if (ReviewStateVersion.Observation(v) != expectedVersion) throw new InvalidOperationException("The observation changed. Refresh the evidence before making a decision.");
        var session = await _db.Sessions.FindAsync(v.ExamSessionId);
        session?.ReopenReviewByTeacher();
        var history = JsonSerializer.Deserialize<List<object>>(v.ReviewHistoryJson ?? "[]") ?? new();
        var now = DateTime.UtcNow;
        history.Add(new { reviewerId, decision, notes, at = now });
        v.ReviewDecision = decision; v.ReviewedBy = reviewerId; v.ReviewedAt = now; v.ReviewNotes = notes;
        v.ReviewHistoryJson = JsonSerializer.Serialize(history); v.IsReviewed = true;
        await _db.SaveChangesAsync();
        await transaction.CommitAsync();
    }

    private static void AppendLateEvidenceHistory(ExamSession session, string source, string detail)
    {
        var history = JsonSerializer.Deserialize<List<object>>(session.IntegrityHistoryJson ?? "[]") ?? [];
        history.Add(new { verdict = "LateEvidenceReceived", at = DateTime.UtcNow, source, notes = detail });
        session.IntegrityHistoryJson = JsonSerializer.Serialize(history);
        session.EvidenceRevision++;
    }

    private static string ResolveSource(ViolationAlert va)
    {
        if (ClientObservation.IsClientType(va.ViolationType)) return "client";
        if (!string.IsNullOrEmpty(va.Metadata))
        {
            try
            {
                using var doc = JsonDocument.Parse(va.Metadata);
                if (doc.RootElement.ValueKind == JsonValueKind.Object &&
                    doc.RootElement.TryGetProperty("source", out var source) &&
                    source.ValueKind == JsonValueKind.String &&
                    source.GetString() == "client")
                    return "client";
            }
            catch (JsonException) { }
        }
        return "ai";
    }

    private static ViolationAlertDto MapToDto(ViolationAlert va) => new()
    {
        Id = va.Id,
        ExamSessionId = va.ExamSessionId,
        ViolationType = va.ViolationType,
        Source = ResolveSource(va),
        Priority = ObservationPolicy.Priority(va.ViolationType),
        BlocksAcceptance = ObservationPolicy.BlocksAcceptance(va.ViolationType, va.ReviewDecision),
        Confidence = va.Confidence,
        RelativeTimestampSeconds = va.RelativeTimestampSeconds,
        EvidenceUrl = va.EvidenceUrl,
        Metadata = va.Metadata,
        Timestamp = va.Timestamp,
        ReviewVersion = ReviewStateVersion.Observation(va),
        IsReviewed = va.IsReviewed,
        ReviewDecision = va.ReviewDecision, ReviewedBy = va.ReviewedBy, ReviewedAt = va.ReviewedAt, ReviewNotes = va.ReviewNotes, ReviewHistoryJson = va.ReviewHistoryJson, EventId = va.EventId,
    };
}
