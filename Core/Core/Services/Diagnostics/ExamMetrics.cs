using System.Diagnostics;
using Microsoft.AspNetCore.Mvc.Controllers;

namespace Core.Services.Diagnostics;

// Only these operations are measured. No paths, student IDs, request bodies or tokens are retained.
public sealed class ExamMetrics
{
    private readonly Dictionary<string, Operation> operations = new()
    {
        ["start"] = new(), ["answers"] = new(), ["submit"] = new(),
        ["upload"] = new(), ["finalize"] = new(), ["timeline"] = new()
    };

    private static string? OperationName(ControllerActionDescriptor? action) =>
        (action?.ControllerName, action?.ActionName) switch
        {
            ("ExamSessions", "Start") => "start",
            ("ExamSessions", "SaveAnswers") => "answers",
            ("Exams", "Submit") => "submit",
            ("VideoUpload", "UploadChunk") => "upload",
            ("VideoUpload", "FinalizeEvidence") => "finalize",
            ("Timeline", "Store") => "timeline",
            _ => null
        };

    public async Task MeasureAsync(HttpContext context, RequestDelegate next)
    {
        var name = OperationName(context.GetEndpoint()?.Metadata.GetMetadata<ControllerActionDescriptor>());
        if (name is null)
        {
            await next(context);
            return;
        }

        var operation = operations[name];
        var start = Stopwatch.GetTimestamp();
        operation.Enter();
        var status = 500;
        try
        {
            await next(context);
            status = context.Response.StatusCode;
        }
        catch (OperationCanceledException) when (context.RequestAborted.IsCancellationRequested)
        {
            status = 499;
            throw;
        }
        finally
        {
            operation.Record(Stopwatch.GetElapsedTime(start).TotalMilliseconds, status);
        }
    }

    public object Snapshot() => new
    {
        uptimeSeconds = (long)Stopwatch.GetElapsedTime(started).TotalSeconds,
        workingSetMiB = Math.Round(Environment.WorkingSet / 1048576.0, 1),
        managedMiB = Math.Round(GC.GetTotalMemory(false) / 1048576.0, 1),
        operations = operations.ToDictionary(pair => pair.Key, pair => pair.Value.Snapshot())
    };

    private readonly long started = Stopwatch.GetTimestamp();

    private sealed class Operation
    {
        private readonly double[] durations = new double[512];
        private int active, peakActive;
        private long completed, clientErrors, serverErrors, throttled;

        public void Enter()
        {
            lock (durations) peakActive = Math.Max(peakActive, ++active);
        }

        public void Record(double elapsed, int status)
        {
            lock (durations)
            {
                active--;
                durations[completed++ % durations.Length] = elapsed;
                if (status >= 500) serverErrors++;
                else if (status >= 400) clientErrors++;
                if (status == 429) throttled++;
            }
        }

        public object Snapshot()
        {
            lock (durations)
            {
                var recent = durations[..(int)Math.Min(completed, durations.Length)];
                Array.Sort(recent);
                double? Percentile(double fraction) => recent.Length == 0 ? null
                    : Math.Round(recent[(int)Math.Ceiling(fraction * recent.Length) - 1], 2);
                return new { completed, active, peakActive, clientErrors, serverErrors, throttled,
                    samples = recent.Length, p50Ms = Percentile(.5), p95Ms = Percentile(.95) };
            }
        }
    }
}
