using Microsoft.EntityFrameworkCore;
using PoDesk.Contracts;
using PoDesk.Domain;
using PoDesk.Domain.Entities;
using PoDesk.Domain.Services;

namespace PoDesk.Api.Endpoints;

internal static class Ep
{
    public static bool TryEnum<T>(string? s, out T value) where T : struct, Enum =>
        Enum.TryParse(s?.Replace("_", "").Replace("-", ""), true, out value);

    public static string Mask(string account) => account.Length <= 4 ? "****" : $"****{account[^4..]}";

    public static readonly string[] BankViewers = [Roles.FinanceApprover, Roles.ProcurementOfficer, Roles.Auditor, Roles.Admin];
}

public static class CoreEndpoints
{
    public static void Map(RouteGroupBuilder api)
    {
        MapAuth(api);
        MapOrg(api);
        MapVendors(api);
    }

    private static void MapAuth(RouteGroupBuilder api)
    {
        api.MapPost("/auth/login", async (LoginRequest req, PoDbContext db, TokenService tokens) =>
        {
            var user = await db.Users.Include(u => u.Roles).SingleOrDefaultAsync(u => u.Email == req.Email.ToLower());
            if (user is null || !user.IsActive || !PasswordHasher.Verify(req.Password, user.PasswordHash))
                throw new DomainException("invalid_credentials", "Invalid email or password.", 401);
            var (token, exp) = tokens.Create(user);
            return Results.Ok(new LoginResponse(token, exp, Mapper.User(user)));
        }).AllowAnonymous().WithTags("Auth");

        api.MapGet("/auth/me", async (ActorContext actor, PoDbContext db) =>
            Mapper.User(await db.Users.AsNoTracking().Include(u => u.Roles).SingleAsync(u => u.Id == actor.RequireUserId()))).WithTags("Auth");

        api.MapGet("/meta", () => Results.Ok(new
        {
            roles = Roles.All, categories = Categories.All, currencies = Rules.AllowedCurrencies, baseCurrency = Rules.BaseCurrency,
            stateMachines = StateMachines.DescribeAll(),
        })).WithTags("Meta");

        api.MapGet("/health", () => Results.Ok(new { status = "ok" })).AllowAnonymous().WithTags("Meta");
    }

    private static void MapOrg(RouteGroupBuilder api)
    {
        var g = api.MapGroup("").WithTags("Organisation");

        g.MapGet("/departments", async (PoDbContext db) =>
            (await db.Departments.AsNoTracking().OrderBy(d => d.Code).ToListAsync()).Select(d => new DepartmentDto(d.Id, d.Code, d.Name)));
        g.MapPost("/departments", async (DepartmentRequest req, UnitOfWork uow, AdminService svc) =>
        {
            var d = await uow.RunAsync(async () => await svc.CreateDepartmentAsync(req));
            return Results.Created($"/api/v1/departments/{d.Id}", new DepartmentDto(d.Id, d.Code, d.Name));
        });

        g.MapGet("/cost-centers", async (PoDbContext db) =>
            (await db.CostCenters.AsNoTracking().OrderBy(d => d.Code).ToListAsync()).Select(c => new CostCenterDto(c.Id, c.Code, c.Name, c.DepartmentId)));
        g.MapPost("/cost-centers", async (CostCenterRequest req, UnitOfWork uow, AdminService svc) =>
        {
            var c = await uow.RunAsync(async () => await svc.CreateCostCenterAsync(req));
            return Results.Created($"/api/v1/cost-centers/{c.Id}", new CostCenterDto(c.Id, c.Code, c.Name, c.DepartmentId));
        });

        g.MapGet("/budgets", async (PoDbContext db, ActorContext actor) =>
        {
            actor.RequireRole(Roles.Admin, Roles.FinanceApprover, Roles.Auditor, Roles.ProcurementOfficer, Roles.DeptApprover);
            var budgets = await db.Budgets.AsNoTracking().Include(b => b.CostCenter).OrderBy(b => b.CostCenter!.Code).ToListAsync();
            return budgets.Select(b => Mapper.Budget(b, b.CostCenter!.Code));
        });
        g.MapPost("/budgets", async (BudgetRequest req, UnitOfWork uow, AdminService svc, PoDbContext db) =>
        {
            var id = await uow.RunAsync(async () => (await svc.CreateBudgetAsync(req)).Id);
            var b = await db.Budgets.AsNoTracking().Include(x => x.CostCenter).SingleAsync(x => x.Id == id);
            return Results.Created($"/api/v1/budgets/{id}", Mapper.Budget(b, b.CostCenter!.Code));
        });

        g.MapGet("/fx-rates", async (PoDbContext db) =>
            (await db.FxRates.AsNoTracking().ToListAsync()).OrderBy(f => f.Currency).ThenByDescending(f => f.EffectiveDate)
            .Select(f => new FxRateDto(f.Id, f.Currency, f.RateToBase, f.EffectiveDate)));
        g.MapPost("/fx-rates", async (FxRateRequest req, UnitOfWork uow, AdminService svc) =>
        {
            var f = await uow.RunAsync(async () => await svc.UpsertFxRateAsync(req));
            return Results.Ok(new FxRateDto(f.Id, f.Currency, f.RateToBase, f.EffectiveDate));
        });

        g.MapGet("/users", async (PoDbContext db, ActorContext actor) =>
        {
            if (actor.InRole(Roles.VendorUser)) throw DomainException.Forbidden("rbac_denied", "Vendor users cannot list employees.");
            return (await db.Users.AsNoTracking().Include(u => u.Roles).OrderBy(u => u.DisplayName).ToListAsync()).Select(Mapper.User);
        });
        g.MapPost("/users", async (CreateUserRequest req, UnitOfWork uow, AdminService svc, PoDbContext db) =>
        {
            var id = await uow.RunAsync(async () => (await svc.CreateUserAsync(req)).Id);
            return Results.Created($"/api/v1/users/{id}", Mapper.User(await db.Users.AsNoTracking().Include(u => u.Roles).SingleAsync(u => u.Id == id)));
        });
        g.MapPut("/users/{id:guid}", async (Guid id, UpdateUserRolesRequest req, UnitOfWork uow, AdminService svc, PoDbContext db) =>
        {
            await uow.RunAsync(async () => await svc.UpdateUserAsync(id, req));
            return Mapper.User(await db.Users.AsNoTracking().Include(u => u.Roles).SingleAsync(u => u.Id == id));
        });

        g.MapGet("/delegations", async (PoDbContext db, ActorContext actor) =>
        {
            var me = actor.RequireUserId();
            var q = db.Delegations.AsNoTracking().Where(d => actor.InRole(Roles.Admin) || d.FromUserId == me || d.ToUserId == me);
            var list = await q.OrderByDescending(d => d.StartsAt).ToListAsync();
            var ids = list.SelectMany(d => new[] { d.FromUserId, d.ToUserId }).Distinct().ToList();
            var names = await db.Users.AsNoTracking().Where(u => ids.Contains(u.Id)).ToDictionaryAsync(u => u.Id, u => u.DisplayName);
            return list.Select(d => new DelegationDto(d.Id, d.FromUserId, names.GetValueOrDefault(d.FromUserId, "?"), d.ToUserId, names.GetValueOrDefault(d.ToUserId, "?"), d.StartsAt, d.EndsAt, d.Reason, d.RevokedAt));
        });
        g.MapPost("/delegations", async (DelegationRequest req, UnitOfWork uow, AdminService svc) =>
        {
            var d = await uow.RunAsync(async () => await svc.CreateDelegationAsync(req));
            return Results.Created($"/api/v1/delegations/{d.Id}", new { d.Id });
        });
        g.MapPost("/delegations/{id:guid}/revoke", async (Guid id, UnitOfWork uow, AdminService svc) =>
        {
            await uow.RunAsync(async () => await svc.RevokeDelegationAsync(id));
            return Results.NoContent();
        });

        g.MapGet("/settings", async (PoDbContext db) =>
        {
            var stored = await db.Settings.AsNoTracking().ToDictionaryAsync(s => s.Key);
            return SettingsService.Defaults.Select(d => new SettingDto(d.Key, stored.TryGetValue(d.Key, out var s) ? s.Value : d.Value.Value, d.Value.Description)).OrderBy(s => s.Key);
        });
        g.MapPut("/settings/{key}", async (string key, SettingUpdateRequest req, UnitOfWork uow, AdminService svc) =>
        {
            var s = await uow.RunAsync(async () => await svc.UpdateSettingAsync(key, req.Value));
            return new SettingDto(s.Key, s.Value, s.Description);
        });

        var rules = api.MapGroup("/approval-rules").WithTags("Approval rules");
        rules.MapGet("/", async (PoDbContext db) =>
            (await db.ApprovalRules.AsNoTracking().OrderBy(r => r.Stage).ThenBy(r => r.MinAmount).ToListAsync()).Select(Mapper.Rule));
        rules.MapPost("/", async (ApprovalRuleRequest req, UnitOfWork uow, AdminService svc) =>
        {
            var r = await uow.RunAsync(async () => await svc.CreateRuleAsync(req));
            return Results.Created($"/api/v1/approval-rules/{r.Id}", Mapper.Rule(r));
        });
        rules.MapPut("/{id:guid}", async (Guid id, ApprovalRuleRequest req, UnitOfWork uow, AdminService svc) =>
            Mapper.Rule(await uow.RunAsync(async () => await svc.UpdateRuleAsync(id, req))));
        rules.MapDelete("/{id:guid}", async (Guid id, UnitOfWork uow, AdminService svc) =>
        {
            await uow.RunAsync(async () => await svc.DeleteRuleAsync(id));
            return Results.NoContent();
        });
    }

    private static void MapVendors(RouteGroupBuilder api)
    {
        var g = api.MapGroup("/vendors").WithTags("Vendors");

        static VendorDto View(Vendor v, ActorContext actor)
        {
            var dto = Mapper.Vendor(v);
            var canSeeBank = actor.InAnyRole(Ep.BankViewers) || (actor.InRole(Roles.VendorUser) && actor.VendorId == v.Id);
            return canSeeBank ? dto : dto with { BankAccountNumber = Ep.Mask(dto.BankAccountNumber) };
        }

        g.MapGet("/", async (PoDbContext db, ActorContext actor) =>
        {
            var q = db.Vendors.AsNoTracking();
            if (actor.InRole(Roles.VendorUser)) { var vid = actor.VendorId; q = q.Where(v => v.Id == vid); }
            return (await q.OrderBy(v => v.Name).ToListAsync()).Select(v => View(v, actor));
        });
        g.MapGet("/{id:guid}", async (Guid id, VendorService svc, ActorContext actor, PoDbContext db) =>
        {
            var v = await db.Vendors.AsNoTracking().SingleOrDefaultAsync(x => x.Id == id) ?? throw DomainException.NotFound("Vendor", id);
            svc.EnsureCanView(v);
            return View(v, actor);
        });
        g.MapPost("/", async (VendorRegisterRequest req, UnitOfWork uow, VendorService svc, ActorContext actor, PoDbContext db) =>
        {
            var id = await uow.RunAsync(async () => (await svc.RegisterAsync(req)).Id);
            return Results.Created($"/api/v1/vendors/{id}", View(await db.Vendors.AsNoTracking().SingleAsync(v => v.Id == id), actor));
        });
        g.MapPut("/{id:guid}", async (Guid id, VendorUpdateRequest req, UnitOfWork uow, VendorService svc, ActorContext actor, PoDbContext db) =>
        {
            await uow.RunAsync(async () => await svc.UpdateProfileAsync(id, req));
            return View(await db.Vendors.AsNoTracking().SingleAsync(v => v.Id == id), actor);
        });

        foreach (var (route, target) in new[] { ("approve", VendorStatus.Approved), ("suspend", VendorStatus.Suspended), ("reinstate", VendorStatus.Approved) })
        {
            g.MapPost($"/{{id:guid}}/{route}", async (Guid id, ReviewRequest? req, UnitOfWork uow, VendorService svc, ActorContext actor, PoDbContext db) =>
            {
                await uow.RunAsync(async () => await svc.ChangeStatusAsync(id, target, req?.Comment));
                return View(await db.Vendors.AsNoTracking().SingleAsync(v => v.Id == id), actor);
            });
        }

        g.MapGet("/{id:guid}/bank-changes", async (Guid id, PoDbContext db, ActorContext actor, VendorService svc) =>
        {
            var v = await db.Vendors.AsNoTracking().SingleOrDefaultAsync(x => x.Id == id) ?? throw DomainException.NotFound("Vendor", id);
            svc.EnsureCanView(v);
            if (!actor.InAnyRole(Ep.BankViewers) && actor.VendorId != id) throw DomainException.Forbidden("rbac_denied", "Not allowed to see bank changes.");
            return (await db.BankChanges.AsNoTracking().Where(c => c.VendorId == id).OrderByDescending(c => c.CreatedAt).ToListAsync()).Select(c => Mapper.BankChange(c, v.Name));
        });
        g.MapPost("/{id:guid}/bank-changes", async (Guid id, BankChangeRequest req, UnitOfWork uow, VendorService svc, PoDbContext db) =>
        {
            var cid = await uow.RunAsync(async () => (await svc.RequestBankChangeAsync(id, req)).Id);
            var c = await db.BankChanges.AsNoTracking().Include(x => x.Vendor).SingleAsync(x => x.Id == cid);
            return Results.Created($"/api/v1/bank-changes/{cid}", Mapper.BankChange(c, c.Vendor!.Name));
        });

        g.MapGet("/{id:guid}/catalog", async (Guid id, PoDbContext db) =>
        {
            var v = await db.Vendors.AsNoTracking().SingleOrDefaultAsync(x => x.Id == id) ?? throw DomainException.NotFound("Vendor", id);
            return (await db.Catalog.AsNoTracking().Where(c => c.VendorId == id).OrderBy(c => c.Sku).ToListAsync()).Select(c => Mapper.Catalog(c, v.Name));
        });
        g.MapPost("/{id:guid}/catalog", async (Guid id, CatalogItemRequest req, UnitOfWork uow, VendorService svc, PoDbContext db) =>
        {
            var iid = await uow.RunAsync(async () => (await svc.AddCatalogItemAsync(id, req)).Id);
            var c = await db.Catalog.AsNoTracking().Include(x => x.Vendor).SingleAsync(x => x.Id == iid);
            return Results.Created($"/api/v1/catalog/{iid}", Mapper.Catalog(c, c.Vendor!.Name));
        });

        api.MapGet("/catalog", async (string? q, PoDbContext db, ActorContext actor) =>
        {
            if (actor.InRole(Roles.VendorUser)) throw DomainException.Forbidden("rbac_denied", "Not available to vendors.");
            var query = db.Catalog.AsNoTracking().Include(c => c.Vendor).Where(c => c.IsActive);
            if (!string.IsNullOrWhiteSpace(q)) query = query.Where(c => c.Name.Contains(q) || c.Sku.Contains(q));
            return (await query.OrderBy(c => c.Name).Take(200).ToListAsync()).Select(c => Mapper.Catalog(c, c.Vendor!.Name));
        }).WithTags("Vendors");

        var bc = api.MapGroup("/bank-changes").WithTags("Vendors");
        bc.MapPost("/{id:guid}/approve", async (Guid id, ReviewRequest? req, UnitOfWork uow, VendorService svc, PoDbContext db) =>
            await ReviewBank(id, true, req, uow, svc, db));
        bc.MapPost("/{id:guid}/reject", async (Guid id, ReviewRequest? req, UnitOfWork uow, VendorService svc, PoDbContext db) =>
            await ReviewBank(id, false, req, uow, svc, db));
    }

    private static async Task<BankChangeDto> ReviewBank(Guid id, bool approve, ReviewRequest? req, UnitOfWork uow, VendorService svc, PoDbContext db)
    {
        await uow.RunAsync(async () => await svc.ReviewBankChangeAsync(id, approve, req?.Comment));
        var c = await db.BankChanges.AsNoTracking().Include(x => x.Vendor).SingleAsync(x => x.Id == id);
        return Mapper.BankChange(c, c.Vendor!.Name);
    }
}
