using Microsoft.EntityFrameworkCore;
using PoDesk.Contracts;
using PoDesk.Domain.Entities;

namespace PoDesk.Domain.Services;

public sealed class VendorService(PoDbContext db, ActorContext actor, AuditWriter audit, Notifier notifier, SequenceGenerator seq, TimeProvider clock)
{
    private static readonly string[] BankApprovers = [Roles.FinanceApprover, Roles.ProcurementOfficer];

    public async Task<Vendor> GetAsync(Guid id) =>
        await db.Vendors.SingleOrDefaultAsync(v => v.Id == id) ?? throw DomainException.NotFound("Vendor", id);

    public void EnsureCanView(Vendor v)
    {
        if (actor.InRole(Roles.VendorUser) && actor.VendorId != v.Id)
            throw DomainException.Forbidden("rbac_denied", "Vendors can only see their own profile.");
    }

    public async Task<Vendor> RegisterAsync(VendorRegisterRequest req)
    {
        actor.RequireRole(Roles.ProcurementOfficer);
        if (await db.Vendors.AnyAsync(v => v.PanNumber == req.PanNumber))
            throw DomainException.Conflict("duplicate_vendor", $"A vendor with PAN {req.PanNumber} is already registered.");
        var number = await seq.NextAsync("VEN");
        var v = new Vendor
        {
            Code = number, Name = req.Name.Trim(), Email = req.Email.Trim(), Address = req.Address, Phone = req.Phone,
            PanNumber = req.PanNumber, VatNumber = req.VatNumber, Status = VendorStatus.Pending,
            BankName = req.BankName, BankAccountName = req.BankAccountName, BankAccountNumber = req.BankAccountNumber,
            CreatedBy = actor.RequireUserId(), CreatedAt = clock.GetUtcNow().UtcDateTime,
        };
        db.Vendors.Add(v);
        audit.Created("vendor.register", v);
        await notifier.NotifyRoleAsync(Roles.FinanceApprover, "vendor.pending", $"Vendor awaiting approval: {v.Name}", "Review PAN/VAT and bank details.", $"/vendors/{v.Id}");
        return v;
    }

    public async Task<Vendor> UpdateProfileAsync(Guid id, VendorUpdateRequest req)
    {
        actor.RequireRole(Roles.ProcurementOfficer);
        var v = await GetAsync(id);
        var before = audit.Snapshot(v);
        v.Name = req.Name.Trim(); v.Email = req.Email.Trim(); v.Address = req.Address; v.Phone = req.Phone;
        audit.Changed("vendor.update", v, before);
        return v;
    }

    public async Task<Vendor> ChangeStatusAsync(Guid id, VendorStatus target, string? reason)
    {
        actor.RequireRole(Roles.FinanceApprover, Roles.ProcurementOfficer);
        var v = await GetAsync(id);
        var me = actor.RequireUserId();
        if (target == VendorStatus.Approved && v.Status == VendorStatus.Pending && v.CreatedBy == me)
            throw DomainException.Forbidden("sod_self_approval", "Separation of duties: the person who registered a vendor cannot approve it.");
        if (target == VendorStatus.Approved && v.Status == VendorStatus.Pending && !actor.InRole(Roles.FinanceApprover))
            throw DomainException.Forbidden("rbac_denied", "Vendor onboarding must be approved by a finance approver.");

        var before = audit.Snapshot(v);
        StateMachines.Vendor.Ensure(v.Status, target);
        v.Status = target;
        if (target == VendorStatus.Approved && v.ApprovedBy is null) v.ApprovedBy = me;
        audit.Changed($"vendor.{Json.Snake(target.ToString())}", v, before, reason);
        await notifier.NotifyVendorAsync(v.Id, "vendor.status", $"Vendor status: {target}", reason ?? $"Your vendor account is now {target}.");
        return v;
    }

    // ---- bank detail changes: dual approval ----
    public async Task<VendorBankChange> RequestBankChangeAsync(Guid vendorId, BankChangeRequest req)
    {
        var v = await GetAsync(vendorId);
        var isOwnVendorUser = actor.InRole(Roles.VendorUser) && actor.VendorId == v.Id;
        if (!isOwnVendorUser && !actor.InRole(Roles.ProcurementOfficer))
            throw DomainException.Forbidden("rbac_denied", "Only procurement officers or the vendor's own users can request bank detail changes.");
        if (await db.BankChanges.AnyAsync(b => b.VendorId == v.Id && b.Status == BankChangeStatus.Pending))
            throw DomainException.Conflict("bank_change_pending", "A bank detail change is already pending for this vendor.");

        var change = new VendorBankChange
        {
            VendorId = v.Id, NewBankName = req.BankName, NewBankAccountName = req.BankAccountName, NewBankAccountNumber = req.BankAccountNumber,
            Reason = req.Reason, Status = BankChangeStatus.Pending, RequestedBy = actor.RequireUserId(), CreatedAt = clock.GetUtcNow().UtcDateTime,
        };
        db.BankChanges.Add(change);
        audit.Created("vendor.bank_change_requested", change, req.Reason);
        await notifier.NotifyRoleAsync(Roles.FinanceApprover, "vendor.bank_change", $"Bank change for {v.Name}", "Two independent approvals are required.", $"/vendors/{v.Id}", exclude: actor.UserId);
        await notifier.NotifyRoleAsync(Roles.ProcurementOfficer, "vendor.bank_change", $"Bank change for {v.Name}", "Two independent approvals are required.", $"/vendors/{v.Id}", exclude: actor.UserId);
        return change;
    }

    public async Task<VendorBankChange> ReviewBankChangeAsync(Guid changeId, bool approve, string? comment)
    {
        actor.RequireRole(BankApprovers);
        var me = actor.RequireUserId();
        var c = await db.BankChanges.Include(b => b.Vendor).SingleOrDefaultAsync(b => b.Id == changeId) ?? throw DomainException.NotFound("Bank change", changeId);
        if (c.Status != BankChangeStatus.Pending)
            throw DomainException.Conflict("bank_change_closed", $"Bank change is already {c.Status}.");
        if (c.RequestedBy == me) throw DomainException.Forbidden("sod_self_approval", "Separation of duties: you cannot review your own bank change request.");
        if (c.FirstApprovedBy == me) throw DomainException.Forbidden("sod_single_approval", "Dual approval requires two different approvers.");

        var before = audit.Snapshot(c);
        var now = clock.GetUtcNow().UtcDateTime;
        if (!approve)
        {
            StateMachines.BankChange.Ensure(c.Status, BankChangeStatus.Rejected);
            c.Status = BankChangeStatus.Rejected;
            audit.Changed("vendor.bank_change_rejected", c, before, comment);
            return c;
        }

        if (c.FirstApprovedBy is null)
        {
            c.FirstApprovedBy = me;
            audit.Changed("vendor.bank_change_first_approval", c, before, comment);
            return c;
        }

        c.SecondApprovedBy = me;
        StateMachines.BankChange.Ensure(c.Status, BankChangeStatus.Approved);
        c.Status = BankChangeStatus.Approved;
        c.AppliedAt = now;
        var v = c.Vendor!;
        var vBefore = audit.Snapshot(v);
        v.BankName = c.NewBankName; v.BankAccountName = c.NewBankAccountName; v.BankAccountNumber = c.NewBankAccountNumber;
        audit.Changed("vendor.bank_change_applied", c, before, comment);
        audit.Changed("vendor.bank_details_edit", v, vBefore, c.Reason);
        await notifier.NotifyVendorAsync(v.Id, "vendor.bank_changed", "Bank details updated", "Your bank details were updated after dual approval.");
        return c;
    }

    // ---- catalog ----
    public async Task<CatalogItem> AddCatalogItemAsync(Guid vendorId, CatalogItemRequest req)
    {
        actor.RequireRole(Roles.ProcurementOfficer);
        var v = await GetAsync(vendorId);
        if (v.Status != VendorStatus.Approved) throw DomainException.Invalid("vendor_not_approved", "Catalog prices can only be contracted with approved vendors.");
        if (await db.Catalog.AnyAsync(c => c.VendorId == v.Id && c.Sku == req.Sku && c.IsActive && (c.ValidTo == null || c.ValidTo >= req.ValidFrom)))
            throw DomainException.Conflict("duplicate_catalog_item", $"An active contract price for {req.Sku} already overlaps this validity window.");
        var item = new CatalogItem
        {
            VendorId = v.Id, Sku = req.Sku, Name = req.Name, Category = req.Category, Uom = req.Uom, UnitPrice = req.UnitPrice,
            Currency = req.Currency, ItemType = req.ItemType, ValidFrom = req.ValidFrom, ValidTo = req.ValidTo,
        };
        db.Catalog.Add(item);
        audit.Created("catalog.add", item);
        return item;
    }
}
