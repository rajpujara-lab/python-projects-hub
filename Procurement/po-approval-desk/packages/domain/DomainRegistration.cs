using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using PoDesk.Domain.Services;

namespace PoDesk.Domain;

public static class DomainRegistration
{
    public static IServiceCollection AddPoDomain(this IServiceCollection services, IConfiguration cfg)
    {
        var provider = cfg["Database:Provider"] ?? "Sqlite";
        var cs = cfg.GetConnectionString("Default") ?? "Data Source=podesk.db;Default Timeout=30";
        if (!provider.Equals("Postgres", StringComparison.OrdinalIgnoreCase))
        {
            var dir = Path.GetDirectoryName(Path.GetFullPath(new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder(cs).DataSource));
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
        }

        services.AddDbContextFactory<PoDbContext>(o =>
        {
            if (provider.Equals("Postgres", StringComparison.OrdinalIgnoreCase)) o.UseNpgsql(cs);
            else o.UseSqlite(cs);
        });
        services.AddScoped(sp => sp.GetRequiredService<IDbContextFactory<PoDbContext>>().CreateDbContext());

        services.TryAddSingleton(TimeProvider.System);
        services.Configure<EmailOptions>(cfg.GetSection("Email"));
        if ((cfg["Email:Mode"] ?? "file").Equals("smtp", StringComparison.OrdinalIgnoreCase)) services.TryAddSingleton<IEmailSender, SmtpEmailSender>();
        else services.TryAddSingleton<IEmailSender, FileEmailSender>();

        services.AddScoped<ActorContext>();
        services.AddScoped<UnitOfWork>();
        services.AddScoped<SequenceGenerator>();
        services.AddScoped<SettingsService>();
        services.AddScoped<AuditWriter>();
        services.AddScoped<Notifier>();
        services.AddScoped<UserDirectory>();
        services.AddScoped<BudgetService>();
        services.AddScoped<ApprovalService>();
        services.AddScoped<RequisitionService>();
        services.AddScoped<VendorService>();
        services.AddScoped<RfqService>();
        services.AddScoped<PurchaseOrderService>();
        services.AddScoped<ReceiptService>();
        services.AddScoped<InvoiceService>();
        services.AddScoped<ApprovalWorkflow>();
        services.AddScoped<AdminService>();
        services.AddSingleton<OutboxDispatcher>();
        return services;
    }

    /// <summary>Creates the schema, installs audit-immutability triggers, seeds settings (and optionally demo data).</summary>
    public static async Task InitializeDatabaseAsync(this IServiceProvider sp, bool seedDemo, CancellationToken ct = default)
    {
        await using var scope = sp.CreateAsyncScope();
        var db = scope.ServiceProvider.GetRequiredService<PoDbContext>();
        await db.Database.EnsureCreatedAsync(ct);

        if (db.Database.IsSqlite())
        {
            await db.Database.ExecuteSqlRawAsync("PRAGMA journal_mode=WAL;", ct);
            await db.Database.ExecuteSqlRawAsync("CREATE TRIGGER IF NOT EXISTS trg_audit_no_update BEFORE UPDATE ON AuditEntries BEGIN SELECT RAISE(ABORT, 'AuditEntries is append-only'); END;", ct);
            await db.Database.ExecuteSqlRawAsync("CREATE TRIGGER IF NOT EXISTS trg_audit_no_delete BEFORE DELETE ON AuditEntries BEGIN SELECT RAISE(ABORT, 'AuditEntries is append-only'); END;", ct);
        }
        else if (db.Database.IsNpgsql())
        {
            await db.Database.ExecuteSqlRawAsync("CREATE OR REPLACE FUNCTION audit_entries_immutable() RETURNS trigger AS $$ BEGIN RAISE EXCEPTION 'AuditEntries is append-only'; END; $$ LANGUAGE plpgsql;", ct);
            await db.Database.ExecuteSqlRawAsync("DROP TRIGGER IF EXISTS trg_audit_immutable ON \"AuditEntries\";", ct);
            await db.Database.ExecuteSqlRawAsync("CREATE TRIGGER trg_audit_immutable BEFORE UPDATE OR DELETE ON \"AuditEntries\" FOR EACH ROW EXECUTE FUNCTION audit_entries_immutable();", ct);
        }

        foreach (var (key, (value, desc)) in SettingsService.Defaults)
            if (!await db.Settings.AnyAsync(s => s.Key == key, ct))
                db.Settings.Add(new Entities.Setting { Key = key, Value = value, Description = desc });
        await db.SaveChangesAsync(ct);

        if (seedDemo) await DemoData.SeedAsync(db, scope.ServiceProvider.GetRequiredService<TimeProvider>(), ct);
    }
}
