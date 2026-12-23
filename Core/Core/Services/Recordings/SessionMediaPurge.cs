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
    public static void DeleteIfPresent(string path)
    {
        try { File.Delete(path); }
        catch (DirectoryNotFoundException) { }
        catch (FileNotFoundException) { }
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

    public static void PurgeSessionMedia(ExamSession session, IWebHostEnvironment env, IConfiguration config)
    {
        var id = session.Id;
        var root = ResolveVideoRoot(env, config);
        var directory = Path.GetFullPath(Path.Combine(root, id.ToString()));
        if (!directory.StartsWith(root + Path.DirectorySeparatorChar, StringComparison.Ordinal))
            throw new InvalidOperationException("Invalid retention target.");

        DeleteIfPresent(Path.Combine(directory, "interruption.jpg"));
        var timeline = Path.Combine(directory, "timeline");
        if (Directory.Exists(timeline))
            foreach (var file in Directory.EnumerateFiles(timeline, "*.json*")) DeleteIfPresent(file);

        // Preserve sidecars containing hashes/timing; remove media only.
        foreach (var folder in new[] { directory, Path.Combine(directory, "screen"), Path.Combine(directory, "desk") })
            if (Directory.Exists(folder))
                foreach (var file in Directory.GetFiles(folder, "chunk_*.mp4")) DeleteIfPresent(file);

        var images = ResolveInferenceImagesPath(env, config);
        if (Directory.Exists(images))
        {
            var reviews = Path.Combine(images, "recording-review");
            if (Directory.Exists(reviews))
                foreach (var file in Directory.EnumerateFiles(reviews, $"{id}-*")) DeleteIfPresent(file);
            DeleteIfPresent(Path.Combine(images, "previews", id + ".jpg"));
            if (session.AdmissionId is not null && Regex.IsMatch(session.AdmissionId, @"^[a-zA-Z0-9_-]{16,128}$"))
                DeleteIfPresent(Path.Combine(images, "references", session.AdmissionId + ".jpg"));
            foreach (var eventId in session.Violations.Select(v => v.EventId))
                DeleteIfPresent(Path.Combine(images, "evidence", eventId + ".jpg"));
        }

        session.LateAnswersJson = null;
        session.AnswerReceiptsJson = null;
        session.EvidenceStatus = "Expired";
        session.EvidenceClientId = null;
    }
}
