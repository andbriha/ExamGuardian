namespace Core.Services.Diagnostics;

internal static class DiagnosticsCommand
{
    // The caller sees only the aggregate response. Keep the internal key inside the API container.
    public static async Task<int> RunAsync()
    {
        using var handler = new HttpClientHandler { AllowAutoRedirect = false, UseProxy = false };
        using var client = new HttpClient(handler) { Timeout = TimeSpan.FromSeconds(5) };
        var key = Environment.GetEnvironmentVariable("AiService__ApiKey");
        if (string.IsNullOrWhiteSpace(key)) return 1;
        client.DefaultRequestHeaders.Add("X-Api-Key", key);
        try
        {
            var json = await client.GetStringAsync("http://127.0.0.1:8080/api/internal/diagnostics");
            Console.WriteLine(json);
            return 0;
        }
        catch (Exception ex) when (ex is HttpRequestException or OperationCanceledException)
        {
            Console.Error.WriteLine("Core diagnostics unavailable.");
            return 1;
        }
    }
}
