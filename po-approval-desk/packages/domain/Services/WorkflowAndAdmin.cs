using Microsoft.EntityFrameworkCore;
using PoDesk.Contracts;
using PoDesk.Domain.Entities;

namespace PoDesk.Domain.Services;

/// <summary>Routes approval outcomes to the owning aggregate inside one unit of work.</summary>
public sealed class ApprovalWorkflow(UnitOfWork uow, ApprovalService approvals, RequisitionService requisitions, PurchaseOrderService orders)
{
    public Task<DecisionResult> DecideAsync(Guid stepId, ApprovalDecision decision, string? comment) => uow.RunAsync(async () =>
    {
        var result = await approvals.DecideAsync(stepId, decision, comment);
        if (result.Outcome != ApprovalOutcome.None)
        {
            if (result.Step.SubjectType == SubjectType.Requisition)
                await requisitions.OnApprovalOutcomeAsync(result.Step.SubjectId, result.Outcome, comment);
            else
                await orders.OnChangeOrderOutcomeAsync(result.Step.SubjectId, result.Outcome, comment);
        }
        return result;
    });
}

public sealed class AdminService(PoDbContext db, ActorContext actor, AuditWriter audit, TimeProvider clock)
{
    private static readonly string[] ApproverRoles = [Roles.DeptApprover, Roles.FinanceApprover, Roles.ProcurementOfficer, Roles.ItReviewer];

    public async Task<AppUser> CreateUserAsync(CreateUserRequest req)
    {
        actor.RequireRole(Roles.Admin);
        var bad = req.Roles.Except(Roles.All).ToList();
        if (bad.Count > 0) throw DomainException.Invalid("bad_role", $"Unknown role(s): {string.Join(", ", bad)}.");
        if (req.Roles.Contains(Roles.VendorUser) && req.VendorId is null) throw DomainException.Invalid("vendor_required", "vendor_user accounts must be linked to a vendor.");
        if (await db.Users.AnyAsync(u => u.Email == req.Email.ToLower())) throw DomainException.Conflict("duplicate_user", "Email already in use.");
        var u = new AppUser
        {
            Email = req.Email.ToLower(), DisplayName = req.DisplayName, PasswordHash = PasswordHasher.Hash(req.Password),
            DepartmentId = req.DepartmentId, VendorId = req.VendorId, ApprovalLimitBase = req.ApprovalLimit,
            Roles = req.Roles.Distinct().Select(r => new UserRole { Role = r }).ToList(),
        };
        db.Users.Add(u);
        audit.Created("user.create", u);
        return u;
    }

    public async Task<AppUser> UpdateUserAsync(Guid id, UpdateUserRolesRequest req)
    {
        actor.RequireRole(Roles.Admin);
        var bad = req.Roles.Except(Roles.All).ToList();
        if (bad.Count > 0) throw DomainException.Invalid("bad_role", $"Unknown role(s): {string.Join(", ", bad)}.");
        var u = await db.Users.Include(x => x.Roles).SingleOrDefaultAsync(x => x.Id == id) ?? throw DomainException.NotFound("User", id);
        var before = audit.Snapshot(u);
        var beforeRoles = string.Join(",", u.Roles.Select(r => r.Role).Order());
        var wanted = req.Roles.Distinct().ToHashSet();
        foreach (var r in u.Roles.Where(r => !wanted.Contains(r.Role)).ToList()) { u.Roles.Remove(r); db.UserRoles.Remove(r); }
        foreach (var role in wanted.Except(u.Roles.Select(r => r.Role)).ToList())
        {
            var ur = new UserRole { UserId = u.Id, Role = role };
            u.Roles.Add(ur);
            db.UserRoles.Add(ur);
        }
        u.DepartmentId = req.DepartmentId ?? u.DepartmentId;
        u.ApprovalLimitBase = req.ApprovalLimit;
        u.IsActive = req.IsActive;
        audit.Changed("user.update", u, before, $"roles: [{beforeRoles}] -> [{string.Join(",", req.Roles.Order())}]");
        return u;
    }

    public async Task<Department> CreateDepartmentAsync(DepartmentRequest req)
    {
        actor.RequireRole(Roles.Admin);
        if (await db.Departments.AnyAsync(d => d.Code == req.Code)) throw DomainException.Conflict("duplicate_code", "Department code already exists.");
        var d = new Department { Code = req.Code.ToUpperInvariant(), Name = req.Name };
        db.Departments.Add(d);
        audit.Created("department.create", d);
        return d;
    }

    public async Task<CostCenter> CreateCostCenterAsync(CostCenterRequest req)
    {
        actor.RequireRole(Roles.Admin);
        if (!await db.Departments.AnyAsync(d => d.Id == req.DepartmentId)) throw DomainException.Invalid("bad_department", "Unknown department.");
        if (await db.CostCenters.AnyAsync(c => c.Code == req.Code)) throw DomainException.Conflict("duplicate_code", "Cost center code already exists.");
        var c = new CostCenter { Code = req.Code.ToUpperInvariant(), Name = req.Name, DepartmentId = req.DepartmentId };
        db.CostCenters.Add(c);
        audit.Created("cost_center.create", c);
        return c;
    }

    public async Task<Budget> CreateBudgetAsync(BudgetRequest req)
    {
        actor.RequireRole(Roles.Admin, Roles.FinanceApprover);
        if (req.EndDate <= req.StartDate) throw DomainException.Invalid("bad_period", "End date must be after start date.");
        if (!await db.CostCenters.AnyAsync(c => c.Id == req.CostCenterId)) throw DomainException.Invalid("bad_cost_center", "Unknown cost center.");
        var existing = await db.Budgets.AsNoTracking().Where(b => b.CostCenterId == req.CostCenterId).ToListAsync();
        if (existing.Any(b => b.StartDate < req.EndDate && req.StartDate < b.EndDate)) throw DomainException.Conflict("budget_overlap", "A budget already covers part of this period.");
        var b = new Budget { CostCenterId = req.CostCenterId, Name = req.Name, StartDate = req.StartDate, EndDate = req.EndDate, Allocated = req.Allocated };
        db.Budgets.Add(b);
        audit.Created("budget.create", b);
        return b;
    }

    public async Task<FxRate> UpsertFxRateAsync(FxRateRequest req)
    {
        actor.RequireRole(Roles.Admin, Roles.FinanceApprover);
        if (req.Currency == Rules.BaseCurrency) throw DomainException.Invalid("base_currency", "The base currency has a fixed rate of 1.");
        var date = req.EffectiveDate.Date;
        var all = await db.FxRates.Where(f => f.Currency == req.Currency).ToListAsync();
        var fx = all.FirstOrDefault(f => f.EffectiveDate.Date == date);
        if (fx is null)
        {
            fx = new FxRate { Currency = req.Currency, RateToBase = req.RateToBase, EffectiveDate = DateTime.SpecifyKind(date, DateTimeKind.Utc) };
            db.FxRates.Add(fx);
            audit.Created("fx.create", fx);
        }
        else
        {
            var before = audit.Snapshot(fx);
            fx.RateToBase = req.RateToBase;
            audit.Changed("fx.update", fx, before);
        }
        return fx;
    }

    public async Task<Delegation> CreateDelegationAsync(DelegationRequest req)
    {
        var me = actor.RequireUserId();
        var from = req.FromUserId ?? me;
        if (from != me) actor.RequireRole(Roles.Admin);
        if (from == req.ToUserId) throw DomainException.Invalid("bad_delegate", "Cannot delegate to yourself.");
        if (req.EndsAt <= req.StartsAt) throw DomainException.Invalid("bad_period", "End must be after start.");
        if (!await db.Users.AnyAsync(u => u.Id == req.ToUserId && u.IsActive)) throw DomainException.Invalid("bad_delegate", "Delegate not found.");
        var d = new Delegation { FromUserId = from, ToUserId = req.ToUserId, StartsAt = req.StartsAt, EndsAt = req.EndsAt, Reason = req.Reason };
        db.Delegations.Add(d);
        audit.Created("delegation.create", d, req.Reason);
        return d;
    }

    public async Task<Delegation> RevokeDelegationAsync(Guid id)
    {
        var d = await db.Delegations.SingleOrDefaultAsync(x => x.Id == id) ?? throw DomainException.NotFound("Delegation", id);
        if (d.FromUserId != actor.UserId && !actor.InRole(Roles.Admin)) throw DomainException.Forbidden("rbac_denied", "Only the delegator or an admin can revoke.");
        var before = audit.Snapshot(d);
        d.RevokedAt = clock.GetUtcNow().UtcDateTime;
        audit.Changed("delegation.revoke", d, before);
        return d;
    }

    public async Task<Setting> UpdateSettingAsync(string key, string value)
    {
        actor.RequireRole(Roles.Admin, Roles.FinanceApprover);
        if (!SettingsService.Defaults.ContainsKey(key)) throw DomainException.NotFound("Setting", key);
        if (!decimal.TryParse(value, System.Globalization.NumberStyles.Number, System.Globalization.CultureInfo.InvariantCulture, out var v) || v < 0)
            throw DomainException.Invalid("bad_value", "Setting value must be a non-negative number.");
        var s = await db.Settings.SingleOrDefaultAsync(x => x.Key == key);
        var oldValue = s?.Value ?? SettingsService.Defaults[key].Value;
        if (s is null)
        {
            s = new Setting { Key = key, Value = v.ToString(System.Globalization.CultureInfo.InvariantCulture), Description = SettingsService.Defaults[key].Description };
            db.Settings.Add(s);
        }
        else s.Value = v.ToString(System.Globalization.CultureInfo.InvariantCulture);
        audit.Event("setting.update", nameof(Setting), null, new { key, from = oldValue, to = s.Value }, $"tolerance/config change: {key}");
        return s;
    }

    private void ValidateRule(ApprovalRuleRequest r)
    {
        if (!ApproverRoles.Contains(r.ApproverRole)) throw DomainException.Invalid("bad_role", $"Approver role must be one of: {string.Join(", ", ApproverRoles)}.");
        if (r.MaxAmount is { } max && max <= r.MinAmount) throw DomainException.Invalid("bad_range", "MaxAmount must exceed MinAmount.");
        if (r.Category is not null && !Categories.All.Contains(r.Category, StringComparer.OrdinalIgnoreCase)) throw DomainException.Invalid("bad_category", "Unknown category.");
    }

    public Task<ApprovalRule> CreateRuleAsync(ApprovalRuleRequest req)
    {
        actor.RequireRole(Roles.Admin, Roles.FinanceApprover);
        ValidateRule(req);
        var r = new ApprovalRule
        {
            Name = req.Name, MinAmount = req.MinAmount, MaxAmount = req.MaxAmount, DepartmentId = req.DepartmentId, Category = req.Category,
            ApproverRole = req.ApproverRole, Stage = req.Stage, SlaHours = req.SlaHours, IsActive = req.IsActive,
        };
        db.ApprovalRules.Add(r);
        audit.Created("approval_rule.create", r);
        return Task.FromResult(r);
    }

    public async Task<ApprovalRule> UpdateRuleAsync(Guid id, ApprovalRuleRequest req)
    {
        actor.RequireRole(Roles.Admin, Roles.FinanceApprover);
        ValidateRule(req);
        var r = await db.ApprovalRules.SingleOrDefaultAsync(x => x.Id == id) ?? throw DomainException.NotFound("Approval rule", id);
        var before = audit.Snapshot(r);
        r.Name = req.Name; r.MinAmount = req.MinAmount; r.MaxAmount = req.MaxAmount; r.DepartmentId = req.DepartmentId; r.Category = req.Category;
        r.ApproverRole = req.ApproverRole; r.Stage = req.Stage; r.SlaHours = req.SlaHours; r.IsActive = req.IsActive;
        audit.Changed("approval_rule.update", r, before);
        return r;
    }

    public async Task<ApprovalRule> DeleteRuleAsync(Guid id)
    {
        actor.RequireRole(Roles.Admin, Roles.FinanceApprover);
        var r = await db.ApprovalRules.SingleOrDefaultAsync(x => x.Id == id) ?? throw DomainException.NotFound("Approval rule", id);
        var before = audit.Snapshot(r);
        db.ApprovalRules.Remove(r);
        audit.Record("approval_rule.delete", nameof(ApprovalRule), r.Id, before, null);
        return r;
    }
}
