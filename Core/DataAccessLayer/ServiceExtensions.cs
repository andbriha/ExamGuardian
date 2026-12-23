using DataAccessLayer.Data;
using DataAccessLayer.Interfaces;
using DataAccessLayer.Repositories;
using DataAccessLayer.Repositories.Interfaces;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;

namespace DataAccessLayer;

public static class ServiceExtensions
{
    public static IServiceCollection AddDataAccessDependencies(
        this IServiceCollection services,
        IConfiguration configuration)
    {
        var connectionString = configuration.GetConnectionString("DefaultConnection");

        if (string.IsNullOrWhiteSpace(connectionString))
            throw new InvalidOperationException("Connection string 'DefaultConnection' is not configured.");

        return services
            .AddCustomDbContext(connectionString)
            .AddRepositories();
    }

    private static IServiceCollection AddCustomDbContext(
        this IServiceCollection services,
        string connectionString)
    {
        var csb = new Npgsql.NpgsqlConnectionStringBuilder(connectionString);
        if (string.IsNullOrWhiteSpace(csb.Options))
            csb.Options = "-c lock_timeout=5000";
        else if (!csb.Options.Contains("lock_timeout", StringComparison.OrdinalIgnoreCase))
            csb.Options = csb.Options.TrimEnd() + " -c lock_timeout=5000";
        return services.AddDbContext<AppDbContext>(options =>
            options.UseNpgsql(csb.ConnectionString)
                   .ConfigureWarnings(w => w.Ignore(Microsoft.EntityFrameworkCore.Diagnostics.RelationalEventId.PendingModelChangesWarning)));
    }

    private static IServiceCollection AddRepositories(
        this IServiceCollection services)
    {
        return services
            .AddScoped<IUnitOfWork, UnitOfWork>()
            .AddScoped(typeof(IRepository<>), typeof(GenericRepository<>))
            .AddScoped<IUserRepository, UserRepository>()

            .AddScoped<IExamRepository, ExamRepository>()
            .AddScoped<IExamSessionRepository, ExamSessionRepository>()
            .AddScoped<IViolationAlertRepository, ViolationAlertRepository>();
    }
}