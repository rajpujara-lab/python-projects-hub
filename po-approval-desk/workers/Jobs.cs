using PoDesk.Contracts;
using PoDesk.Domain;
using PoDesk.Domain.Services;

namespace PoDesk.Workers;

/// <summary>One pass of each background job; the hosted services call these on a timer and tests call them directly.</summary>
public static class Jobs
{
    public static async Task<(int Reminders, int ClosedRfqs)> RunSlaAndRfqOnceAsync(IServiceProvider sp, CancellationToken ct = default)
    {
        await using var scope = sp.CreateAsyncScope();
        var actor = scope.ServiceProvider.GetRequiredService<ActorContext>();
        actor.Email = "system:sla-worker";
        actor.Roles = ["system"];

        var uow = scope.ServiceProvider.GetRequiredService<UnitOfWork>();
        var approvals = scope.ServiceProvider.GetRequiredService<ApprovalService>();
        var rfqs = scope.ServiceProvider.GetRequiredService<RfqService>();
        var settings = scope.ServiceProvider.GetRequiredService<SettingsService>();

        var fraction = await settings.GetDecimalAsync(SettingKeys.ReminderFraction);
        var touched = await uow.RunAsync(async () => await approvals.ProcessSlaAsync(fraction), ct);
        var closed = await uow.RunAsync(async () => await rfqs.CloseDueAsync(), ct);
        return (touched, closed);
    }
}

public sealed class OutboxWorker(OutboxDispatcher dispatcher, ILogger<OutboxWorker> log) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        log.LogInformation("Outbox dispatcher started");
        while (!stoppingToken.IsCancellationRequested)
        {
            try
            {
                var sent = await dispatcher.DispatchBatchAsync(100, stoppingToken);
                if (sent == 0) await Task.Delay(TimeSpan.FromSeconds(2), stoppingToken);
            }
            catch (OperationCanceledException) { break; }
            catch (Exception ex)
            {
                log.LogError(ex, "Outbox loop failed");
                await Task.Delay(TimeSpan.FromSeconds(5), stoppingToken);
            }
        }
    }
}

public sealed class SlaWorker(IServiceProvider sp, ILogger<SlaWorker> log, IConfiguration cfg) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        var interval = TimeSpan.FromSeconds(cfg.GetValue("Workers:SlaIntervalSeconds", 60));
        log.LogInformation("SLA / RFQ worker started (every {Interval})", interval);
        while (!stoppingToken.IsCancellationRequested)
        {
            try
            {
                var (reminders, closed) = await Jobs.RunSlaAndRfqOnceAsync(sp, stoppingToken);
                if (reminders + closed > 0) log.LogInformation("SLA pass: {Reminders} reminder/escalations, {Closed} RFQs closed", reminders, closed);
                await Task.Delay(interval, stoppingToken);
            }
            catch (OperationCanceledException) { break; }
            catch (Exception ex)
            {
                log.LogError(ex, "SLA loop failed");
                await Task.Delay(TimeSpan.FromSeconds(10), stoppingToken);
            }
        }
    }
}
