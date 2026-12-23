using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.Data.Sqlite;
using Microsoft.EntityFrameworkCore;
using Npgsql;
using PoDesk.Contracts;
using PoDesk.Domain.Entities;

namespace PoDesk.Domain;

public class DomainException(string code, string message, int status = 422) : Exception(message)
{
    public string Code { get; } = code;
    public int Status { get; } = status;

    public static DomainException NotFound(string what, object? id = null) => new("not_found", $"{what} not found{(id is null ? "" : $": {id}")}.", 404);
    public static DomainException Forbidden(string code, string message) => new(code, message, 403);
    public static DomainException Conflict(string code, string message) => new(code, message, 409);
    public static DomainException Invalid(string code, string message) => new(code, message, 422);
    public static DomainException BadRequest(string message) => new("bad_request", message, 400);
}

/// <summary>Who is performing the current operation. Filled by the HTTP pipeline (or by a worker as the system actor).</summary>
public sealed class ActorContext
{
    public Guid? UserId { get; set; }
    public string Email { get; set; } = "system";
    public Guid? VendorId { get; set; }
    public HashSet<string> Roles { get; set; } = [];
    public string? Ip { get; set; }
    public string RequestId { get; set; } = Guid.NewGuid().ToString("N");

    public bool IsAuthenticated => UserId.HasValue;
    public Guid RequireUserId() => UserId ?? throw new DomainException("unauthorized", "Authentication required.", 401);
    public bool InRole(string role) => Roles.Contains(role);
    public bool InAnyRole(params string[] roles) => roles.Any(Roles.Contains);

    public void RequireRole(params string[] roles)
    {
        if (!InAnyRole(roles)) throw DomainException.Forbidden("rbac_denied", $"Requires one of roles: {string.Join(", ", roles)}.");
    }

    public static ActorContext System(string name = "system") => new() { Email = name, Roles = ["system"] };
}

public static class Money
{
    public static decimal Round(decimal v) => Math.Round(v, 2, MidpointRounding.AwayFromZero);
}

public static class PasswordHasher
{
    public static string Hash(string password)
    {
        var salt = RandomNumberGenerator.GetBytes(16);
        var hash = Rfc2898DeriveBytes.Pbkdf2(password, salt, 100_000, HashAlgorithmName.SHA256, 32);
        return $"v1.{Convert.ToBase64String(salt)}.{Convert.ToBase64String(hash)}";
    }

    public static bool Verify(string password, string stored)
    {
        var parts = stored.Split('.');
        if (parts.Length != 3 || parts[0] != "v1") return false;
        var salt = Convert.FromBase64String(parts[1]);
        var expected = Convert.FromBase64String(parts[2]);
        var actual = Rfc2898DeriveBytes.Pbkdf2(password, salt, 100_000, HashAlgorithmName.SHA256, 32);
        return CryptographicOperations.FixedTimeEquals(actual, expected);
    }
}

/// <summary>
/// Runs a unit of work in one database transaction and retries it on optimistic-concurrency conflicts
/// (stale Version token), SQLite busy/snapshot errors and PostgreSQL serialization failures.
/// </summary>
public sealed class UnitOfWork(PoDbContext db)
{
    public async Task<T> RunAsync<T>(Func<Task<T>> work, CancellationToken ct = default, int maxAttempts = 40)
    {
        if (db.Database.CurrentTransaction is not null)
        {
            var r = await work();
            await db.SaveChangesAsync(ct);
            return r;
        }

        for (var attempt = 1; ; attempt++)
        {
            await using var tx = await db.Database.BeginTransactionAsync(ct);
            try
            {
                var result = await work();
                await db.SaveChangesAsync(ct);
                await tx.CommitAsync(ct);
                return result;
            }
            catch (Exception ex) when (IsTransient(ex) && attempt < maxAttempts)
            {
                try { await tx.RollbackAsync(CancellationToken.None); } catch { /* connection already aborted */ }
                db.ChangeTracker.Clear();
                await Task.Delay(Random.Shared.Next(2, 10 + attempt * 6), ct);
            }
        }
    }

    public Task RunAsync(Func<Task> work, CancellationToken ct = default) =>
        RunAsync(async () => { await work(); return 0; }, ct);

    public static bool IsTransient(Exception ex)
    {
        for (var e = ex; e is not null; e = e.InnerException!)
        {
            switch (e)
            {
                case DbUpdateException u when u.InnerException is { } inner
                    && inner.Message.Contains("SequenceCounters", StringComparison.OrdinalIgnoreCase)
                    && (inner.Message.Contains("UNIQUE", StringComparison.OrdinalIgnoreCase) || inner.Message.Contains("duplicate", StringComparison.OrdinalIgnoreCase)):
                    return true;
                case DbUpdateConcurrencyException: return true;
                case SqliteException s when s.SqliteErrorCode is 5 or 6: return true;
                case PostgresException p when p.SqlState is "40001" or "40P01": return true;
            }
            if (e.InnerException is null) break;
        }
        return false;
    }
}

/// <summary>Gap-free-per-year document numbers (PR-2026-000001). Increments under the row's optimistic version.</summary>
public sealed class SequenceGenerator(PoDbContext db, TimeProvider clock)
{
    public async Task<string> NextAsync(string prefix)
    {
        var key = $"{prefix}-{clock.GetUtcNow().Year}";
        var seq = await db.Sequences.SingleOrDefaultAsync(s => s.Key == key);
        if (seq is null)
        {
            // Two requests creating the same row collide on the unique key; UnitOfWork treats that as retryable.
            seq = new SequenceCounter { Key = key };
            db.Sequences.Add(seq);
        }
        seq.Value++;
        return $"{key}-{seq.Value:D6}";
    }
}

public sealed class SettingsService(PoDbContext db)
{
    public static readonly Dictionary<string, (string Value, string Description)> Defaults = new()
    {
        [SettingKeys.PriceTolerancePct] = ("1", "Max unit-price variance (%) between PO and invoice for auto-approval."),
        [SettingKeys.QtyTolerancePct] = ("0", "Max invoiced-vs-received quantity overrun (%) for auto-approval."),
        [SettingKeys.TaxToleranceAbs] = ("1", "Max absolute tax/total rounding difference in document currency."),
        [SettingKeys.DefaultVatPct] = ("13", "Default VAT rate (%) applied to PO lines when no quote tax rate exists."),
        [SettingKeys.ChangeOrderTolerancePct] = ("5", "Change orders raising the PO subtotal beyond this % re-trigger approval."),
        [SettingKeys.PoOverPrTolerancePct] = ("5", "Max % a PO subtotal may exceed the approved PR amount."),
        [SettingKeys.ReminderFraction] = ("0.75", "Fraction of the SLA window after which a reminder is sent."),
    };

    public async Task<decimal> GetDecimalAsync(string key)
    {
        var s = await db.Settings.AsNoTracking().SingleOrDefaultAsync(x => x.Key == key);
        var raw = s?.Value ?? Defaults[key].Value;
        return decimal.Parse(raw, System.Globalization.CultureInfo.InvariantCulture);
    }
}

public static class JsonDiff
{
    /// <summary>Field-level diff: { "field": { "from": x, "to": y } }. Null when nothing changed.</summary>
    public static JsonObject? Compute(JsonObject? before, JsonObject? after)
    {
        var diff = new JsonObject();
        var keys = (before?.Select(k => k.Key) ?? []).Concat(after?.Select(k => k.Key) ?? []).Distinct();
        foreach (var k in keys)
        {
            var b = before?[k]; var a = after?[k];
            if (JsonNode.DeepEquals(b, a)) continue;
            diff[k] = new JsonObject { ["from"] = b?.DeepClone(), ["to"] = a?.DeepClone() };
        }
        return diff.Count == 0 ? null : diff;
    }
}

/// <summary>Appends immutable audit rows inside the caller's unit of work (same transaction as the state change).</summary>
public sealed class AuditWriter(PoDbContext db, ActorContext actor, TimeProvider clock)
{
    private static readonly HashSet<string> Excluded = ["Version", "PasswordHash", "Content"];

    public JsonObject Snapshot(object entity)
    {
        var o = new JsonObject();
        foreach (var p in db.Entry(entity).Properties)
        {
            if (Excluded.Contains(p.Metadata.Name)) continue;
            o[JsonNamingPolicy.CamelCase.ConvertName(p.Metadata.Name)] = JsonSerializer.SerializeToNode(p.CurrentValue, Json.Options);
        }
        return o;
    }

    public void Record(string action, string entityType, Guid? entityId, JsonObject? before, JsonObject? after, string? reason = null)
    {
        db.AuditEntries.Add(new AuditEntry
        {
            Timestamp = clock.GetUtcNow().UtcDateTime,
            ActorId = actor.UserId,
            ActorEmail = actor.Email,
            ActorRoles = string.Join(',', actor.Roles),
            Action = action,
            EntityType = entityType,
            EntityId = entityId,
            Reason = reason,
            BeforeJson = before?.ToJsonString(),
            AfterJson = after?.ToJsonString(),
            DiffJson = JsonDiff.Compute(before, after)?.ToJsonString(),
            IpAddress = actor.Ip,
            RequestId = actor.RequestId,
        });
    }

    public void Created(string action, Entity entity, string? reason = null) =>
        Record(action, entity.GetType().Name, entity.Id, null, Snapshot(entity), reason);

    public void Changed(string action, Entity entity, JsonObject before, string? reason = null) =>
        Record(action, entity.GetType().Name, entity.Id, before, Snapshot(entity), reason);

    /// <summary>For non-Entity types (e.g. settings) or custom payloads.</summary>
    public void Event(string action, string entityType, Guid? id, object? payload = null, string? reason = null) =>
        Record(action, entityType, id, null, payload is null ? null : JsonSerializer.SerializeToNode(payload, Json.Options) as JsonObject, reason);
}

/// <summary>Writes notification jobs to the outbox table inside the current unit of work; the worker delivers them after commit.</summary>
public sealed class Notifier(PoDbContext db, TimeProvider clock)
{
    public async Task NotifyUsersAsync(IEnumerable<Guid> userIds, string topic, string subject, string body, string? link = null)
    {
        var ids = userIds.Distinct().ToList();
        if (ids.Count == 0) return;
        var users = await db.Users.AsNoTracking().Where(u => ids.Contains(u.Id) && u.IsActive).Select(u => new { u.Id, u.Email }).ToListAsync();
        foreach (var u in users)
        {
            Add(OutboxChannel.InApp, topic, u.Id, u.Email, subject, body, link);
            Add(OutboxChannel.Email, topic, u.Id, u.Email, subject, body, link);
        }
    }

    public async Task NotifyRoleAsync(string role, string topic, string subject, string body, string? link = null, Guid? departmentId = null, Guid? exclude = null)
    {
        var q = db.UserRoles.Where(r => r.Role == role).Join(db.Users, r => r.UserId, u => u.Id, (r, u) => u);
        if (departmentId is not null) q = q.Where(u => u.DepartmentId == departmentId);
        var ids = await q.Where(u => u.Id != exclude).Select(u => u.Id).ToListAsync();
        await NotifyUsersAsync(ids, topic, subject, body, link);
    }

    public async Task NotifyVendorAsync(Guid vendorId, string topic, string subject, string body, string? link = null)
    {
        var vendorUsers = await db.Users.AsNoTracking().Where(u => u.VendorId == vendorId).Select(u => u.Id).ToListAsync();
        await NotifyUsersAsync(vendorUsers, topic, subject, body, link);
        var vendorEmail = await db.Vendors.AsNoTracking().Where(v => v.Id == vendorId).Select(v => v.Email).SingleOrDefaultAsync();
        if (vendorEmail is not null) Add(OutboxChannel.Email, topic, null, vendorEmail, subject, body, link);
    }

    private void Add(OutboxChannel channel, string topic, Guid? userId, string? email, string subject, string body, string? link)
    {
        var now = clock.GetUtcNow().UtcDateTime;
        db.Outbox.Add(new OutboxMessage
        {
            Channel = channel, Topic = topic, RecipientUserId = userId, RecipientEmail = email,
            Subject = subject, Body = body, Link = link, CreatedAt = now, AvailableAt = now,
        });
    }
}

public sealed record Identity(AppUser User, bool Delegated);

public sealed class UserDirectory(PoDbContext db, TimeProvider clock)
{
    public async Task<AppUser> GetAsync(Guid id) =>
        await db.Users.Include(u => u.Roles).SingleOrDefaultAsync(u => u.Id == id) ?? throw DomainException.NotFound("User", id);

    /// <summary>The user plus everyone who has actively delegated to them.</summary>
    public async Task<List<AppUser>> EffectiveIdentitiesAsync(Guid userId)
    {
        var now = clock.GetUtcNow().UtcDateTime;
        var ids = await db.Delegations.AsNoTracking()
            .Where(d => d.ToUserId == userId && d.RevokedAt == null && d.StartsAt <= now && d.EndsAt >= now)
            .Select(d => d.FromUserId).ToListAsync();
        ids.Add(userId);
        return await db.Users.Include(u => u.Roles).Where(u => ids.Contains(u.Id) && u.IsActive).ToListAsync();
    }

    public Task<Guid[]> UserIdsInRoleAsync(string role) =>
        db.UserRoles.Where(r => r.Role == role).Select(r => r.UserId).ToArrayAsync();
}
