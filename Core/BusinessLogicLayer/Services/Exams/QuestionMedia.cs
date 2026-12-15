using System.Buffers.Binary;
using BusinessLogicLayer.DTOs.Exam;

namespace BusinessLogicLayer.Services.Exams;

internal static class QuestionMedia
{
    // The editor normalizes every recording to mono 16 kHz, 16-bit PCM.
    public static void Validate(IEnumerable<CreateQuestionDto> questions)
    {
        long total = 0;
        foreach (var question in questions)
        {
            if (question.AudioWav is not { } bytes) continue;
            total += bytes.Length;
            if (total > 12 * 1024 * 1024)
                throw new ArgumentException("Audio exceeds the 12 MiB exam limit.");
            if (!IsPcmWave(bytes))
                throw new ArgumentException("Expected mono 16 kHz PCM audio up to 3 minutes long.");
        }
    }

    private static bool IsPcmWave(ReadOnlySpan<byte> data) =>
        data.Length >= 46 && data.Length <= 44 + 180 * 32000 && data.Length % 2 == 0 &&
        data[..4].SequenceEqual("RIFF"u8) && BinaryPrimitives.ReadInt32LittleEndian(data[4..]) == data.Length - 8 &&
        data[8..16].SequenceEqual("WAVEfmt "u8) && BinaryPrimitives.ReadInt32LittleEndian(data[16..]) == 16 &&
        BinaryPrimitives.ReadInt16LittleEndian(data[20..]) == 1 &&
        BinaryPrimitives.ReadInt16LittleEndian(data[22..]) == 1 &&
        BinaryPrimitives.ReadInt32LittleEndian(data[24..]) == 16000 &&
        BinaryPrimitives.ReadInt32LittleEndian(data[28..]) == 32000 &&
        BinaryPrimitives.ReadInt16LittleEndian(data[32..]) == 2 &&
        BinaryPrimitives.ReadInt16LittleEndian(data[34..]) == 16 &&
        data[36..40].SequenceEqual("data"u8) && BinaryPrimitives.ReadInt32LittleEndian(data[40..]) == data.Length - 44;
}
