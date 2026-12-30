using Core.BackgroundWorkers;
using Core.Documents;
using Core.Exports;
using Core.Importing.Qti;
using Core.Importing.Students;
using Core.Security;
using Core.Services.Privacy;
using Core.Services.Recordings;
using Core.Services.Sessions;

namespace Core.Configuration;

internal static class ApiServices
{
    public static void AddExamGuardianApi(this IServiceCollection services)
    {
        services.AddScoped<SessionAccess>();
        services.AddSingleton<LobbyPresence>();
        services.AddScoped<RosterAccess>();
        services.AddSingleton<IssuedCredentials>();
        services.AddSingleton<MediaLinkSigner>();
        services.AddSingleton<AdmissionValidator>();
        services.AddSingleton<AttemptTokens>();
#if EXAMGUARDIAN_DEVELOPMENT
        services.AddSingleton<Core.Development.DevelopmentAdmission>();
#endif

        services.AddSingleton<AttemptPolicyCache>();
        services.AddHostedService<DeadlineWorker>();
        services.AddHostedService<RetentionWorker>();
        services.AddSingleton<VideoInspector>();
        services.AddSingleton<RecordingStorage>();
        services.AddSingleton<RecordingChecklistService>();
        services.AddScoped<RecordingService>();
        services.AddScoped<RetentionMaintenance>();
        services.AddScoped<DataAccessAuditService>();
        services.AddScoped<StudentPrivacyService>();

        services.AddScoped<RosterImportService>();
        services.AddTransient<IQtiItemParser, ChoiceItemParser>();
        services.AddTransient<QtiPackageReader>();
        services.AddScoped<GroupResultsService>();
        services.AddScoped<GradeExportService>();
        services.AddScoped<GroupCredentialsService>();
        services.AddSingleton<GroupPdfWriter>();
        PdfSharp.Fonts.GlobalFontSettings.FontResolver = new DocumentFonts();
    }
}
