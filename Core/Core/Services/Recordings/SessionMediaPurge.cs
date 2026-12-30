using System.Text.RegularExpressions;
using DataAccessLayer.Entities;

namespace Core.Services.Recordings;

public sealed record SessionMediaSummary(
    int FaceClips,
    int ScreenClips,
    int DeskClips,
    int TimelineFiles,
    bool HasInterruptionPhoto);

public static class SessionMediaPurge
{
    public static long DeleteIfPresent(string path)
    {
        try
        {
            var info = new FileInfo(path);
            if (!info.Exists) return 0;
            var length = info.Length;
            info.Delete();
            return length;
        }
        catch (DirectoryNotFoundException) { return 0; }
        catch (FileNotFoundException) { return 0; }
    }

    public static string ResolveVideoRoot(IWebHostEnvironment env, IConfiguration config) =>
        Path.GetFullPath(config["EXAM_VIDEO_PATH"]
            ?? Environment.GetEnvironmentVariable("EXAM_VIDEO_PATH")
            ?? Path.Combine(env.ContentRootPath, "ExamVideos"));

    public static string ResolveInferenceImagesPath(IWebHostEnvironment env, IConfiguration config, bool createFallback = false)
    {
        var envPath = config["INFERENCE_IMAGES_PATH"] ?? Environment.GetEnvironmentVariable("INFERENCE_IMAGES_PATH");
        if (!string.IsNullOrWhiteSpace(envPath))
        {
            if (createFallback) Directory.CreateDirectory(envPath);
            if (Directory.Exists(envPath)) return envPath;
        }

        var localInference = Path.GetFullPath(Path.Combine(env.ContentRootPath, "..", "..", "Inference", "images"));
        if (Directory.Exists(localInference))
            return localInference;

        var fallback = Path.Combine(env.ContentRootPath, "InferenceImages");
        if (createFallback) Directory.CreateDirectory(fallback);
        return fallback;
    }

    public static bool HasReferencePhoto(Guid studentId, IWebHostEnvironment env, IConfiguration config)
    {
        var images = ResolveInferenceImagesPath(env, config);
        return Directory.Exists(images) && File.Exists(Path.Combine(images, $"{studentId}.jpg"));
    }

    public static void DeleteReferencePhoto(Guid studentId, IWebHostEnvironment env, IConfiguration config)
    {
        var images = ResolveInferenceImagesPath(env, config);
        if (!Directory.Exists(images)) return;
        DeleteIfPresent(Path.Combine(images, $"{studentId}.jpg"));
    }

    public static SessionMediaSummary InspectSessionMedia(int sessionId, IWebHostEnvironment env, IConfiguration config)
    {
        var root = ResolveVideoRoot(env, config);
        var directory = Path.GetFullPath(Path.Combine(root, sessionId.ToString()));
        if (!directory.StartsWith(root + Path.DirectorySeparatorChar, StringComparison.Ordinal) || !Directory.Exists(directory))
            return new SessionMediaSummary(0, 0, 0, 0, false);

        static int CountClips(string folder) =>
            Directory.Exists(folder) ? Directory.GetFiles(folder, "chunk_*.mp4").Length : 0;

        var timeline = Path.Combine(directory, "timeline");
        var timelineCount = Directory.Exists(timeline) ? Directory.GetFiles(timeline, "*.json").Length : 0;

        return new SessionMediaSummary(
            FaceClips: CountClips(directory),
            ScreenClips: CountClips(Path.Combine(directory, "screen")),
            DeskClips: CountClips(Path.Combine(directory, "desk")),
            TimelineFiles: timelineCount,
            HasInterruptionPhoto: File.Exists(Path.Combine(directory, "interruption.jpg")));
    }

    private static IEnumerable<string> EnumerateSessionMediaTargets(ExamSession session, IWebHostEnvironment env, IConfiguration config)
    {
        var id = session.Id;
        var root = ResolveVideoRoot(env, config);
        var directory = Path.GetFullPath(Path.Combine(root, id.ToString()));
        if (!directory.StartsWith(root + Path.DirectorySeparatorChar, StringComparison.Ordinal))
            throw new InvalidOperationException("Invalid retention target.");

        yield return Path.Combine(directory, "interruption.jpg");
        var timeline = Path.Combine(directory, "timeline");
        if (Directory.Exists(timeline))
            foreach (var file in Directory.EnumerateFiles(timeline, "*.json*")) yield return file;

        // Preserve sidecars containing hashes/timing; remove media only.
        foreach (var folder in new[] { directory, Path.Combine(directory, "screen"), Path.Combine(directory, "desk") })
            if (Directory.Exists(folder))
                foreach (var file in Directory.GetFiles(folder, "chunk_*.mp4")) yield return file;

        var images = ResolveInferenceImagesPath(env, config);
        if (Directory.Exists(images))
        {
            var reviews = Path.Combine(images, "recording-review");
            if (Directory.Exists(reviews))
                foreach (var file in Directory.EnumerateFiles(reviews, $"{id}-*")) yield return file;
            yield return Path.Combine(images, "previews", id + ".jpg");
            foreach (var reference in session.PreviousAdmissionIds.Append(session.AdmissionId))
                if (reference is not null && Regex.IsMatch(reference, @"^[a-zA-Z0-9_-]{16,128}$"))
                    yield return Path.Combine(images, "references", reference + ".jpg");
            foreach (var eventId in session.Violations.Select(v => v.EventId).Distinct())
                yield return Path.Combine(images, "evidence", eventId + ".jpg");
        }
    }

    public static long EstimateSessionMediaBytes(ExamSession session, IWebHostEnvironment env, IConfiguration config)
    {
        long total = 0;
        foreach (var path in EnumerateSessionMediaTargets(session, env, config))
        {
            try
            {
                var info = new FileInfo(path);
                if (info.Exists) total += info.Length;
            }
            catch (DirectoryNotFoundException) { }
            catch (FileNotFoundException) { }
        }
        return total;
    }

    public static long PurgeSessionMedia(ExamSession session, IWebHostEnvironment env, IConfiguration config)
    {
        long freedBytes = 0;
        foreach (var path in EnumerateSessionMediaTargets(session, env, config).ToList())
            freedBytes += DeleteIfPresent(path);

        session.LateAnswersJson = null;
        session.AnswerReceiptsJson = null;
        session.EvidenceStatus = "Expired";
        session.EvidenceClientId = null;
        return freedBytes;
    }
}
