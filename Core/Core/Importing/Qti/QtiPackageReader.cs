using System.IO.Compression;
using System.Xml;
using System.Xml.Linq;
namespace Core.Importing.Qti;

public sealed class QtiPackageReader(IEnumerable<IQtiItemParser> parsers)
{
    public object Read(MemoryStream input, string filename)
    {
        var questions = new List<ImportedQuestion>();
        var issues = new List<ImportIssue>();
        try
        {
            input.Position = 0;
            if (Path.GetExtension(filename).Equals(".xml", StringComparison.OrdinalIgnoreCase))
                AddItem(ReadXml(input), filename);
            else if (Path.GetExtension(filename).Equals(".zip", StringComparison.OrdinalIgnoreCase))
            {
                using var zip = new ZipArchive(input, ZipArchiveMode.Read);
                if (zip.Entries.Count > 1000 || zip.Entries.Sum(e => e.Length) > 25L * 1024 * 1024)
                    throw new InvalidDataException("Packages are limited to 1,000 files and 25 MB after extraction.");
                if (zip.Entries.Any(e => !SafePath(e.FullName)) || zip.Entries.Select(e => e.FullName).Distinct().Count() != zip.Entries.Count)
                    throw new InvalidDataException("The package contains unsafe or duplicate paths.");
                var manifest = zip.GetEntry("imsmanifest.xml") ?? throw new InvalidDataException("The ZIP file is missing imsmanifest.xml.");
                using var manifestStream = manifest.Open();
                var doc = ReadXml(manifestStream);
                XNamespace cp = "http://www.imsglobal.org/xsd/imscp_v1p1";
                if (doc.Root?.Name != cp + "manifest" || doc.Descendants().Attributes(XNamespace.Xml + "base").Any())
                    throw new InvalidDataException("Unsupported manifest or xml:base.");
                var resources = doc.Descendants(cp + "resource").Where(e => ((string?)e.Attribute("type"))?.StartsWith("imsqti_item_xmlv2p", StringComparison.Ordinal) == true).ToList();
                if (resources.Count is 0 or > 500) throw new InvalidDataException("Provide 1–500 QTI 2.x assessmentItem resources.");
                foreach (var resource in resources)
                {
                    var href = (string?)resource.Attribute("href") ?? "";
                    if (!SafePath(href)) throw new InvalidDataException("Invalid manifest reference.");
                    var entry = zip.GetEntry(href);
                    if (entry is null) { issues.Add(new(href, "A file listed in the manifest is missing.")); continue; }
                    using var itemStream = entry.Open();
                    try { AddItem(ReadXml(itemStream), href); }
                    catch (XmlException) { issues.Add(new(href, "Invalid or unsafe XML.")); }
                }
            }
            else throw new InvalidDataException("Choose an XML or ZIP file.");
            return new { questions, issues, canImport = questions.Count > 0 && issues.Count == 0,
                notice = "QTI 2.1/2.2 imports plain text questions in manifest order with one correct answer and one point using match_correct. Option order is preserved. Configure scheduling and exam rules in the builder." };
        }
        catch (XmlException ex) { throw new InvalidDataException("Invalid or unsafe XML.", ex); }

        void AddItem(XDocument doc, string name)
        {
            try { questions.Add((parsers.FirstOrDefault(p => p.CanParse(doc)) ?? throw new InvalidDataException("Unsupported QTI question type.")).Parse(doc)); }
            catch (InvalidDataException ex) { issues.Add(new(name, ex.Message)); }
        }
    }

    private static bool SafePath(string path) => !string.IsNullOrWhiteSpace(path) &&
        !path.StartsWith('/') && !path.Contains('\\') && !path.Contains(':') && !path.Contains('%') &&
        !path.Split('/').Any(s => s is ".." or ".");

    private static XDocument ReadXml(Stream stream)
    {
        using var reader = XmlReader.Create(stream, new XmlReaderSettings {
            DtdProcessing = DtdProcessing.Prohibit, XmlResolver = null, MaxCharactersInDocument = 2 * 1024 * 1024 });
        return XDocument.Load(reader);
    }

}
