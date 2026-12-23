using System.Text.Json;
using Microsoft.EntityFrameworkCore;
using PoDesk.Contracts;
using PoDesk.Domain.Entities;

namespace PoDesk.Domain.Services;

public static class PoMath
{
    public static decimal LineNet(decimal qty, decimal price) => Money.Round(qty * price);
    public static decimal LineTax(decimal qty, decimal price, decimal ratePct) => Money.Round(LineNet(qty, price) * ratePct / 100m);

    public static void Recalculate(PurchaseOrder po)
    {
        po.Subtotal = po.Lines.Sum(l => LineNet(l.Quantity, l.UnitPrice));
        po.TaxTotal = po.Lines.Sum(l => LineTax(l.Quantity, l.UnitPrice, l.TaxRatePct));
        po.SubtotalBase = Money.Round(po.Subtotal * po.FxRate);
    }

    /// <summary>Base-currency value still committed: ordered quantity minus cancelled backorders.</summary>
    public static decimal CommittedBase(IEnumerable<(decimal Qty, decimal Cancelled, decimal Price)> lines, decimal fx) =>
        Money.Round(lines.Sum(l => LineNet(l.Qty - l.Cancelled, l.Price)) * fx);

    public static decimal CommittedBase(PurchaseOrder po) =>
        CommittedBase(po.Lines.Select(l => (l.Quantity, l.CancelledQty, l.UnitPrice)), po.FxRate);

    public static string Snapshot(PurchaseOrder po) => JsonSerializer.Serialize(new
    {
        po.Number, version = po.CurrentVersion, po.Currency, po.Subtotal, po.TaxTotal, total = po.Total, po.PaymentTerms, po.DeliveryDate,
        lines = po.Lines.OrderBy(l => l.LineNo).Select(l => new { l.LineNo, l.Sku, l.Description, l.Quantity, l.UnitPrice, l.TaxRatePct }),
    }, Json.Options);
}

public sealed class PurchaseOrderService(PoDbContext db, ActorContext actor, AuditWriter audit, Notifier notifier, SequenceGenerator seq, TimeProvider clock,
    BudgetService budgets, ApprovalService approvals, SettingsService settings, UserDirectory users)
{
    public IQueryable<PurchaseOrder> Query() => db.PurchaseOrders.Include(p => p.Lines).Include(p => p.Vendor).Include(p => p.Pr);

    public async Task<IQueryable<PurchaseOrder>> VisibleAsync(IQueryable<PurchaseOrder> q)
    {
        if (actor.InRole(Roles.VendorUser)) { var vid = actor.VendorId; return q.Where(p => p.VendorId == vid); }
        if (actor.InAnyRole(Roles.GlobalViewers)) return q;
        var identities = await users.EffectiveIdentitiesAsync(actor.RequireUserId());
        var ids = identities.Select(i => i.Id).ToList();
        var deptIds = identities.Where(i => i.DepartmentId != null && i.Roles.Any(r => r.Role == Roles.DeptApprover)).Select(i => i.DepartmentId!.Value).ToList();
        return q.Where(p => ids.Contains(p.Pr!.RequesterId) || deptIds.Contains(p.Pr!.DepartmentId));
    }

    public async Task<PurchaseOrder> GetVisibleAsync(Guid id) =>
        await (await VisibleAsync(Query())).SingleOrDefaultAsync(p => p.Id == id) ?? throw DomainException.NotFound("Purchase order", id);

    public async Task<PurchaseOrder> CreateAsync(CreatePoRequest req)
    {
        actor.RequireRole(Roles.ProcurementOfficer);
        var me = actor.RequireUserId();
        var now = clock.GetUtcNow().UtcDateTime;
        var pr = await db.Requisitions.Include(p => p.Lines).SingleOrDefaultAsync(p => p.Id == req.PrId) ?? throw DomainException.NotFound("Requisition", req.PrId);
        StateMachines.Requisition.Ensure(pr.Status, PrStatus.PoIssued);
        if (pr.RequesterId == me) throw DomainException.Forbidden("sod_self_approval", "Separation of duties: you cannot issue a PO for your own requisition.");
        if (await db.PurchaseOrders.AnyAsync(p => p.PrId == pr.Id && p.Status != PoStatus.Cancelled))
            throw DomainException.Conflict("po_exists", "A purchase order already exists for this requisition.");

        Guid vendorId; Quote? quote = null;
        var activeRfq = await db.Rfqs.AsNoTracking().Where(r => r.PrId == pr.Id && r.Status != RfqStatus.Cancelled).FirstOrDefaultAsync();
        if (req.QuoteId is { } qid)
        {
            quote = await db.Quotes.Include(q => q.Lines).SingleOrDefaultAsync(q => q.Id == qid) ?? throw DomainException.NotFound("Quote", qid);
            var rfq = await db.Rfqs.AsNoTracking().SingleAsync(r => r.Id == quote.RfqId);
            if (rfq.PrId != pr.Id || rfq.Status != RfqStatus.Awarded || rfq.AwardedQuoteId != quote.Id)
                throw DomainException.Conflict("quote_not_awarded", "Only the awarded quote of this requisition's RFQ can be converted to a PO.");
            vendorId = quote.VendorId;
        }
        else
        {
            if (activeRfq is not null) throw DomainException.Conflict("rfq_in_progress", "An RFQ exists for this requisition; issue the PO from the awarded quote.");
            vendorId = req.VendorId ?? throw DomainException.Invalid("vendor_required", "vendorId is required when no quote is supplied.");
        }

        var vendor = await db.Vendors.SingleOrDefaultAsync(v => v.Id == vendorId) ?? throw DomainException.NotFound("Vendor", vendorId);
        if (vendor.Status != VendorStatus.Approved) throw DomainException.Invalid("vendor_not_approved", $"Vendor {vendor.Name} is {vendor.Status}; POs can only be issued to approved vendors.");

        var defaultVat = await settings.GetDecimalAsync(SettingKeys.DefaultVatPct);
        var catalog = await db.Catalog.AsNoTracking().Where(c => c.VendorId == vendorId && c.IsActive).ToListAsync();
        var po = new PurchaseOrder
        {
            Number = await seq.NextAsync("PO"), PrId = pr.Id, VendorId = vendorId, QuoteId = quote?.Id, Currency = pr.Currency,
            FxRate = pr.FxRateLocked ?? 1m, PaymentTerms = req.PaymentTerms ?? "Net 30", IssuedBy = me, IssuedAt = now, Status = PoStatus.Issued,
            WarrantyMonths = quote?.WarrantyMonths ?? 0,
            DeliveryDate = req.DeliveryDate ?? (quote is null ? pr.NeededBy : now.AddDays(quote.DeliveryDays)),
        };
        var no = 1;
        foreach (var l in pr.Lines.OrderBy(l => l.LineNo))
        {
            decimal price; decimal tax = quote?.TaxRatePct ?? defaultVat; var sku = $"L{no}";
            if (quote is not null) price = quote.Lines.Single(x => x.PrLineId == l.Id).UnitPrice;
            else
            {
                var item = l.CatalogItemId is { } cid ? catalog.FirstOrDefault(c => c.Id == cid) : null;
                price = item?.UnitPrice ?? l.EstimatedUnitPrice;
                sku = item?.Sku ?? sku;
            }
            po.Lines.Add(new PoLine
            {
                PoId = po.Id, LineNo = no++, PrLineId = l.Id, Sku = sku, Description = l.Description, ItemType = l.ItemType, Uom = l.Uom,
                Quantity = l.Quantity, UnitPrice = price, TaxRatePct = tax,
            });
        }
        PoMath.Recalculate(po);

        var tol = await settings.GetDecimalAsync(SettingKeys.PoOverPrTolerancePct);
        if (po.SubtotalBase > pr.TotalBase!.Value * (1 + tol / 100m))
            throw DomainException.Invalid("po_exceeds_pr", $"PO subtotal {po.SubtotalBase:N2} NPR exceeds the approved requisition ({pr.TotalBase:N2} NPR) by more than {tol}%.");

        var prBefore = audit.Snapshot(pr);
        po.CommittedBase = PoMath.CommittedBase(po);
        await budgets.CommitFromRequisitionAsync(pr.Id, po.CommittedBase);
        pr.Status = PrStatus.PoIssued;
        db.PurchaseOrders.Add(po);
        db.PoVersions.Add(new PoVersion { PoId = po.Id, VersionNo = 1, Reason = "Initial issue", SnapshotJson = PoMath.Snapshot(po), ChangedBy = me, CreatedAt = now });
        audit.Created("po.issue", po);
        audit.Changed("pr.po_issued", pr, prBefore);

        await notifier.NotifyVendorAsync(vendorId, "po.issued", $"Purchase order {po.Number}", $"Please acknowledge PO {po.Number} ({po.Total:N2} {po.Currency}).", $"/purchase-orders/{po.Id}");
        await notifier.NotifyUsersAsync([pr.RequesterId], "po.issued", $"PO {po.Number} issued", $"A purchase order was issued for {pr.Number}.", $"/purchase-orders/{po.Id}");
        return po;
    }

    public async Task<PurchaseOrder> AcknowledgeAsync(Guid id)
    {
        actor.RequireRole(Roles.VendorUser);
        var po = await GetVisibleAsync(id);
        if (po.VendorId != actor.VendorId) throw DomainException.Forbidden("rbac_denied", "This PO belongs to another vendor.");
        if (po.Status is PoStatus.Cancelled or PoStatus.Closed) throw DomainException.Conflict("po_not_open", $"PO is {po.Status}.");
        if (po.AcknowledgedVersion >= po.CurrentVersion && po.Status != PoStatus.Issued)
            throw DomainException.Conflict("already_acknowledged", "This PO version is already acknowledged.");

        var before = audit.Snapshot(po);
        if (po.Status == PoStatus.Issued)
        {
            StateMachines.PurchaseOrder.Ensure(po.Status, PoStatus.Acknowledged);
            po.Status = PoStatus.Acknowledged;
        }
        po.AcknowledgedVersion = po.CurrentVersion;
        po.AcknowledgedAt = clock.GetUtcNow().UtcDateTime;
        po.AcknowledgedBy = actor.UserId;
        audit.Changed("po.acknowledge", po, before);
        await notifier.NotifyUsersAsync([po.IssuedBy], "po.acknowledged", $"{po.Number} acknowledged", $"Vendor acknowledged version v{po.CurrentVersion}.", $"/purchase-orders/{po.Id}");
        return po;
    }

    /// <summary>Releases whatever is still committed on the PO back to the budget.</summary>
    public async Task ReleaseCommitmentAsync(PurchaseOrder po, decimal amountBase, string reason)
    {
        if (amountBase <= 0) return;
        var budgetId = await budgets.BudgetIdForRequisitionAsync(po.PrId);
        if (budgetId != Guid.Empty) await budgets.AdjustCommitmentAsync(budgetId, -amountBase, reason);
        po.CommittedBase -= amountBase;
    }

    public async Task<PurchaseOrder> CancelAsync(Guid id, string reason)
    {
        actor.RequireRole(Roles.ProcurementOfficer);
        var po = await GetVisibleAsync(id);
        var pr = await db.Requisitions.SingleAsync(p => p.Id == po.PrId);
        var before = audit.Snapshot(po);
        StateMachines.PurchaseOrder.Ensure(po.Status, PoStatus.Cancelled);
        po.Status = PoStatus.Cancelled;

        var pending = await db.ChangeOrders.Where(c => c.PoId == po.Id && c.Status == ChangeOrderStatus.PendingApproval).ToListAsync();
        foreach (var co in pending) await CancelChangeOrderCoreAsync(co, "PO cancelled");

        await ReleaseCommitmentAsync(po, po.CommittedBase, $"PO {po.Number} cancelled");
        var prBefore = audit.Snapshot(pr);
        StateMachines.Requisition.Ensure(pr.Status, PrStatus.Closed);
        pr.Status = PrStatus.Closed;
        audit.Changed("po.cancel", po, before, reason);
        audit.Changed("pr.closed", pr, prBefore, "PO cancelled");
        await notifier.NotifyVendorAsync(po.VendorId, "po.cancelled", $"PO {po.Number} cancelled", reason);
        return po;
    }

    public async Task<PurchaseOrder> CloseAsync(Guid id, string? reason)
    {
        actor.RequireRole(Roles.ProcurementOfficer);
        var po = await GetVisibleAsync(id);
        if (await db.ChangeOrders.AnyAsync(c => c.PoId == po.Id && c.Status == ChangeOrderStatus.PendingApproval))
            throw DomainException.Conflict("change_order_pending", "Resolve the pending change order first.");
        if (await db.Invoices.AnyAsync(i => i.PoId == po.Id && i.Status == InvoiceStatus.Exception))
            throw DomainException.Conflict("invoice_exceptions_open", "Resolve invoice discrepancies before closing the PO.");
        await CloseCoreAsync(po, reason ?? "Closed by procurement", cancelBackorders: true);
        return po;
    }

    /// <summary>Closes the PO and the PR. When cancelBackorders is true the open balances are cancelled and the commitment released.</summary>
    public async Task CloseCoreAsync(PurchaseOrder po, string reason, bool cancelBackorders)
    {
        var before = audit.Snapshot(po);
        StateMachines.PurchaseOrder.Ensure(po.Status, PoStatus.Closed);
        if (cancelBackorders)
        {
            var released = 0m;
            foreach (var l in po.Lines.Where(l => l.OpenBalance > 0))
            {
                released += Money.Round(PoMath.LineNet(l.OpenBalance, l.UnitPrice) * po.FxRate);
                l.CancelledQty += l.OpenBalance;
            }
            await ReleaseCommitmentAsync(po, Math.Min(released, po.CommittedBase), $"PO {po.Number} closed with open backorders");
        }
        po.Status = PoStatus.Closed;
        audit.Changed("po.close", po, before, reason);

        var pr = await db.Requisitions.SingleAsync(p => p.Id == po.PrId);
        if (pr.Status != PrStatus.Closed)
        {
            var prBefore = audit.Snapshot(pr);
            StateMachines.Requisition.Ensure(pr.Status, PrStatus.Closed);
            pr.Status = PrStatus.Closed;
            audit.Changed("pr.closed", pr, prBefore, $"PO {po.Number} closed");
        }
    }

    // ---------------- change orders ----------------
    public async Task<ChangeOrder> RequestChangeOrderAsync(Guid poId, ChangeOrderRequest req)
    {
        actor.RequireRole(Roles.ProcurementOfficer);
        var me = actor.RequireUserId();
        var po = await GetVisibleAsync(poId);
        if (po.Status is not (PoStatus.Issued or PoStatus.Acknowledged or PoStatus.PartiallyReceived))
            throw DomainException.Conflict("po_not_changeable", $"PO is '{Json.Snake(po.Status.ToString())}' and can no longer be changed.");
        if (await db.ChangeOrders.AnyAsync(c => c.PoId == po.Id && c.Status == ChangeOrderStatus.PendingApproval))
            throw DomainException.Conflict("change_order_pending", "A change order is already awaiting approval.");

        var proposed = new Dictionary<Guid, ChangeOrderLineRequest>();
        foreach (var l in req.Lines)
        {
            var line = po.Lines.SingleOrDefault(x => x.Id == l.PoLineId) ?? throw DomainException.Invalid("bad_line", $"PO line {l.PoLineId} not found.");
            if (l.Quantity < line.ReceivedQty + line.CancelledQty)
                throw DomainException.Invalid("qty_below_received", $"Line {line.LineNo}: quantity cannot drop below received + cancelled ({line.ReceivedQty + line.CancelledQty}).");
            proposed[l.PoLineId] = l;
        }
        var changed = po.Lines.Where(l => proposed.TryGetValue(l.Id, out var p) && (p.Quantity != l.Quantity || p.UnitPrice != l.UnitPrice)).ToList();
        if (changed.Count == 0) throw DomainException.Invalid("no_change", "The change order does not change any quantity or price.");

        var newCommit = PoMath.CommittedBase(po.Lines.Select(l => proposed.TryGetValue(l.Id, out var p) ? (p.Quantity, l.CancelledQty, p.UnitPrice) : (l.Quantity, l.CancelledQty, l.UnitPrice)), po.FxRate);
        var oldCommit = po.CommittedBase;
        var delta = newCommit - oldCommit;
        var tol = await settings.GetDecimalAsync(SettingKeys.ChangeOrderTolerancePct);
        var requiresApproval = delta > 0 && delta > oldCommit * tol / 100m;
        var count = await db.ChangeOrders.CountAsync(c => c.PoId == po.Id);

        var co = new ChangeOrder
        {
            Number = $"{po.Number}-CO{count + 1}", PoId = po.Id, FromVersion = po.CurrentVersion, ToVersion = po.CurrentVersion + 1,
            Status = ChangeOrderStatus.PendingApproval, Reason = req.Reason, RequestedBy = me, CreatedAt = clock.GetUtcNow().UtcDateTime,
            ProposedLinesJson = JsonSerializer.Serialize(req.Lines, Json.Options), OldSubtotalBase = oldCommit, NewSubtotalBase = newCommit,
            DeltaBase = delta, RequiresApproval = requiresApproval,
        };
        db.ChangeOrders.Add(co);
        audit.Created("po.change_order_requested", co, req.Reason);

        var pr = await db.Requisitions.AsNoTracking().SingleAsync(p => p.Id == po.PrId);
        if (requiresApproval)
        {
            await budgets.ReserveAsync(SubjectType.ChangeOrder, co.Id, pr.CostCenterId, delta);
            await approvals.StartAsync(SubjectType.ChangeOrder, co.Id, co.Number, me, pr.DepartmentId, pr.Category, newCommit, 1);
        }
        else
        {
            await ApplyChangeOrderAsync(po, co, proposed);
        }
        return co;
    }

    private async Task ApplyChangeOrderAsync(PurchaseOrder po, ChangeOrder co, Dictionary<Guid, ChangeOrderLineRequest> proposed)
    {
        var before = audit.Snapshot(po);
        var coBefore = audit.Snapshot(co);
        foreach (var l in po.Lines.Where(l => proposed.ContainsKey(l.Id)))
        {
            l.Quantity = proposed[l.Id].Quantity;
            l.UnitPrice = proposed[l.Id].UnitPrice;
        }
        PoMath.Recalculate(po);
        po.CurrentVersion = co.ToVersion;

        if (co.DeltaBase > 0)
        {
            if (co.RequiresApproval) await budgets.CommitReservedAsync(SubjectType.ChangeOrder, co.Id);
            else await budgets.AdjustCommitmentAsync(await budgets.BudgetIdForRequisitionAsync(po.PrId), co.DeltaBase, $"{co.Number} (within tolerance)");
        }
        else if (co.DeltaBase < 0)
        {
            await budgets.AdjustCommitmentAsync(await budgets.BudgetIdForRequisitionAsync(po.PrId), co.DeltaBase, $"{co.Number} (reduction)");
        }
        po.CommittedBase = co.NewSubtotalBase;

        StateMachines.ChangeOrder.Ensure(co.Status, ChangeOrderStatus.Applied);
        co.Status = ChangeOrderStatus.Applied;
        co.AppliedAt = clock.GetUtcNow().UtcDateTime;
        db.PoVersions.Add(new PoVersion { PoId = po.Id, VersionNo = po.CurrentVersion, Reason = co.Reason, SnapshotJson = PoMath.Snapshot(po), ChangedBy = co.RequestedBy, CreatedAt = co.AppliedAt.Value });
        audit.Changed("po.revision", po, before, $"{co.Number}: {co.Reason}");
        audit.Changed("po.change_order_applied", co, coBefore);
        await notifier.NotifyVendorAsync(po.VendorId, "po.revised", $"PO {po.Number} revised to v{po.CurrentVersion}", "Please re-acknowledge the revised purchase order.", $"/purchase-orders/{po.Id}");
    }

    public async Task OnChangeOrderOutcomeAsync(Guid coId, ApprovalOutcome outcome, string? comment)
    {
        var co = await db.ChangeOrders.SingleAsync(c => c.Id == coId);
        var po = await db.PurchaseOrders.Include(p => p.Lines).SingleAsync(p => p.Id == co.PoId);
        var proposed = JsonSerializer.Deserialize<List<ChangeOrderLineRequest>>(co.ProposedLinesJson, Json.Options)!.ToDictionary(l => l.PoLineId);

        var invalidated = outcome == ApprovalOutcome.Approved
            && (po.Status is PoStatus.Closed or PoStatus.Cancelled
                || po.Lines.Any(l => proposed.TryGetValue(l.Id, out var p) && p.Quantity < l.ReceivedQty + l.CancelledQty));

        if (outcome == ApprovalOutcome.Approved && !invalidated)
        {
            await ApplyChangeOrderAsync(po, co, proposed);
            return;
        }

        var before = audit.Snapshot(co);
        StateMachines.ChangeOrder.Ensure(co.Status, ChangeOrderStatus.Rejected);
        co.Status = ChangeOrderStatus.Rejected;
        await budgets.ReleaseReservedAsync(SubjectType.ChangeOrder, co.Id, invalidated ? "Change order invalidated" : "Change order rejected");
        audit.Changed("po.change_order_rejected", co, before, invalidated ? "Invalidated by receipts/cancellation while pending." : comment);
        await notifier.NotifyUsersAsync([co.RequestedBy], "po.change_order_rejected", $"{co.Number} rejected", comment ?? "The change order could not be applied.", $"/purchase-orders/{po.Id}");
    }

    public async Task<ChangeOrder> CancelChangeOrderAsync(Guid coId)
    {
        actor.RequireRole(Roles.ProcurementOfficer);
        var co = await db.ChangeOrders.SingleOrDefaultAsync(c => c.Id == coId) ?? throw DomainException.NotFound("Change order", coId);
        if (co.RequestedBy != actor.UserId) throw DomainException.Forbidden("not_owner", "Only the requester of the change order can cancel it.");
        await CancelChangeOrderCoreAsync(co, "Cancelled by requester");
        return co;
    }

    private async Task CancelChangeOrderCoreAsync(ChangeOrder co, string reason)
    {
        var before = audit.Snapshot(co);
        StateMachines.ChangeOrder.Ensure(co.Status, ChangeOrderStatus.Cancelled);
        co.Status = ChangeOrderStatus.Cancelled;
        await approvals.CancelOpenStepsAsync(SubjectType.ChangeOrder, co.Id, reason);
        await budgets.ReleaseReservedAsync(SubjectType.ChangeOrder, co.Id, reason);
        audit.Changed("po.change_order_cancelled", co, before, reason);
    }
}
