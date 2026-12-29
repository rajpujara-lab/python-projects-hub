using System.Net;
using System.Net.Mail;
using System.Text.Json;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Logging;
using PoDesk.Contracts;
using PoDesk.Domain.Entities;

namespace PoDesk.Domain.Services;

public sealed class EmailOptions
{
    /// <summary>"file" writes .json mails to <see cref="Directory"/>; "smtp" sends through <see cref="Host"/>.</summary>
    public string Mode { get; set; } = "file";
    public string Directory { get; set; } = "outbox-mail";
    public string Host { get; set; } = "localhost";
    public int Port { get; set; } = 25;
    public string From { get; set; } = "po-desk@podesk.local";
    public string? User { get; set; }
    public string? Password { get; set; }
    public bool UseSsl { get; set; }
}

public interface IEmailSender
{
    Task SendAsync(string to, string subject, string body, CancellationToken ct);
}

public sealed class FileEmailSender(Microsoft.Extensions.Options.IOptions<EmailOptions> options) : IEmailSender
{
    public async Task SendAsync(string to, string subject, string body, CancellationToken ct)
    {
        var dir = options.Value.Directory;
        System.IO.Directory.CreateDirectory(dir);
        var file = Path.Combine(dir, $"{DateTime.UtcNow:yyyyMMddHHmmssfff}-{Guid.NewGuid():N}.json");
        await File.WriteAllTextAsync(file, JsonSerializer.Serialize(new { to, subject, body, from = options.Value.From }), ct);
    }
}

public sealed class SmtpEmailSender(Microsoft.Extensions.Options.IOptions<EmailOptions> options) : IEmailSender
{
    public async Task SendAsync(string to, string subject, string body, CancellationToken ct)
    {
        var o = options.Value;
        using var client = new SmtpClient(o.Host, o.Port) { EnableSsl = o.UseSsl };
        if (!string.IsNullOrEmpty(o.User)) client.Credentials = new NetworkCredential(o.User, o.Password);
        using var msg = new MailMessage(o.From, to, subject, body);
        await client.SendMailAsync(msg, ct);
    }
}

/// <summary>
/// Transactional-outbox consumer. Messages were committed together with the business change, so rolled-back work never notifies.
/// Rows are claimed with an optimistic Version check (safe with many workers), delivered, then marked sent. Failures back off
/// exponentially and dead-letter after <see cref="MaxAttempts"/>. In-app delivery is idempotent (unique OutboxMessageId).
/// </summary>
public sealed class OutboxDispatcher(IDbContextFactory<PoDbContext> factory, IEmailSender email, TimeProvider clock, ILogger<OutboxDispatcher> log)
{
    public const int MaxAttempts = 5;

    public async Task<int> DispatchBatchAsync(int batchSize = 50, CancellationToken ct = default)
    {
        await using var db = await factory.CreateDbContextAsync(ct);
        var now = clock.GetUtcNow().UtcDateTime;
        var candidates = await db.Outbox.AsNoTracking()
            .Where(m => m.Status == OutboxStatus.Pending && m.AvailableAt <= now && (m.LockedUntil == null || m.LockedUntil < now))
            .OrderBy(m => m.CreatedAt).Take(batchSize).ToListAsync(ct);

        var sent = 0;
        foreach (var m in candidates)
        {
            var claimed = await db.Outbox
                .Where(x => x.Id == m.Id && x.Version == m.Version && x.Status == OutboxStatus.Pending && (x.LockedUntil == null || x.LockedUntil < now))
                .ExecuteUpdateAsync(s => s.SetProperty(x => x.LockedUntil, now.AddMinutes(2)).SetProperty(x => x.Version, x => x.Version + 1), ct);
            if (claimed == 0) continue;

            try
            {
                await DeliverAsync(db, m, now, ct);
                sent++;
            }
            catch (Exception ex)
            {
                log.LogWarning(ex, "Outbox message {Id} failed (attempt {Attempt})", m.Id, m.Attempts + 1);
                var attempts = m.Attempts + 1;
                var dead = attempts >= MaxAttempts;
                var next = now.AddSeconds(Math.Min(3600, 30 * Math.Pow(2, attempts)));
                var error = ex.Message.Length > 500 ? ex.Message[..500] : ex.Message;
                await db.Outbox.Where(x => x.Id == m.Id).ExecuteUpdateAsync(s => s
                    .SetProperty(x => x.Attempts, attempts)
                    .SetProperty(x => x.LastError, error)
                    .SetProperty(x => x.LockedUntil, (DateTime?)null)
                    .SetProperty(x => x.AvailableAt, next)
                    .SetProperty(x => x.Status, dead ? OutboxStatus.DeadLetter : OutboxStatus.Pending)
                    .SetProperty(x => x.Version, x => x.Version + 2), CancellationToken.None);
            }
        }
        return sent;
    }

    private async Task DeliverAsync(PoDbContext db, OutboxMessage m, DateTime now, CancellationToken ct)
    {
        if (m.Channel == OutboxChannel.Email)
        {
            if (string.IsNullOrWhiteSpace(m.RecipientEmail)) throw new InvalidOperationException("No recipient email.");
            await email.SendAsync(m.RecipientEmail, m.Subject, m.Body, ct);
        }

        await using var tx = await db.Database.BeginTransactionAsync(ct);
        if (m.Channel == OutboxChannel.InApp && m.RecipientUserId is { } uid
            && !await db.Notifications.AnyAsync(n => n.OutboxMessageId == m.Id, ct))
        {
            db.Notifications.Add(new Notification { UserId = uid, OutboxMessageId = m.Id, Title = m.Subject, Body = m.Body, Link = m.Link, CreatedAt = now });
            await db.SaveChangesAsync(ct);
        }
        await db.Outbox.Where(x => x.Id == m.Id).ExecuteUpdateAsync(s => s
            .SetProperty(x => x.Status, OutboxStatus.Sent)
            .SetProperty(x => x.ProcessedAt, now)
            .SetProperty(x => x.LockedUntil, (DateTime?)null)
            .SetProperty(x => x.Attempts, m.Attempts + 1), ct);
        await tx.CommitAsync(ct);
        db.ChangeTracker.Clear();
    }
}
