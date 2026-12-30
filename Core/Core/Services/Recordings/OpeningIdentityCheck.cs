namespace Core.Services.Recordings;

/// <summary>Only a positive match can skip the second examiner review.</summary>
public sealed class OpeningIdentityCheck(HttpClient http, IConfiguration config)
{
    public async Task<bool> MatchesAsync(string reference, Guid student, byte[] photo, CancellationToken ct)
    {
        var url = config["AiService:InternalUrl"];
        var key = config["AiService:ApiKey"];
        if (string.IsNullOrWhiteSpace(url) || string.IsNullOrWhiteSpace(key)) return false;

        using var request = new HttpRequestMessage(HttpMethod.Post,
            $"{url.TrimEnd('/')}/internal/opening-check/{student:D}/{reference}");
        request.Headers.Add("X-Api-Key", key);
        request.Content = new ByteArrayContent(photo);
        request.Content.Headers.ContentType = new("image/jpeg");
        try
        {
            using var response = await http.SendAsync(request, ct);
            return response.StatusCode == System.Net.HttpStatusCode.NoContent;
        }
        catch (HttpRequestException) { return false; }
        catch (OperationCanceledException) when (!ct.IsCancellationRequested) { return false; }
    }
}
