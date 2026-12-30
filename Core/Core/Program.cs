using Core.Configuration;
using Core.Security;
using Core.Services.Recordings;
using BusinessLogicLayer.Security;
using BusinessLogicLayer.Services.Authentication;
using Microsoft.EntityFrameworkCore;
using Microsoft.AspNetCore.HttpOverrides;
using System.Threading.RateLimiting;
using System.Security.Claims;
using BusinessLogicLayer;
using Core.Seeding;
using DataAccessLayer;
using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.IdentityModel.Tokens;
using Microsoft.OpenApi.Models;
using Scalar.AspNetCore;
using System.Text;
using System.Security.Cryptography.X509Certificates;
using Microsoft.AspNetCore.DataProtection;

namespace Core;

public class Program
{
    public static void Main(string[] args)
    {
        if (args.Contains("--diagnostics"))
        {
            Environment.ExitCode = Services.Diagnostics.DiagnosticsCommand.RunAsync().GetAwaiter().GetResult();
            return;
        }
        if (args.Contains("--healthcheck")) {
            try { using var client = new HttpClient { Timeout = TimeSpan.FromSeconds(3) }; Environment.Exit(client.GetAsync("http://127.0.0.1:8080/health/ready").GetAwaiter().GetResult().IsSuccessStatusCode ? 0 : 1); }
            catch { Environment.Exit(1); }
            return;
        }
        var builder = WebApplication.CreateBuilder(args.Where(a => a is not ("--retention-preview" or "--retention-apply" or "--migrate")).ToArray());
        if (builder.Environment.IsProduction())
            builder.Configuration["Privacy:RequireExplicitConsent"] ??= "true";
        var connectionString = builder.Configuration.GetConnectionString("DefaultConnection");
        if (string.IsNullOrWhiteSpace(connectionString)) throw new InvalidOperationException("Database connection is required.");
        var jwtKey = builder.Configuration["Jwt:Key"];
        if (string.IsNullOrWhiteSpace(jwtKey) || jwtKey.Length < 32) throw new InvalidOperationException("Configure a random Jwt__Key of at least 32 characters.");
        if (string.IsNullOrWhiteSpace(builder.Configuration["Jwt:Issuer"]) || string.IsNullOrWhiteSpace(builder.Configuration["Jwt:Audience"])) throw new InvalidOperationException("JWT issuer and audience are required.");
        if (string.IsNullOrWhiteSpace(builder.Configuration["AiService:ApiKey"]) || builder.Configuration["AiService:ApiKey"]!.Length < 32) throw new InvalidOperationException("Configure AiService__ApiKey.");

        builder.Services.AddSingleton<Services.Diagnostics.ExamMetrics>();
        builder.Services.AddSingleton<DeviceReportBudget>();
        builder.Services.AddSingleton<StudentRequestBudget>();
        builder.Services.AddControllers();
        builder.Services.AddProblemDetails();
        builder.Services.Configure<ForwardedHeadersOptions>(options => {
            options.ForwardedHeaders = ForwardedHeaders.XForwardedFor | ForwardedHeaders.XForwardedProto;
            foreach (var proxy in builder.Configuration.GetSection("ForwardedHeaders:KnownProxies").Get<string[]>() ?? [])
                options.KnownProxies.Add(System.Net.IPAddress.Parse(proxy));
        });
        builder.Services.AddRateLimiter(options => {
            options.RejectionStatusCode = 429;
            options.AddPolicy("authentication", context => RateLimitPartition.GetFixedWindowLimiter(
                context.Connection.RemoteIpAddress?.ToString() ?? "unknown", _ => new FixedWindowRateLimiterOptions {
                    PermitLimit = builder.Configuration.GetValue<int?>("Security:AuthRequestsPerMinute") ?? 120,
                    Window = TimeSpan.FromMinutes(1), QueueLimit = 0
                }));
            options.AddPolicy("privacy-export", context => RateLimitPartition.GetFixedWindowLimiter(
                context.User?.FindFirst("sub")?.Value ?? context.Connection.RemoteIpAddress?.ToString() ?? "unknown",
                _ => new FixedWindowRateLimiterOptions {
                    PermitLimit = builder.Configuration.GetValue<int?>("Security:PrivacyExportsPerMinute") ?? 15,
                    Window = TimeSpan.FromMinutes(1), QueueLimit = 0
                }));
        });
        var keysPath = builder.Configuration["CredentialKeysPath"] ?? Path.Combine(builder.Environment.ContentRootPath, "state", "credential-keys");
        Directory.CreateDirectory(keysPath);
        if (!OperatingSystem.IsWindows())
        {
            try { File.SetUnixFileMode(keysPath, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
        var accessKeys = new AccessTokenKeys(Path.Combine(keysPath, "access"));
        builder.Services.AddSingleton(accessKeys);
        var dp = builder.Services.AddDataProtection().SetApplicationName("ExamGuardian").PersistKeysToFileSystem(new DirectoryInfo(keysPath));
        var dpCertPath = builder.Configuration["DataProtection:CertificatePath"];
        if (!string.IsNullOrWhiteSpace(dpCertPath))
        {
            var dpCert = X509CertificateLoader.LoadPkcs12FromFile(dpCertPath, builder.Configuration["DataProtection:CertificatePassword"]);
            dp.ProtectKeysWithCertificate(dpCert);
        }
        builder.Services.AddCors(options =>
        {
            options.AddPolicy("AllowAll", policy =>
            {
                var allowedOrigins = builder.Configuration.GetSection("Cors:AllowedOrigins").Get<string[]>();
                if (allowedOrigins != null && allowedOrigins.Length > 0)
                {
                    policy.WithOrigins(allowedOrigins)
                          .AllowAnyMethod()
                          .AllowAnyHeader()
                          .WithExposedHeaders("X-Reference-Source")
                          .AllowCredentials();
                }
                else
                {
                    if (builder.Environment.IsDevelopment()) policy.WithOrigins("http://localhost:4200").AllowAnyMethod().AllowAnyHeader().WithExposedHeaders("X-Reference-Source").AllowCredentials();
                }
            });
        });

        // ВИПРАВЛЕНО: Додаємо JWT Security Scheme в метадані OpenAPI для Scalar
        builder.Services.AddOpenApi(options =>
        {
            options.AddDocumentTransformer((document, context, cancellationToken) =>
            {
                document.Components ??= new OpenApiComponents();
                document.Components.SecuritySchemes.Add("Bearer", new OpenApiSecurityScheme
                {
                    Type = SecuritySchemeType.Http,
                    Scheme = "bearer",
                    BearerFormat = "JWT",
                    In = ParameterLocation.Header,
                    Description = "Enter JWT token"
                });

                document.SecurityRequirements = new List<OpenApiSecurityRequirement>
                {
                    new()
                    {
                        {
                            new OpenApiSecurityScheme
                            {
                                Reference = new OpenApiReference
                                {
                                    Type = ReferenceType.SecurityScheme,
                                    Id = "Bearer"
                                }
                            },
                            Array.Empty<string>()
                        }
                    }
                };
                return Task.CompletedTask;
            });
        });

        builder.Services.AddDataAccessDependencies(builder.Configuration);
        builder.Services.AddBusinessDependencies();
        builder.Services.AddExamGuardianApi();

        builder.Services.AddAuthentication(options =>
        {
            options.DefaultAuthenticateScheme = JwtBearerDefaults.AuthenticationScheme;
            options.DefaultChallengeScheme = JwtBearerDefaults.AuthenticationScheme;
        })
        .AddJwtBearer(options =>
        {
            options.TokenValidationParameters = new TokenValidationParameters
            {
                ValidateIssuer = true,
                ValidateAudience = true,
                ValidateLifetime = true,
                ValidateIssuerSigningKey = true,
                ValidIssuer = builder.Configuration["Jwt:Issuer"],
                ValidAudience = builder.Configuration["Jwt:Audience"],
                IssuerSigningKey = accessKeys.Key,
                ValidAlgorithms = [SecurityAlgorithms.RsaSha256],
                ClockSkew = TimeSpan.FromSeconds(5),
            };
            options.Events = new JwtBearerEvents {
                OnChallenge = context => {
                    if (context.HttpContext.Items.ContainsKey(typeof(DeviceReportBudget)))
                    {
                        context.HandleResponse();
                        context.Response.StatusCode = StatusCodes.Status429TooManyRequests;
                        context.Response.Headers.RetryAfter = "1";
                    }
                    return Task.CompletedTask;
                },
                OnTokenValidated = async context => {
                    var principal = context.Principal!;
                    if (!Guid.TryParse(principal.FindFirst("sid")?.Value, out var sid)) { context.Fail("Session required"); return; }
                    var http = context.HttpContext;
                    // Throttle only this endpoint after JWT verification but before the database lookup.
                    if (http.GetEndpoint()?.Metadata.GetMetadata<DeviceReportAttribute>() != null)
                    {
                        if (!http.RequestServices.GetRequiredService<DeviceReportBudget>().TryAcquire(SessionAccess.UserId(principal)))
                        {
                            http.Items[typeof(DeviceReportBudget)] = true;
                            context.Fail("Device report budget exhausted.");
                            return;
                        }
                    }
                    else if (principal.FindFirst(ClaimTypes.Role)?.Value == BusinessLogicLayer.Constants.SystemRoles.Student)
                    {
                        var studentLease = http.RequestServices.GetRequiredService<StudentRequestBudget>().TryAcquire(SessionAccess.UserId(principal));
                        if (studentLease is null)
                        {
                            http.Items[typeof(DeviceReportBudget)] = true;
                            context.Fail("Student request budget exhausted.");
                            return;
                        }
                        http.Response.RegisterForDispose(studentLease);
                    }
                    var db = http.RequestServices.GetRequiredService<DataAccessLayer.Data.AppDbContext>();
                    var session = await db.AuthSessions.AsNoTracking().Include(s => s.User).SingleOrDefaultAsync(s => s.Id == sid);
                    if (session is null || session.RevokedAt is not null || session.ExpiresAt <= DateTime.UtcNow || session.User.AnonymizedAt is not null ||
                        session.UserId != Core.Security.SessionAccess.UserId(principal) || session.CredentialStamp != AuthService.Hash(session.User.PasswordHash) ||
                        principal.FindFirst(ClaimTypes.Role)?.Value != session.User.Role) context.Fail("Session revoked");
                }
            };
        });

        builder.Services.AddScoped<CheckInPhotos>();
        builder.Services.AddHttpClient<OpeningIdentityCheck>(client => client.Timeout = TimeSpan.FromSeconds(7))
            .ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler { AllowAutoRedirect = false });
        var app = builder.Build();

        var purgeExamIndex = Array.IndexOf(args, "--purge-exam-media");
        if (purgeExamIndex >= 0) {
            if (purgeExamIndex + 1 >= args.Length || !int.TryParse(args[purgeExamIndex + 1], out var purgeExamId) || purgeExamId <= 0)
                throw new ArgumentException("Usage: dotnet Api.dll --purge-exam-media <examId> [--apply]");
            var applyExamPurge = args.Contains("--apply") || args.Contains("--retention-apply");
            using var scope = app.Services.CreateScope();
            scope.ServiceProvider.GetRequiredService<RetentionMaintenance>().PurgeExamAsync(purgeExamId, applyExamPurge).GetAwaiter().GetResult();
            return;
        }

        if (args.Contains("--retention-preview") || args.Contains("--retention-apply")) {
            using var scope=app.Services.CreateScope();
            scope.ServiceProvider.GetRequiredService<RetentionMaintenance>().RunAsync(args.Contains("--retention-apply")).GetAwaiter().GetResult();
            return;
        }

        DbInitializer.Initialize(app.Services, args.Contains("--migrate"));
        if (args.Contains("--migrate")) return;

        if (app.Environment.IsDevelopment())
        {
            app.MapOpenApi();
            app.MapScalarApiReference();
        }

        app.UseExceptionHandler(new Microsoft.AspNetCore.Builder.ExceptionHandlerOptions
        {
            StatusCodeSelector = error => error switch
            {
                Microsoft.AspNetCore.Http.BadHttpRequestException bad => bad.StatusCode,
                Npgsql.PostgresException { SqlState: "55P03" } => StatusCodes.Status503ServiceUnavailable,
                _ => StatusCodes.Status500InternalServerError
            }
        });
        app.UseForwardedHeaders();
        app.UseRateLimiter();
        app.MapGet("/.well-known/jwks.json", () => Results.Ok(accessKeys.PublicJwks()));
        if (builder.Configuration.GetValue<bool>("Https:Redirect")) app.UseHttpsRedirection();
        app.UseCors("AllowAll");
        app.UseAuthentication();
        app.UseAuthorization();
        var metrics = app.Services.GetRequiredService<Services.Diagnostics.ExamMetrics>();
        app.Use(metrics.MeasureAsync);
        app.MapControllers();
        app.MapGet("/health/ready", async (DataAccessLayer.Data.AppDbContext db) =>
            await db.Database.CanConnectAsync() ? Results.Ok(new { ready = true }) : Results.StatusCode(503));
        app.Run();
    }
}
