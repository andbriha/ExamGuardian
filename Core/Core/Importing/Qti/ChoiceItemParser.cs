using System.Xml.Linq;
namespace Core.Importing.Qti;

public sealed class ChoiceItemParser : IQtiItemParser
{
    public bool CanParse(XDocument doc) => doc.Descendants().Any(e => e.Name.LocalName == "choiceInteraction");
    public ImportedQuestion Parse(XDocument doc)
    {
        var root = doc.Root ?? throw new InvalidDataException("Empty XML file.");
        var ns = root.Name.Namespace;
        if (root.Name.LocalName != "assessmentItem" || ns.NamespaceName is not
            ("http://www.imsglobal.org/xsd/imsqti_v2p1" or "http://www.imsglobal.org/xsd/imsqti_v2p2"))
            throw new InvalidDataException("Use a QTI 2.1 or 2.2 assessmentItem. Versions 1.2 and 3.0 are unsupported.");
        if ((string?)root.Attribute("adaptive") is "true" or "1" || (root.Elements(ns + "templateDeclaration").Any() || root.Elements(ns + "templateProcessing").Any()))
            throw new InvalidDataException("Adaptive and template questions are unsupported.");
        var body = root.Element(ns + "itemBody") ?? throw new InvalidDataException("Missing itemBody.");
        var interactions = body.Descendants().Where(e => e.Name.LocalName.EndsWith("Interaction")).ToList();
        if (interactions.Count != 1 || interactions[0].Name != ns + "choiceInteraction" || (string?)interactions[0].Attribute("maxChoices") != "1")
            throw new InvalidDataException("Use one choiceInteraction with maxChoices=1.");
        var choice = interactions[0];
        var allowed = new HashSet<string> { "itemBody", "choiceInteraction", "prompt", "simpleChoice", "p", "div", "span", "br", "strong", "em", "b", "i", "u", "ul", "ol", "li" };
        if (body.DescendantsAndSelf().Any(e => !allowed.Contains(e.Name.LocalName) || e.Name.Namespace != ns || e.Attributes().Any(a => a.Name.LocalName is "templateIdentifier" or "templateId" or "showHide")))
            throw new InvalidDataException("Convert media, formulas, links and conditional content to plain text.");
        var declarations = root.Elements(ns + "responseDeclaration").ToList();
        var declaration = declarations.FirstOrDefault();
        if (declarations.Count != 1 || (string?)declaration?.Attribute("identifier") != "RESPONSE" ||
            (string?)choice.Attribute("responseIdentifier") != "RESPONSE" ||
            (string?)declaration?.Attribute("cardinality") != "single" || (string?)declaration?.Attribute("baseType") != "identifier")
            throw new InvalidDataException("Use a single RESPONSE declaration of type identifier with single cardinality.");
        var values = declaration!.Element(ns + "correctResponse")?.Elements(ns + "value").Select(e => e.Value.Trim()).ToArray() ?? [];
        var options = choice.Elements(ns + "simpleChoice").ToList();
        var ids = options.Select(e => (string?)e.Attribute("identifier") ?? "").ToArray();
        if (values.Length != 1 || options.Count is < 2 or > 10 || ids.Any(string.IsNullOrWhiteSpace) || ids.Distinct().Count() != ids.Length || !ids.Contains(values[0]))
            throw new InvalidDataException("Provide 2–10 distinct options and one correct answer.");
        var processing = root.Element(ns + "responseProcessing");
        var template = (string?)processing?.Attribute("template") ?? "";
        if (processing is null || processing.HasElements || !new[] {
            "http://www.imsglobal.org/question/qti_v2p1/rptemplates/match_correct",
            "http://www.imsglobal.org/question/qti_v2p2/rptemplates/match_correct" }.Contains(template))
            throw new InvalidDataException("Use standard match_correct scoring for one point. Partial credit and custom responseProcessing are unsupported.");
        var textBody = new XElement(body);
        textBody.Descendants(ns + "simpleChoice").Remove();
        static string Text(XElement element) => string.Join(" ", element.DescendantNodes().OfType<XText>().Select(t => t.Value.Trim()).Where(t => t.Length > 0));
        var text = Text(textBody); var answers = options.Select(Text).ToArray();
        if (string.IsNullOrWhiteSpace(text) || answers.Any(string.IsNullOrWhiteSpace)) throw new InvalidDataException("Enter text for the question and every option.");
        return new(text, 1, Array.IndexOf(ids, values[0]), answers);
    }
}
