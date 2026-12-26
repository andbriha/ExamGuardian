using System.Security.Cryptography;
using System.Text.Json;

namespace Core.Services.Recordings;

public sealed record ChunkMetadata(double? StartOffsetSeconds, double? DurationSeconds, string Stream, string Sha256);

public sealed class RecordingStorage(IWebHostEnvironment env, IConfiguration config)
{
    private readonly string root = Environment.GetEnvironmentVariable("EXAM_VIDEO_PATH")
        ?? Path.Combine(env.ContentRootPath, "ExamVideos");

    public bool HasSufficientDiskSpace(long incomingBytes)
    {
        var minFreeBytes = config.GetValue<long?>("Recording:MinFreeBytes") ?? 512L * 1024 * 1024;
        try
        {
            Directory.CreateDirectory(root);
            var fullPath = Path.GetFullPath(root);
            var drivePath = OperatingSystem.IsWindows() ? Path.GetPathRoot(fullPath) : fullPath;
            if (string.IsNullOrEmpty(drivePath)) return true;
            var drive = new DriveInfo(drivePath);
            return drive.AvailableFreeSpace - incomingBytes >= minFreeBytes;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException or NotSupportedException)
        {
            return true;
        }
    }

    public string SessionDirectory(int id, string stream = "camera") =>
        Path.Combine(root, id.ToString(), stream switch
        {
            "camera" => "",
            "screen" => "screen",
            "desk" => "desk",
            _ => throw new ArgumentOutOfRangeException(nameof(stream))
        });

    public string Photo(int id) => Path.Combine(SessionDirectory(id), "interruption.jpg");

    public string ChunkPath(int sessionId, int index, string stream)
    {
        var directory = SessionDirectory(sessionId, stream);
        return Path.Combine(directory, $"chunk_{index:D6}.mp4");
    }

    public string? LegacyCameraPath(int sessionId, int index)
    {
        var path = Path.Combine(SessionDirectory(sessionId), $"chunk_{index:D3}.mp4");
        return File.Exists(path) ? path : null;
    }

    public IEnumerable<(string Path, int Index)> Clips(int sessionId, string stream)
    {
        var directory = SessionDirectory(sessionId, stream);
        if (!Directory.Exists(directory)) yield break;
        foreach (var path in Directory.EnumerateFiles(directory, "chunk_*.mp4"))
        {
            var suffix = Path.GetFileNameWithoutExtension(path)["chunk_".Length..];
            if (int.TryParse(suffix, out var index) && index > 0) yield return (path, index);
        }
    }

    public static ChunkMetadata? ReadMetadata(string path)
    {
        var metadata = path + ".json";
        try { return File.Exists(metadata) ? JsonSerializer.Deserialize<ChunkMetadata>(File.ReadAllText(metadata)) : null; }
        catch (JsonException) { return null; }
    }

    public static async Task<string?> StageChunkAsync(IFormFile file, string path, CancellationToken ct)
    {
        await using var input = file.OpenReadStream();
        var header = new byte[12];
        await input.ReadExactlyAsync(header, ct);
        if (!header.AsSpan(4, 4).SequenceEqual("ftyp"u8)) return null;

        await using var output = new FileStream(path, FileMode.CreateNew, FileAccess.Write,
            FileShare.None, 4096, FileOptions.Asynchronous);
        using var digest = SHA256.Create();
        using var writer = new CryptoStream(output, digest, CryptoStreamMode.Write, leaveOpen: true);
        await writer.WriteAsync(header, ct);
        await input.CopyToAsync(writer, 64 * 1024, ct);
        await writer.FlushFinalBlockAsync(ct);
        return Convert.ToHexString(digest.Hash!);
    }

    // The caller holds the session and chunk locks until the database update commits.
    public static async Task<(bool Changed, string? Conflict)> CommitAsync(
        string temporary, string path, ChunkMetadata metadata)
    {
        var metadataPath = path + ".json";
        var newMetadata = !File.Exists(metadataPath);
        if (!newMetadata)
        {
            var previous = JsonSerializer.Deserialize<ChunkMetadata>(await File.ReadAllTextAsync(metadataPath));
            if (previous != metadata) return (false, "Chunk metadata differs from the stored evidence.");
        }

        var newChunk = !File.Exists(path);
        if (newChunk) File.Move(temporary, path, overwrite: false);
        else if (metadata.Sha256 != await HashAsync(path))
            return (false, "A different chunk already has this index.");

        if (newMetadata)
        {
            await File.WriteAllTextAsync(temporary + ".json", JsonSerializer.Serialize(metadata));
            File.Move(temporary + ".json", metadataPath, true);
        }
        return (newChunk || newMetadata, null);
    }

    private static async Task<string> HashAsync(string path)
    {
        await using var stream = File.OpenRead(path);
        return Convert.ToHexString(await SHA256.HashDataAsync(stream));
    }
}
