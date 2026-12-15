using System.Text.Json;

namespace BusinessLogicLayer.DTOs.Exam;

// Only this projection is returned with a question. Accepted responses stay on the server.
public record InteractionView(string Kind, string[] Prompts, string[] Choices);
public record InteractionRow(string Prompt, string[] Accepted);
public record InteractionKey(string Kind, InteractionRow[] Rows)
{
    public static InteractionKey? Read(string? json) =>
        json == null ? null : JsonSerializer.Deserialize<InteractionKey>(json);

    private static string Normalize(string text) =>
        string.Join(" ", text.Normalize().Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));

    public void Validate(string text)
    {
        if (Rows == null || Rows.Length is < 1 or > 10 || Kind switch
        {
            "short" => Rows.Length != 1,
            "gaps" => text.Split("___").Length != Rows.Length + 1,
            "matching" => Rows.Length < 2,
            _ => true
        }) throw new ArgumentException("Check the question type, number of rows and blank markers.");

        foreach (var row in Rows)
        {
            if (row == null || row.Accepted == null || row.Accepted.Length is < 1 or > 8 ||
                row.Accepted.Any(a => string.IsNullOrWhiteSpace(a) || a.Length > 160 || a.Contains('\n') || a.Contains('\r')) ||
                (Kind == "matching" ? string.IsNullOrWhiteSpace(row.Prompt) || row.Prompt.Length > 160 || row.Accepted.Length != 1
                                    : row.Prompt != ""))
                throw new ArgumentException("Supply a valid prompt and answer for each row.");
        }
        if (Kind == "matching" && (Rows.Select(r => Normalize(r.Prompt)).Distinct().Count() != Rows.Length ||
            Rows.Select(r => Normalize(r.Accepted[0])).Distinct().Count() != Rows.Length))
            throw new ArgumentException("Each side of a matching question must have distinct items.");
    }

    public InteractionView PublicView(string[]? shuffled = null)
    {
        var prompts = Rows.Select((r, i) => Kind == "matching" ? r.Prompt : Kind == "short" ? "Answer" : $"Blank {i + 1}").ToArray();
        if (shuffled != null) return new(Kind, prompts, shuffled);
        string[] choices = Kind == "matching" ? Rows.Select(r => r.Accepted[0]).ToArray() : [];
        // Only the instructor preview has no attempt-specific order.
        Array.Sort(choices, StringComparer.Ordinal);
        return new(Kind, prompts, choices);
    }

    public static string[]? ShuffleChoices(InteractionKey? key)
    {
        if (key?.Kind != "matching") return null;
        var choices = key.Rows.Select(r => r.Accepted[0]).ToArray();
        System.Security.Cryptography.RandomNumberGenerator.Shuffle(choices.AsSpan());
        return choices;
    }

    public void ValidateResponse(JsonElement response)
    {
        if (response.ValueKind != JsonValueKind.Array || response.GetArrayLength() != Rows.Length)
            throw new ArgumentException("One answer slot is required per row.");
        foreach (var slot in response.EnumerateArray())
        {
            if (slot.ValueKind != JsonValueKind.String || slot.GetString() is not string value || value.Length > 160 ||
                (Kind == "matching" && value != "" && !Rows.Any(r => r.Accepted[0] == value)))
                throw new ArgumentException("Invalid response for this row.");
        }
    }

    public bool IsCorrect(JsonElement response)
    {
        for (var i = 0; i < Rows.Length; i++)
        {
            var value = response[i].GetString()!;
            if (Kind == "matching" ? value != Rows[i].Accepted[0] :
                !Rows[i].Accepted.Any(a => string.Equals(Normalize(a), Normalize(value), StringComparison.OrdinalIgnoreCase)))
                return false;
        }
        return true;
    }
}
