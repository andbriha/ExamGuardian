using System.Globalization;
using PdfSharp;
using PdfSharp.Drawing;
using PdfSharp.Pdf;

namespace Core.Documents;

// A separate layout keeps grade sheets independent of credential handouts.
internal sealed class GradeReport(GroupResultDocument report)
{
    private const double Margin = 38;
    private const int MaxColumns = 4;
    private static readonly XBrush Ink = Brush(16, 43, 67);
    private static readonly XBrush Accent = Brush(8, 118, 109);
    private static readonly XBrush Muted = Brush(78, 100, 119);
    private static readonly XBrush Paper = Brush(243, 247, 250);
    private static readonly XBrush Tint = Brush(226, 245, 239);
    private static readonly XBrush White = XBrushes.White;
    private static XBrush Brush(int r, int g, int b) => new XSolidBrush(XColor.FromArgb(r, g, b));

    private readonly XFont small = new("Noto Sans", 8);
    private readonly XFont body = new("Noto Sans", 9);
    private readonly XFont bold = new("Noto Sans", 9, XFontStyleEx.Bold);
    private readonly XFont metric = new("Noto Sans", 15, XFontStyleEx.Bold);
    private readonly XFont title = new("Noto Sans", 20, XFontStyleEx.Bold);
    private readonly double[] grades = report.Students.Where(s => s.Grade.HasValue).Select(s => s.Grade!.Value).ToArray();
    private readonly string stamp = DateTime.UtcNow.ToString("dd MMM yyyy   HH:mm 'UTC'", CultureInfo.InvariantCulture);
    private XGraphics canvas = null!;
    private double width, bottom, y;

    public static byte[] Render(GroupResultDocument result)
    {
        using var document = new PdfDocument();
        document.Info.Title = $"{result.Exam} — {result.Group} | Group results";
        document.Info.Author = "ExamGuardian";
        new GradeReport(result).Draw(document);
        using var stream = new MemoryStream();
        document.Save(stream, false);
        return stream.ToArray();
    }

    private static string Number(double grade) => grade.ToString("0.##", CultureInfo.InvariantCulture);

    private void Draw(PdfDocument document)
    {
        var categories = report.Students.Where(s => s.Grade.HasValue)
            .SelectMany(s => s.Categories).Select(c => c.Category).Distinct().Order().ToArray();
        // With a single category the total already provides the full breakdown.
        var groups = categories.Length <= 1 ? [Array.Empty<string>()] : categories.Chunk(MaxColumns).ToArray();
        var landscape = categories.Length > 1;
        for (var part = 0; part < groups.Length; part++)
        {
            var columns = groups[part];
            var index = 0;
            do
            {
                var page = document.AddPage();
                page.Size = PageSize.A4;
                page.Orientation = landscape ? PageOrientation.Landscape : PageOrientation.Portrait;
                using var graphics = XGraphics.FromPdfPage(page);
                canvas = graphics;
                width = page.Width.Point - 2 * Margin;
                bottom = page.Height.Point - 65;
                Header(document.PageCount, part, groups.Length, columns.Length);
                var widths = ColumnWidths(columns.Length);
                var pointsLabel = categories.Length == 1 && categories[0] != "General"
                    ? $"Points · {categories[0]}" : "Points";
                var headers = new[] { "Student", "Status" }.Concat(columns)
                    .Concat([pointsLabel, "Grade / 100"]).ToArray();
                if (!Row(headers, widths, true, 0))
                    throw new InvalidOperationException("The report headings exceed the printable area.");
                var first = index;
                while (index < report.Students.Length)
                {
                    var student = report.Students[index];
                    if (!Row(Values(student, columns), widths, false, index))
                    {
                        if (first == index) throw new InvalidOperationException("A result row exceeds the printable area.");
                        break;
                    }
                    index++;
                }
            } while (index < report.Students.Length);
        }
    }

    private void Header(int page, int part, int parts, int count)
    {
        var right = Margin + width;
        Text("ExamGuardian", bold, Accent, Margin, 28);
        Text($"GROUP RESULTS    /    EXAM #{report.ExamId}", small, Muted, right, 28, true);
        y = 51;
        foreach (var line in Lines(report.Exam, title, width)) {
            Text(line, title, Ink, Margin, y);
            y += 27;
        }
        y += 4;
        foreach (var line in Lines("Group   " + report.Group, bold, width)) {
            Text(line, bold, Muted, Margin, y);
            y += 14;
        }
        y += 10;
        if (page == 1)
        {
            canvas.DrawRectangle(Paper, Margin, y, width, 54);
            var labels = new[] { "Students", "Accepted grades", "Average / 100" };
            string[] values = [report.Students.Length.ToString(), grades.Length.ToString(),
                grades.Length == 0 ? "—" : Number(grades.Average())];
            for (int i = 0; i < labels.Length; i++)
            {
                var x = Margin + width * i / labels.Length + 13;
                Text(labels[i], small, Muted, x, y + 7);
                Text(values[i], metric, i == 2 ? Accent : Ink, x, y + 21);
            }
            y += 68;
        }
        if (parts > 1)
        {
            Text($"Categories {part * MaxColumns + 1}–{part * MaxColumns + count}   ·   Part {part + 1} of {parts}", bold, Accent, Margin, y);
            y += 19;
        }
        Text("Latest attempt per student. Only accepted grades count toward the average. A dash means unavailable.", small, Muted, Margin, bottom + 8);
        Text(stamp, small, Muted, Margin, bottom + 26);
        Text($"Page {page}", bold, Ink, right, bottom + 25, true);
    }


    private double[] ColumnWidths(int count)
    {
        if (count == 0) return [width - 322, 116, 130, 76];
        var student = width > 600 ? 170 : 154;
        const int status = 101;
        var rest = width - student - status - 150;
        return new double[] { student, status }.Concat(Enumerable.Repeat(rest / count, count))
            .Concat([78d, 72d]).ToArray();
    }

    private static string[] Values(StudentResult student, string[] columns)
    {
        var marks = student.Grade.HasValue ? student.Categories : [];
        var total = marks.Length == 0 ? "—" : $"{marks.Sum(c => c.Earned)} / {marks.Sum(c => c.Maximum)}";
        return new[] { student.Name, student.Status }
            .Concat(columns.Select(name => marks.FirstOrDefault(c => c.Category == name) is { } mark
                ? $"{mark.Earned} / {mark.Maximum}" : "—"))
            .Concat([total, student.Grade is double grade ? Number(grade) : "—"]).ToArray();
    }

    private bool Row(string[] cells, double[] widths, bool header, int index)
    {
        var lines = cells.Select((value, i) => Lines(value, header || i == cells.Length - 1 ? bold : body, widths[i] - 18)).ToArray();
        var height = 12 + 13 * lines.Max(block => block.Count);
        if (y + height > bottom) return false;
        canvas.DrawRectangle(header ? Ink : index % 2 == 0 ? White : Paper, Margin, y, width, height);
        var x = Margin;
        for (int i = 0; i < cells.Length; i++)
        {
            var grade = i == cells.Length - 1;
            var right = i >= 2;
            var published = cells[^1] != "—";
            if (!header && grade && published) canvas.DrawRectangle(Tint, x, y, widths[i], height);
            var color = header ? White : grade && published ? Accent : i == 1 || cells[i] == "—" ? Muted : Ink;
            var top = y + (height - lines[i].Count * 13) / 2;
            foreach (var line in lines[i])
            {
                Text(line, header || grade ? bold : body, color, x + (right ? widths[i] - 9 : 9), top, right);
                top += 13;
            }
            x += widths[i];
        }
        y += height;
        return true;
    }

    private void Text(string text, XFont font, XBrush color, double x, double top, bool right = false)
    {
        if (right) x -= canvas.MeasureString(text, font).Width;
        canvas.DrawString(text, font, color, x, top + font.Size, XStringFormats.BaseLineLeft);
    }

    private List<string> Lines(string value, XFont font, double available)
    {
        var result = new List<string>();
        var line = "";
        foreach (var word in value.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries))
        {
            var next = line.Length == 0 ? word : line + " " + word;
            if (canvas.MeasureString(next, font).Width <= available) { line = next; continue; }
            if (line.Length != 0) result.Add(line);
            line = "";
            foreach (var ch in word.EnumerateRunes())
            {
                if (canvas.MeasureString(line + ch, font).Width > available) { result.Add(line); line = ""; }
                line += ch;
            }
        }
        result.Add(line);
        return result;
    }
}
