using Microsoft.VisualBasic.FileIO;

namespace Core.Importing.Students;

public record RosterInput(string Group, string Text);
public record RosterRow(int Row, string FullName, string Login, string Action, string? Error = null, Guid? ExistingId = null, bool Generated = false);

public static class RosterParser
{
    public static List<RosterRow> Parse(string text)
    {
        if (string.IsNullOrWhiteSpace(text) || text.Length > 200000)
            throw new ArgumentException("Paste a list or upload a UTF-8 CSV file up to 200 KB.");
        var first = text.TrimStart('\uFEFF').Split('\n')[0];
        var delimiter = first.Contains('\t') ? "\t" : first.Contains(';') ? ";" : ",";
        using var parser = new TextFieldParser(new StringReader(text.TrimStart('\uFEFF'))) {
            TextFieldType = FieldType.Delimited, HasFieldsEnclosedInQuotes = true, TrimWhiteSpace = true
        };
        parser.SetDelimiters(delimiter);
        var result = new List<RosterRow>();
        var nameIndex = 0; var loginIndex = 1; var columns = 0; var record = 0;
        try {
            while (!parser.EndOfData) {
                var cells = parser.ReadFields() ?? []; record++;
                if (cells.All(string.IsNullOrWhiteSpace)) continue;
                if (record == 1) {
                    var headers = cells.Select(s => s.ToLowerInvariant().Replace(" ", "").Replace("_", "")).ToArray();
                    var names = new[] { "fullname", "name", "піб", "фио", "ім'я" };
                    var candidate = Array.FindIndex(headers, names.Contains);
                    if (candidate >= 0) {
                        nameIndex = candidate; loginIndex = Array.FindIndex(headers, h => h is "login" or "username" or "логін" or "логин");
                        if (headers.Any(h => !names.Contains(h) && h is not ("login" or "username" or "логін" or "логин")))
                            throw new ArgumentException("Use full_name and username columns. Select the group above the list.");
                        columns = cells.Length; continue;
                    }
                }
                var name = nameIndex < cells.Length ? cells[nameIndex].Trim() : "";
                var login = loginIndex >= 0 && loginIndex < cells.Length ? cells[loginIndex].Trim().ToLowerInvariant() : "";
                var error = cells.Length > 2 || (columns > 0 && cells.Length != columns) ? "Unexpected number of columns." :
                    name.Length is < 2 or > 150 || name.Any(char.IsControl) ? "Full names must contain 2 to 150 characters." :
                    login.Length > 100 || login.Any(c => !(char.IsAsciiLetterOrDigit(c) || "._-@".Contains(c))) ? "Use up to 100 Latin letters, digits or . _ - @ for usernames." : null;
                result.Add(new(record, name, login, "create", error));
                if (result.Count > 200) throw new ArgumentException("Import up to 200 students at a time.");
            }
        } catch (MalformedLineException) { throw new ArgumentException("Invalid CSV. Check quotation marks and separators."); }
        if (result.Count == 0) throw new ArgumentException("No students found in the list.");
        return result;
    }
}
