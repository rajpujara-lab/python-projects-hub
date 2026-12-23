using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging.Abstractions;
using PoDesk.Contracts;
using PoDesk.Domain;
using PoDesk.Domain.Entities;
using PoDesk.Domain.Services;
using PoDesk.Workers;

namespace PoDesk.Tests;

public class WorkerTests(ApiFactory factory) : IClassFixture<ApiFactory>
{
    private readonly Api _api = new(factory);

    private sealed class FailingEmail : IEmailSender
    {
        public Task SendAsync(string to, string subject, string body, CancellationToken ct) => throw new InvalidOperationException("smtp down");
    }

    [Fact]
    public async Task Outbox_messages_are_delivered_after_commit_and_only_once()
    {
        var cc = await _api.CostCenter("ENG-001");
        var pr = await _api.SubmitPr("ram.requester", (await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "Notify me", "Office", Api.Line("x", 1, 1_000m)))).Id);

        // Written in the same transaction as the submit, but nothing is delivered yet.
        var pending = await factory.WithDbAsync(db => db.Outbox.Where(o => o.Status == OutboxStatus.Pending && o.Subject.Contains(pr.Number)).ToListAsync());
        Assert.Contains(pending, o => o.Channel == OutboxChannel.InApp);
        Assert.Contains(pending, o => o.Channel == OutboxChannel.Email);
        Assert.DoesNotContain(await _api.Get<List<NotificationDto>>("hari.dept", "/api/v1/notifications"), n => n.Title.Contains(pr.Number));

        Assert.True(await factory.DispatchOutboxAsync() > 0);
        var inbox = await _api.Get<List<NotificationDto>>("hari.dept", "/api/v1/notifications");
        Assert.Contains(inbox, n => n.Title.Contains(pr.Number));
        Assert.True(Directory.GetFiles(factory.MailDir).Length > 0);

        var count = inbox.Count;
        await factory.DispatchOutboxAsync();
        Assert.Equal(count, (await _api.Get<List<NotificationDto>>("hari.dept", "/api/v1/notifications")).Count);
        Assert.Empty(await factory.WithDbAsync(db => db.Outbox.Where(o => o.Status == OutboxStatus.Pending && o.Subject.Contains(pr.Number)).ToListAsync()));
    }

    [Fact]
    public async Task Rolled_back_changes_never_leave_notifications_or_audit_rows_behind()
    {
        var eng = (await _api.Get<List<DepartmentDto>>("admin", "/api/v1/departments")).Single(d => d.Code == "ENG");
        var cc = await _api.PostOk<CostCenterDto>("admin", "/api/v1/cost-centers", new CostCenterRequest("ENG-TINY", "Tiny", eng.Id));
        await _api.PostOk<BudgetDto>("admin", "/api/v1/budgets", new BudgetRequest(cc.Id, "Tiny", DateTime.UtcNow.AddDays(-1), DateTime.UtcNow.AddYears(1), 1_000m));
        var pr = await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "Too expensive", "Office", Api.Line("x", 1, 5_000m)));

        var outbox = await factory.WithDbAsync(db => db.Outbox.CountAsync());
        var audit = await factory.WithDbAsync(db => db.AuditEntries.CountAsync());
        await Api.Fail(await _api.Post("ram.requester", $"/api/v1/requisitions/{pr.Id}/submit"), 409, "insufficient_budget");

        Assert.Equal(outbox, await factory.WithDbAsync(db => db.Outbox.CountAsync()));
        Assert.Equal(audit, await factory.WithDbAsync(db => db.AuditEntries.CountAsync()));
        var after = await _api.Get<PrDto>("ram.requester", $"/api/v1/requisitions/{pr.Id}");
        Assert.Equal(PrStatus.Draft, after.Status);
        Assert.Empty(after.Approvals);
        Assert.Equal(0m, (await _api.Budget("ENG-TINY")).Reserved);
    }

    [Fact]
    public async Task Failed_deliveries_back_off_and_end_in_the_dead_letter_state()
    {
        var cc = await _api.CostCenter("ENG-001");
        var pr = await _api.SubmitPr("ram.requester", (await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "Dead letter", "Office", Api.Line("x", 1, 1_000m)))).Id);
        var dispatcher = new OutboxDispatcher(factory.Services.GetRequiredService<IDbContextFactory<PoDbContext>>(), new FailingEmail(), factory.Clock, NullLogger<OutboxDispatcher>.Instance);

        for (var i = 0; i < OutboxDispatcher.MaxAttempts; i++)
        {
            await dispatcher.DispatchBatchAsync();
            factory.Clock.Advance(TimeSpan.FromHours(2));
        }

        var dead = await factory.WithDbAsync(db => db.Outbox.Where(o => o.Status == OutboxStatus.DeadLetter && o.Subject.Contains(pr.Number)).ToListAsync());
        Assert.NotEmpty(dead);
        Assert.All(dead, m => { Assert.Equal(OutboxDispatcher.MaxAttempts, m.Attempts); Assert.Contains("smtp down", m.LastError); });
        var listed = await _api.Get<List<OutboxDto>>("admin", "/api/v1/outbox?status=DeadLetter");
        Assert.Contains(listed, o => o.Status == OutboxStatus.DeadLetter);
    }

    [Fact]
    public async Task Sla_timers_send_a_reminder_then_escalate_overdue_approvals()
    {
        var cc = await _api.CostCenter("ENG-001");
        var pr = await _api.SubmitPr("ram.requester", (await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "Slow approver", "Office", Api.Line("x", 1, 1_000m)))).Id);
        var step = pr.Approvals.Single();
        Assert.Equal(24, (step.DueAt!.Value - factory.Clock.GetUtcNow().UtcDateTime).TotalHours, 0.1);

        factory.Clock.Advance(TimeSpan.FromHours(19));             // 75% of 24h has elapsed
        var reminder = await Jobs.RunSlaAndRfqOnceAsync(factory.Services);
        Assert.True(reminder.Reminders >= 1);
        Assert.Contains(await factory.WithDbAsync(db => db.Outbox.Where(o => o.Topic == "approval.reminder").ToListAsync()), o => o.Subject.Contains(pr.Number));
        var again = await Jobs.RunSlaAndRfqOnceAsync(factory.Services);         // reminders are sent only once
        Assert.Equal(0, again.Reminders);

        factory.Clock.Advance(TimeSpan.FromHours(6));              // 25h > SLA
        await Jobs.RunSlaAndRfqOnceAsync(factory.Services);
        var s = (await _api.Get<PrDto>("ram.requester", $"/api/v1/requisitions/{pr.Id}")).Approvals.Single();
        Assert.Equal(1, s.EscalationLevel);
        Assert.Equal(Roles.FinanceApprover, s.EscalatedToRole);
        Assert.Contains(await factory.WithDbAsync(db => db.Outbox.Where(o => o.Topic == "approval.escalated").ToListAsync()), o => o.Subject.Contains(pr.Number));
        var audit = await _api.Get<PagedResult<AuditDto>>("anil.auditor", $"/api/v1/audit?entityId={step.Id}");
        Assert.Contains(audit.Items, a => a.Action == "approval.sla_escalated" && a.ActorEmail == "system:sla-worker");

        // The escalation target can now decide the overdue step.
        await _api.PostOk<ApprovalStepDto>("fiona.finance", $"/api/v1/approvals/steps/{step.Id}/approve");
        Assert.Equal(PrStatus.Approved, (await _api.Get<PrDto>("ram.requester", $"/api/v1/requisitions/{pr.Id}")).Status);
    }
}
