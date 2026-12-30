using SkiaSharp;

namespace Core.Services.Recordings;

public static class ImageSanitizer
{
    // Bound concurrent pixel buffers independently of the HTTP upload limit.
    private static readonly SemaphoreSlim Slots = new(2);

    public static async Task<byte[]?> JpegAsync(byte[]? input, CancellationToken ct, int limit = 2_000_000)
    {
        if (input is not { Length: >= 4 } || input.Length > limit || input[^2] != 255 || input[^1] != 217)
            return null;
        await Slots.WaitAsync(ct);
        try
        {
            using var stream = new MemoryStream(input, writable: false);
            using var codec = SKCodec.Create(stream);
            if (codec == null || codec.EncodedFormat != SKEncodedImageFormat.Jpeg) return null;
            var (w, h) = (codec.Info.Width, codec.Info.Height);
            if (w is < 160 or > 4096 || h is < 120 or > 4096 || codec.FrameCount > 1) return null;
            using var bitmap = new SKBitmap(w, h, SKColorType.Bgra8888, SKAlphaType.Opaque);
            if (codec.GetPixels(bitmap.Info, bitmap.GetPixels()) != SKCodecResult.Success) return null;
            var origin = codec.EncodedOrigin;
            bool rotate = (int)origin >= 5;
            var scale = Math.Min(1f, 1280f / Math.Max(w, h));
            using var target = new SKBitmap((int)Math.Round((rotate ? h : w) * scale),
                (int)Math.Round((rotate ? w : h) * scale));
            using var canvas = new SKCanvas(target);
            canvas.Translate(target.Width / 2f, target.Height / 2f);
            canvas.Scale(scale, scale);
            canvas.RotateDegrees((int)origin switch { 3 or 4 => 180, 5 or 8 => -90, 6 or 7 => 90, _ => 0 });
            if ((int)origin is 2 or 4 or 5 or 7) canvas.Scale(-1, 1);
            using var image = SKImage.FromBitmap(bitmap);
            canvas.DrawImage(image, -w / 2f, -h / 2f, new SKSamplingOptions(SKFilterMode.Linear));
            using var result = target.Encode(SKEncodedImageFormat.Jpeg, 88);
            return result?.ToArray();
        }
        finally { Slots.Release(); }
    }
}
