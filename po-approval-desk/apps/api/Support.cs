using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using System.Security.Cryptography;
using System.Text;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;
using Microsoft.IdentityModel.Tokens;
using PoDesk.Contracts;
using PoDesk.Domain;
using PoDesk.Domain.Entities;

namespace PoDesk.Api;

public sealed class JwtOptions
{
    public string Key { get; set; } = "";
    public string Issuer { get; set; } = "podesk";
    public string Audience { get; set; } = "podesk-clients";
    public int ExpiryMinutes { get; set; } = 480;
}

public sealed class TokenService(Microsoft.Extensions.Options.IOptions<JwtOptions> options)
{
    public (string Token, DateTime ExpiresAt) Create(AppUser user)
    {
        var o = options.Value;
        var now = DateTime.UtcNow;
        var expires = now.AddMinutes(o.ExpiryMinutes);
        var claims = new List<Claim>
        {
            new("sub", user.Id.ToString()), new("email", user.Email), new("name", user.DisplayName),
        };
        claims.AddRange(user.Roles.Select(r => new Claim("role", r.Role)));
        if (user.VendorId is { } v) claims.Add(new Claim("vendor_id", v.ToString()));
        if (user.DepartmentId is { } d) claims.Add(new Claim("dept_id", d.ToString()));
        var creds = new SigningCredentials(new SymmetricSecurityKey(Encoding.UTF8.GetBytes(o.Key)), SecurityAlgorithms.HmacSha256);
        var jwt = new JwtSecurityToken(o.Issuer, o.Audience, claims, now, expires, creds);
        return (new JwtSecurityTokenHandler().WriteToken(jwt), expires);
    }
}

/// <summary>Copies the authenticated principal, client IP and request id into the scoped <see cref="ActorContext"/>.</summary>
public sealed class RequestContextMiddleware(RequestDelegate next)
{
    public async Task Invoke(HttpContext ctx, ActorContext actor)
    {
        var requested = ctx.Request.Headers["X-Request-Id"].ToString();
        actor.RequestId = requested.Length is > 0 and <= 64 ? requested : ctx.TraceIdentifier;
        actor.Ip = ctx.Connection.RemoteIpAddress?.ToString();
        ctx.Response.Headers["X-Request-Id"] = actor.RequestId;

        if (ctx.User.Identity?.IsAuthenticated == true)
        {
            actor.UserId = Guid.TryParse(ctx.User.FindFirstValue("sub"), out var id) ? id : null;
            actor.Email = ctx.User.FindFirstValue("email") ?? "unknown";
            actor.Roles = ctx.User.FindAll("role").Select(c => c.Value).ToHashSet();
            actor.VendorId = Guid.TryParse(ctx.User.FindFirstValue("vendor_id"), out var v) ? v : null;
        }
        await next(ctx);
    }
}

/// <summary>Maps domain / state-machine / concurrency failures to RFC 7807 problem responses with a stable machine-readable code.</summary>
public sealed class ErrorMappingMiddleware(RequestDelegate next, ILogger<ErrorMappingMiddleware> log)
{
    public async Task Invoke(HttpContext ctx)
    {
        try { await next(ctx); }
        catch (DomainException ex) { await Write(ctx, ex.Status, ex.Code, ex.Message); }
        catch (InvalidStateTransitionException ex) { await Write(ctx, 409, "invalid_state_transition", ex.Message, new() { ["from"] = ex.From, ["to"] = ex.To, ["allowed"] = ex.Allowed }); }
        catch (Exception ex) when (UnitOfWork.IsTransient(ex)) { await Write(ctx, 409, "concurrent_update", "The record was modified concurrently; please retry."); }
        catch (DbUpdateException ex) when (ex.InnerException?.Message.Contains("UNIQUE", StringComparison.OrdinalIgnoreCase) == true
                                          || ex.InnerException?.Message.Contains("duplicate key", StringComparison.OrdinalIgnoreCase) == true)
        {
            await Write(ctx, 409, "duplicate", "A record with the same unique key already exists.");
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            log.LogError(ex, "Unhandled error for {Path}", ctx.Request.Path);
            await Write(ctx, 500, "internal_error", "An unexpected error occurred.");
        }
    }

    private static Task Write(HttpContext ctx, int status, string code, string detail, Dictionary<string, object?>? extra = null)
    {
        if (ctx.Response.HasStarted) return Task.CompletedTask;
        ctx.Response.Clear();
        ctx.Response.StatusCode = status;
        var problem = new ProblemDetails { Status = status, Title = code, Detail = detail, Type = $"https://podesk.local/problems/{code}" };
        problem.Extensions["code"] = code;
        problem.Extensions["traceId"] = ctx.TraceIdentifier;
        if (extra is not null) foreach (var (k, v) in extra) problem.Extensions[k] = v;
        ctx.Response.ContentType = "application/problem+json";
        return ctx.Response.WriteAsync(System.Text.Json.JsonSerializer.Serialize(problem, Json.Options));
    }
}

/// <summary>
/// Honors the Idempotency-Key header on POST. The first request records its response; retries with the same key replay it;
/// concurrent duplicates get 409; reuse of a key with a different body gets 422. Backed by a unique (scope, key) index.
/// </summary>
public sealed class IdempotencyMiddleware(RequestDelegate next, IDbContextFactory<PoDbContext> factory, TimeProvider clock)
{
    public async Task Invoke(HttpContext ctx)
    {
        if (!HttpMethods.IsPost(ctx.Request.Method) || ctx.User.Identity?.IsAuthenticated != true
            || !ctx.Request.Headers.TryGetValue("Idempotency-Key", out var keyValues) || string.IsNullOrWhiteSpace(keyValues.ToString()))
        {
            await next(ctx);
            return;
        }

        var key = keyValues.ToString();
        if (key.Length > 200) { await Problem(ctx, 400, "bad_idempotency_key", "Idempotency-Key must be at most 200 characters."); return; }

        var scope = $"{ctx.User.FindFirstValue("sub")}|{ctx.Request.Path}";
        ctx.Request.EnableBuffering();
        using var ms = new MemoryStream();
        await ctx.Request.Body.CopyToAsync(ms);
        ctx.Request.Body.Position = 0;
        var hash = Convert.ToHexString(SHA256.HashData(ms.ToArray().Concat(Encoding.UTF8.GetBytes(ctx.Request.QueryString.Value ?? "")).ToArray()));

        await using var db = await factory.CreateDbContextAsync();
        var now = clock.GetUtcNow().UtcDateTime;
        for (var attempt = 0; ; attempt++)
        {
            db.Idempotency.Add(new IdempotencyRecord { Scope = scope, Key = key, RequestHash = hash, CreatedAt = now });
            try { await db.SaveChangesAsync(); break; }
            catch (DbUpdateException)
            {
                db.ChangeTracker.Clear();
                var existing = await db.Idempotency.AsNoTracking().SingleAsync(x => x.Scope == scope && x.Key == key);
                if (existing.RequestHash != hash)
                { await Problem(ctx, 422, "idempotency_key_reuse", "This Idempotency-Key was already used with a different request."); return; }
                if (!existing.Completed)
                {
                    if (attempt == 0 && existing.CreatedAt < now.AddMinutes(-2))
                    {
                        await db.Idempotency.Where(x => x.Id == existing.Id).ExecuteDeleteAsync();
                        continue;
                    }
                    ctx.Response.Headers.RetryAfter = "1";
                    await Problem(ctx, 409, "request_in_progress", "A request with this Idempotency-Key is still being processed.");
                    return;
                }
                ctx.Response.StatusCode = existing.ResponseStatus;
                ctx.Response.Headers["Idempotent-Replayed"] = "true";
                if (existing.ResponseContentType is not null) ctx.Response.ContentType = existing.ResponseContentType;
                if (existing.ResponseBody is not null) await ctx.Response.WriteAsync(existing.ResponseBody);
                return;
            }
        }

        var original = ctx.Response.Body;
        using var buffer = new MemoryStream();
        ctx.Response.Body = buffer;
        try { await next(ctx); }
        catch
        {
            ctx.Response.Body = original;
            await db.Idempotency.Where(x => x.Scope == scope && x.Key == key).ExecuteDeleteAsync();
            throw;
        }
        ctx.Response.Body = original;

        var body = Encoding.UTF8.GetString(buffer.ToArray());
        if (ctx.Response.StatusCode >= 500)
            await db.Idempotency.Where(x => x.Scope == scope && x.Key == key).ExecuteDeleteAsync();
        else
        {
            var status = ctx.Response.StatusCode;
            var contentType = ctx.Response.ContentType;
            await db.Idempotency.Where(x => x.Scope == scope && x.Key == key).ExecuteUpdateAsync(s => s
                .SetProperty(x => x.Completed, true).SetProperty(x => x.ResponseStatus, status)
                .SetProperty(x => x.ResponseBody, body).SetProperty(x => x.ResponseContentType, contentType));
        }
        buffer.Position = 0;
        await buffer.CopyToAsync(original);
    }

    private static Task Problem(HttpContext ctx, int status, string code, string detail)
    {
        ctx.Response.StatusCode = status;
        ctx.Response.ContentType = "application/problem+json";
        return ctx.Response.WriteAsync(System.Text.Json.JsonSerializer.Serialize(new { type = $"https://podesk.local/problems/{code}", title = code, status, detail, code }, Json.Options));
    }
}

/// <summary>Validates DataAnnotations on every Contracts DTO argument (recursively) before the handler runs.</summary>
public sealed class ValidationFilter : IEndpointFilter
{
    public async ValueTask<object?> InvokeAsync(EndpointFilterInvocationContext context, EndpointFilterDelegate next)
    {
        foreach (var arg in context.Arguments)
        {
            if (arg is null) continue;
            var errors = Rules.Validate(arg);
            if (errors.Count > 0) return Results.ValidationProblem(errors, title: "Validation failed", extensions: new Dictionary<string, object?> { ["code"] = "validation_failed" });
        }
        return await next(context);
    }
}
