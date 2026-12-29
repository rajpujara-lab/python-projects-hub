using Microsoft.EntityFrameworkCore;
using PoDesk.Contracts;
using PoDesk.Domain.Entities;

namespace PoDesk.Domain.Services;

/// <summary>Goods receipt notes and service acceptance, including partial shipments, rejected quantities and backorders.</summary>
public sealed class ReceiptService(PoDbContext db, ActorContext actor, AuditWriter audit, Notifier notifier, SequenceGenerator seq, TimeProvider clock,
    PurchaseOrderService pos)
{
    public async Task<GoodsReceipt> CreateAsync(Guid poId, CreateReceiptRequest req)
    {
        actor.RequireRole(Roles.Requester, Roles.ProcurementOfficer);
        var me = actor.RequireUserId();
        var po = await pos.GetVisibleAsync(poId);
        if (po.Status is not (PoStatus.Acknowledged or PoStatus.PartiallyReceived))
            throw DomainException.Conflict("po_not_receivable", $"PO is '{Json.Snake(po.Status.ToString())}'; goods can only be received against an acknowledged or partially received PO.");

        var ids = req.Lines.Select(l => l.PoLineId).ToList();
        if (ids.Count != ids.Distinct().Count()) throw DomainException.Invalid("duplicate_line", "Each PO line may appear only once per receipt.");

        var grn = new GoodsReceipt
        {
            Number = await seq.NextAsync("GRN"), PoId = po.Id, ReceivedBy = me, ReceivedAt = clock.GetUtcNow().UtcDateTime,
            DeliveryNote = req.DeliveryNote, Notes = req.Notes,
        };
        foreach (var l in req.Lines)
        {
            var line = po.Lines.SingleOrDefault(x => x.Id == l.PoLineId) ?? throw DomainException.Invalid("bad_line", $"PO line {l.PoLineId} does not belong to {po.Number}.");
            if (l.QuantityAccepted + l.QuantityRejected <= 0) throw DomainException.Invalid("empty_line", $"Line {line.LineNo}: enter an accepted or rejected quantity.");
            if (l.QuantityRejected > 0 && string.IsNullOrWhiteSpace(l.RejectReason)) throw DomainException.Invalid("reject_reason", $"Line {line.LineNo}: a reject reason is required.");
            if (l.QuantityAccepted + l.QuantityRejected > line.OpenBalance)
                throw DomainException.Conflict("over_receipt", $"Line {line.LineNo}: delivered quantity {l.QuantityAccepted + l.QuantityRejected} exceeds the open balance {line.OpenBalance}.");

            var before = audit.Snapshot(line);
            line.ReceivedQty += l.QuantityAccepted;
            line.RejectedQty += l.QuantityRejected;
            audit.Changed("grn.line_received", line, before);
            grn.Lines.Add(new GrnLine { GrnId = grn.Id, PoLineId = line.Id, QuantityAccepted = l.QuantityAccepted, QuantityRejected = l.QuantityRejected, RejectReason = l.RejectReason });
        }
        db.Receipts.Add(grn);

        var poBefore = audit.Snapshot(po);
        var target = po.Lines.All(l => l.OpenBalance <= 0) ? PoStatus.FullyReceived : PoStatus.PartiallyReceived;
        if (target != po.Status)
        {
            StateMachines.PurchaseOrder.Ensure(po.Status, target);
            po.Status = target;
        }
        var pr = await db.Requisitions.SingleAsync(p => p.Id == po.PrId);
        if (pr.Status == PrStatus.PoIssued)
        {
            var prBefore = audit.Snapshot(pr);
            StateMachines.Requisition.Ensure(pr.Status, PrStatus.PartiallyReceived);
            pr.Status = PrStatus.PartiallyReceived;
            audit.Changed("pr.partially_received", pr, prBefore);
        }
        audit.Created("grn.create", grn);
        audit.Changed("po.receipt_recorded", po, poBefore, grn.Number);

        var rejected = req.Lines.Sum(l => l.QuantityRejected);
        await notifier.NotifyVendorAsync(po.VendorId, "grn.created", $"Goods received against {po.Number}", rejected > 0 ? $"{rejected} units were rejected." : "Receipt recorded.", $"/purchase-orders/{po.Id}");
        if (po.IssuedBy != me) await notifier.NotifyUsersAsync([po.IssuedBy], "grn.created", $"{grn.Number} recorded for {po.Number}", $"PO status: {po.Status}.", $"/purchase-orders/{po.Id}");
        return grn;
    }

    public async Task<List<GoodsReceipt>> ListAsync(Guid poId)
    {
        var po = await pos.GetVisibleAsync(poId);
        return await db.Receipts.Include(r => r.Lines).Where(r => r.PoId == po.Id).OrderBy(r => r.ReceivedAt).ToListAsync();
    }

    public async Task<PurchaseOrder> CancelBackorderAsync(Guid poId, CancelBackorderRequest req)
    {
        actor.RequireRole(Roles.ProcurementOfficer);
        var po = await pos.GetVisibleAsync(poId);
        if (po.Status is not (PoStatus.PartiallyReceived or PoStatus.Acknowledged))
            throw DomainException.Conflict("po_not_open", "Backorders can only be cancelled on an open PO.");
        if (po.Lines.Sum(l => l.ReceivedQty) == 0) throw DomainException.Invalid("nothing_received", "Nothing has been received yet; cancel the PO instead.");
        if (await db.ChangeOrders.AnyAsync(c => c.PoId == po.Id && c.Status == ChangeOrderStatus.PendingApproval))
            throw DomainException.Conflict("change_order_pending", "Resolve the pending change order first.");

        var line = po.Lines.SingleOrDefault(l => l.Id == req.PoLineId) ?? throw DomainException.Invalid("bad_line", "Line not found on this PO.");
        var qty = req.Quantity ?? line.OpenBalance;
        if (qty <= 0 || qty > line.OpenBalance) throw DomainException.Invalid("bad_quantity", $"Quantity must be between 0 and the open balance ({line.OpenBalance}).");

        var lineBefore = audit.Snapshot(line);
        var poBefore = audit.Snapshot(po);
        line.CancelledQty += qty;
        await pos.ReleaseCommitmentAsync(po, Money.Round(PoMath.LineNet(qty, line.UnitPrice) * po.FxRate), $"Backorder cancelled on {po.Number}");
        audit.Changed("po.backorder_cancelled", line, lineBefore, req.Reason);

        if (po.Lines.All(l => l.OpenBalance <= 0) && po.Status != PoStatus.FullyReceived)
        {
            StateMachines.PurchaseOrder.Ensure(po.Status, PoStatus.FullyReceived);
            po.Status = PoStatus.FullyReceived;
        }
        audit.Changed("po.commitment_released", po, poBefore, req.Reason);
        return po;
    }
}

public sealed class InvoiceService(PoDbContext db, ActorContext actor, AuditWriter audit, Notifier notifier, SequenceGenerator seq, TimeProvider clock,
    SettingsService settings, PurchaseOrderService pos, UserDirectory users)
{
    public IQueryable<Invoice> Query() => db.Invoices.Include(i => i.Lines).Include(i => i.Discrepancies).Include(i => i.Vendor).Include(i => i.Po);

    public async Task<IQueryable<Invoice>> VisibleAsync(IQueryable<Invoice> q)
    {
        if (actor.InRole(Roles.VendorUser)) { var vid = actor.VendorId; return q.Where(i => i.VendorId == vid); }
        if (actor.InAnyRole(Roles.GlobalViewers)) return q;
        var ids = (await users.EffectiveIdentitiesAsync(actor.RequireUserId())).Select(u => u.Id).ToList();
        var pr = db.Requisitions.Where(p => ids.Contains(p.RequesterId)).Select(p => p.Id);
        return q.Where(i => pr.Contains(i.Po!.PrId));
    }

    public async Task<Invoice> GetVisibleAsync(Guid id) =>
        await (await VisibleAsync(Query())).SingleOrDefaultAsync(i => i.Id == id) ?? throw DomainException.NotFound("Invoice", id);

    public async Task<Invoice> CreateAsync(CreateInvoiceRequest req)
    {
        actor.RequireRole(Roles.VendorUser, Roles.ProcurementOfficer);
        var me = actor.RequireUserId();
        var po = await db.PurchaseOrders.Include(p => p.Lines).Include(p => p.Vendor).SingleOrDefaultAsync(p => p.Id == req.PoId) ?? throw DomainException.NotFound("Purchase order", req.PoId);
        if (actor.InRole(Roles.VendorUser) && po.VendorId != actor.VendorId) throw DomainException.Forbidden("rbac_denied", "This PO belongs to another vendor.");
        if (po.Vendor!.Status != VendorStatus.Approved) throw DomainException.Invalid("vendor_not_approved", $"Vendor {po.Vendor.Name} is {po.Vendor.Status}; invoices cannot be accepted.");
        if (po.Status is not (PoStatus.Acknowledged or PoStatus.PartiallyReceived or PoStatus.FullyReceived))
            throw DomainException.Conflict("po_not_invoiceable", $"PO is '{Json.Snake(po.Status.ToString())}'; invoices need an acknowledged PO.");

        var normalized = Rules.NormalizeInvoiceNo(req.VendorInvoiceNo);
        if (await db.Invoices.AnyAsync(i => i.VendorId == po.VendorId && i.VendorInvoiceNoNormalized == normalized))
            throw DomainException.Conflict("duplicate_invoice", $"Invoice '{req.VendorInvoiceNo}' was already submitted by this vendor.");
        var lineIds = req.Lines.Select(l => l.PoLineId).ToList();
        if (lineIds.Count != lineIds.Distinct().Count()) throw DomainException.Invalid("duplicate_line", "Each PO line may appear only once per invoice.");

        var inv = new Invoice
        {
            Number = await seq.NextAsync("INV"), VendorInvoiceNo = req.VendorInvoiceNo.Trim(), VendorInvoiceNoNormalized = normalized,
            VendorId = po.VendorId, PoId = po.Id, InvoiceDate = req.InvoiceDate, DueDate = req.DueDate, Currency = req.Currency,
            DeclaredTotal = req.DeclaredTotal, SubmittedBy = me, SubmittedAt = clock.GetUtcNow().UtcDateTime, Status = InvoiceStatus.Submitted,
        };
        foreach (var l in req.Lines)
        {
            inv.Lines.Add(new InvoiceLine { InvoiceId = inv.Id, PoLineId = l.PoLineId, Quantity = l.Quantity, UnitPrice = l.UnitPrice, TaxRatePct = l.TaxRatePct });
            var pl = po.Lines.SingleOrDefault(x => x.Id == l.PoLineId);
            if (pl is not null) pl.InvoicedQty += l.Quantity;
        }
        inv.Subtotal = inv.Lines.Sum(l => l.Net);
        inv.TaxTotal = inv.Lines.Sum(l => l.TaxAmount);

        db.Invoices.Add(inv);
        audit.Created("invoice.submit", inv);
        await MatchAsync(inv, po);
        return inv;
    }

    /// <summary>Three-way match: PO (what was ordered) vs GRN (what was accepted) vs invoice (what is billed).</summary>
    private async Task MatchAsync(Invoice inv, PurchaseOrder po)
    {
        var priceTol = await settings.GetDecimalAsync(SettingKeys.PriceTolerancePct);
        var qtyTol = await settings.GetDecimalAsync(SettingKeys.QtyTolerancePct);
        var taxTol = await settings.GetDecimalAsync(SettingKeys.TaxToleranceAbs);
        var found = new List<Discrepancy>();

        void Add(DiscrepancyType t, Guid? lineId, string msg, string? expected, string? actual) =>
            found.Add(new Discrepancy { InvoiceId = inv.Id, Type = t, PoLineId = lineId, Message = msg, Expected = expected, Actual = actual });

        if (inv.Currency != po.Currency) Add(DiscrepancyType.CurrencyMismatch, null, "Invoice currency differs from the PO.", po.Currency, inv.Currency);

        foreach (var l in inv.Lines)
        {
            var pl = po.Lines.FirstOrDefault(x => x.Id == l.PoLineId);
            if (pl is null) { Add(DiscrepancyType.ItemNotOnPo, l.PoLineId, "Invoice line does not reference an item on this PO.", null, l.PoLineId.ToString()); continue; }

            var invoicedBefore = pl.InvoicedQty - l.Quantity;
            var allowed = pl.ReceivedQty * (1 + qtyTol / 100m) - invoicedBefore;
            if (l.Quantity > allowed)
                Add(DiscrepancyType.QuantityExceedsReceipt, pl.Id, $"Line {pl.LineNo}: billed {l.Quantity} but only {Math.Max(0, allowed):0.###} received-and-unbilled.", $"{Math.Max(0, allowed):0.###}", l.Quantity.ToString("0.###"));

            var variance = pl.UnitPrice == 0 ? 0 : Math.Abs(l.UnitPrice - pl.UnitPrice) / pl.UnitPrice * 100m;
            if (variance > priceTol)
                Add(DiscrepancyType.PriceVariance, pl.Id, $"Line {pl.LineNo}: unit price variance {variance:0.##}% exceeds tolerance {priceTol}%.", pl.UnitPrice.ToString("0.##"), l.UnitPrice.ToString("0.##"));

            if (l.TaxRatePct != pl.TaxRatePct)
                Add(DiscrepancyType.TaxMismatch, pl.Id, $"Line {pl.LineNo}: tax rate differs from the PO.", $"{pl.TaxRatePct}%", $"{l.TaxRatePct}%");
        }
        if (inv.DeclaredTotal is { } declared && Math.Abs(declared - inv.Total) > taxTol)
            Add(DiscrepancyType.TotalMismatch, null, "Declared invoice total differs from the sum of lines plus tax.", inv.Total.ToString("0.00"), declared.ToString("0.00"));

        var old = await db.Discrepancies.Where(d => d.InvoiceId == inv.Id).ToListAsync();
        db.Discrepancies.RemoveRange(old);
        inv.Discrepancies.Clear();
        foreach (var d in found) { inv.Discrepancies.Add(d); db.Discrepancies.Add(d); }

        var before = audit.Snapshot(inv);
        var target = found.Count == 0 ? InvoiceStatus.Matched : InvoiceStatus.Exception;
        if (inv.Status != target)
        {
            StateMachines.Invoice.Ensure(inv.Status, target);
            inv.Status = target;
        }
        if (target == InvoiceStatus.Matched) inv.MatchedAt = clock.GetUtcNow().UtcDateTime;
        audit.Changed(target == InvoiceStatus.Matched ? "invoice.auto_matched" : "invoice.match_exception", inv, before,
            found.Count == 0 ? "Within tolerance" : string.Join("; ", found.Select(f => f.Message)));

        if (target == InvoiceStatus.Exception)
            await notifier.NotifyRoleAsync(Roles.ProcurementOfficer, "invoice.exception", $"Invoice {inv.Number} needs review", $"{found.Count} discrepancy(ies) on {inv.VendorInvoiceNo}.", $"/invoices/{inv.Id}", exclude: inv.SubmittedBy);
        else
            await notifier.NotifyRoleAsync(Roles.FinanceApprover, "invoice.matched", $"Invoice {inv.Number} matched", "Ready for payment approval.", $"/invoices/{inv.Id}", exclude: inv.SubmittedBy);
    }

    public async Task<Invoice> RematchAsync(Guid id)
    {
        actor.RequireRole(Roles.ProcurementOfficer, Roles.FinanceApprover);
        var inv = await GetVisibleAsync(id);
        if (inv.Status != InvoiceStatus.Exception) throw DomainException.Conflict("invoice_not_in_exception", "Only invoices in exception can be re-matched.");
        var po = await db.PurchaseOrders.Include(p => p.Lines).SingleAsync(p => p.Id == inv.PoId);
        await MatchAsync(inv, po);
        return inv;
    }

    public async Task<Invoice> ResolveAsync(Guid id, ResolveInvoiceRequest req)
    {
        actor.RequireRole(Roles.ProcurementOfficer, Roles.FinanceApprover);
        var me = actor.RequireUserId();
        var inv = await GetVisibleAsync(id);
        if (inv.SubmittedBy == me) throw DomainException.Forbidden("sod_self_approval", "Separation of duties: you cannot resolve an invoice you submitted.");
        var before = audit.Snapshot(inv);

        if (req.Resolution == InvoiceResolution.Override)
        {
            if (inv.Status != InvoiceStatus.Exception) throw DomainException.Conflict("invoice_not_in_exception", "Only invoices in exception can be overridden.");
            StateMachines.Invoice.Ensure(inv.Status, InvoiceStatus.Matched);
            inv.Status = InvoiceStatus.Matched;
            inv.OverriddenBy = me;
            inv.OverrideReason = req.Reason;
            inv.MatchedAt = clock.GetUtcNow().UtcDateTime;
            audit.Changed("invoice.tolerance_override", inv, before, $"{req.Reason} | {string.Join("; ", inv.Discrepancies.Select(d => d.Message))}");
            await notifier.NotifyRoleAsync(Roles.FinanceApprover, "invoice.matched", $"Invoice {inv.Number} approved with override", req.Reason, $"/invoices/{inv.Id}", exclude: me);
        }
        else
        {
            StateMachines.Invoice.Ensure(inv.Status, InvoiceStatus.Rejected);
            await ReleaseInvoicedQtyAsync(inv);
            inv.Status = InvoiceStatus.Rejected;
            audit.Changed("invoice.reject", inv, before, req.Reason);
            await notifier.NotifyVendorAsync(inv.VendorId, "invoice.rejected", $"Invoice {inv.VendorInvoiceNo} rejected", req.Reason, $"/invoices/{inv.Id}");
        }
        return inv;
    }

    private async Task ReleaseInvoicedQtyAsync(Invoice inv)
    {
        var po = await db.PurchaseOrders.Include(p => p.Lines).SingleAsync(p => p.Id == inv.PoId);
        foreach (var l in inv.Lines)
            if (po.Lines.FirstOrDefault(x => x.Id == l.PoLineId) is { } pl) pl.InvoicedQty -= l.Quantity;
    }

    public async Task<Invoice> MarkReadyToPayAsync(Guid id)
    {
        actor.RequireRole(Roles.FinanceApprover);
        var me = actor.RequireUserId();
        var inv = await GetVisibleAsync(id);
        StateMachines.Invoice.Ensure(inv.Status, InvoiceStatus.ReadyToPay);

        var po = await db.PurchaseOrders.AsNoTracking().Include(p => p.Pr).SingleAsync(p => p.Id == inv.PoId);
        if (inv.SubmittedBy == me || inv.OverriddenBy == me || po.Pr!.RequesterId == me || po.IssuedBy == me)
            throw DomainException.Forbidden("sod_self_approval", "Separation of duties: you cannot mark ready-to-pay an invoice you submitted, overrode, requested or ordered.");
        if (inv.Vendor!.Status != VendorStatus.Approved) throw DomainException.Invalid("vendor_not_approved", $"Vendor is {inv.Vendor.Status}; payment is blocked.");

        var before = audit.Snapshot(inv);
        inv.Status = InvoiceStatus.ReadyToPay;
        inv.ReadyToPayBy = me;
        inv.ReadyToPayAt = clock.GetUtcNow().UtcDateTime;
        audit.Changed("invoice.ready_to_pay", inv, before);
        await notifier.NotifyRoleAsync(Roles.FinanceApprover, "invoice.ready_to_pay", $"Invoice {inv.Number} ready to pay", $"{inv.Total:N2} {inv.Currency} to {inv.Vendor.Name}.", $"/invoices/{inv.Id}", exclude: me);
        return inv;
    }

    public async Task<Invoice> ReleasePaymentAsync(Guid id, PayInvoiceRequest req)
    {
        actor.RequireRole(Roles.FinanceApprover);
        var me = actor.RequireUserId();
        var inv = await GetVisibleAsync(id);
        StateMachines.Invoice.Ensure(inv.Status, InvoiceStatus.Paid);
        if (inv.ReadyToPayBy == me || inv.SubmittedBy == me || inv.OverriddenBy == me)
            throw DomainException.Forbidden("sod_four_eyes", "Separation of duties: payment must be released by someone other than the person who prepared it.");
        if (inv.Vendor!.Status != VendorStatus.Approved) throw DomainException.Invalid("vendor_not_approved", $"Vendor is {inv.Vendor.Status}; payment is blocked.");

        var before = audit.Snapshot(inv);
        inv.Status = InvoiceStatus.Paid;
        inv.PaidBy = me;
        inv.PaidAt = clock.GetUtcNow().UtcDateTime;
        inv.PaymentReference = req.PaymentReference;
        var acct = inv.Vendor.BankAccountNumber;
        inv.PaidToAccount = $"{inv.Vendor.BankName} ****{acct[^Math.Min(4, acct.Length)..]}";
        audit.Changed("invoice.payment_released", inv, before, req.PaymentReference);
        await notifier.NotifyVendorAsync(inv.VendorId, "invoice.paid", $"Payment released for {inv.VendorInvoiceNo}", $"Reference {req.PaymentReference}.", $"/invoices/{inv.Id}");

        await TryAutoClosePoAsync(inv.PoId, inv.Id);
        return inv;
    }

    private async Task TryAutoClosePoAsync(Guid poId, Guid paidInvoiceId)
    {
        var po = await db.PurchaseOrders.Include(p => p.Lines).SingleAsync(p => p.Id == poId);
        if (po.Status != PoStatus.FullyReceived) return;
        if (po.Lines.Any(l => l.InvoicedQty < l.ReceivedQty)) return;
        var open = await db.Invoices.AnyAsync(i => i.PoId == poId && i.Id != paidInvoiceId && i.Status != InvoiceStatus.Paid && i.Status != InvoiceStatus.Rejected);
        if (!open) await pos.CloseCoreAsync(po, "Fully received, invoiced and paid.", cancelBackorders: false);
    }
}
