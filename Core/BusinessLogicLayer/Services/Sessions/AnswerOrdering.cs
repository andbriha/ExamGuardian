using System.Text.Json;
using DataAccessLayer.Entities;

namespace BusinessLogicLayer.Services.Sessions;

public sealed class AnswerRevisionConflict(long current) : InvalidOperationException(
    "The server already holds a different or newer answer revision.")
{
    public long Current { get; } = current;
}

internal static class AnswerOrdering
{
    internal static bool MatchesSnapshot(ExamSession session, Dictionary<int, JsonElement> answers)
    {
        var saved = SessionGrading.ReadAnswers(session);
        return saved.Count == answers.Count && answers.All(pair =>
            saved.TryGetValue(pair.Key, out var prior) && JsonElement.DeepEquals(prior, pair.Value));
    }

    // The caller holds the attempt lock. Revisions order edits, never establish when they were made.
    // True means a new write. An identical replay must not change the journal or contact timestamps.
    internal static bool Advance(ExamSession session, long? revision, Dictionary<int, JsonElement> answers)
    {
        if (revision is null && session.AnswerRevision is null) return true; // Legacy client.
        var current = session.AnswerRevision ?? 0;
        if (revision is null || revision < current) throw new AnswerRevisionConflict(current);
        if (revision is <= 0 or > 9007199254740991L)
            throw new ArgumentException("Answer revision must be a positive safe integer.");
        if (revision == current)
        {
            if (!MatchesSnapshot(session, answers)) throw new AnswerRevisionConflict(current);
            return false;
        }
        session.AnswerRevision = revision;
        return true;
    }
}
