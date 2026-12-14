using Core.Services.Sessions;
using DataAccessLayer.Entities;

namespace Core.Services.Recordings;

internal static class RecordingCoverage
{
    private const double ToleranceSeconds = 3;

    public static bool IsComplete(RecordingStorage storage, ExamSession session, Dictionary<string, int> manifest)
    {
        var interruptions = ApprovedInterruptions.Read(session);
        var requiredSeconds = (session.EndTime!.Value - session.StartTime).TotalSeconds;
        foreach (var (stream, count) in manifest)
        {
            if (count == 0 || storage.Clips(session.Id, stream).Any(clip => clip.Index > count)) return false;
            double end = 0;
            for (var index = 1; index <= count; index++)
            {
                var path = storage.ChunkPath(session.Id, index, stream);
                if (!File.Exists(path)) return false;
                var metadata = RecordingStorage.ReadMetadata(path);
                if (metadata?.StartOffsetSeconds is not double start || metadata.DurationSeconds is not double duration)
                    return false;
                if (start < end - ToleranceSeconds) return false;
                if (start > end + ToleranceSeconds && !interruptions.Any(window => window.Covers(end, start)))
                    return false;
                end = start + duration;
            }
            if (end < requiredSeconds - ToleranceSeconds) return false;
        }
        return true;
    }
}
