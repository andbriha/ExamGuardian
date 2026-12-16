using BusinessLogicLayer.Interfaces;
using BusinessLogicLayer.Services.Authentication;
using BusinessLogicLayer.Services.Exams;
using BusinessLogicLayer.Services.Proctoring;
using BusinessLogicLayer.Services.Sessions;
using BusinessLogicLayer.Services.Users;
using Microsoft.Extensions.DependencyInjection;

namespace BusinessLogicLayer;

public static class ServiceExtensions
{
    public static IServiceCollection AddBusinessDependencies(
        this IServiceCollection services)
    {
        return services
            .AddScoped<IAuthService, AuthService>()
            .AddScoped<IUserService, UserService>()

            .AddScoped<IExamService, ExamService>()
            .AddScoped<IExamSessionQueries, ExamSessionQueries>()
            .AddScoped<ISessionReviewService, SessionReviewService>()
            .AddScoped<IExamSessionService, ExamSessionService>()
            .AddScoped<IViolationAlertService, ViolationAlertService>();
    }
}
