using System.Text.Json;
using Microsoft.EntityFrameworkCore;
using PoDesk.Contracts;
using PoDesk.Domain;
using PoDesk.Domain.Entities;
using PoDesk.Domain.Services;

namespace PoDesk.Api;

/// <summary>Builds response DTOs from fresh, untracked reads so clients always see committed state and current version tokens.</summary>
public sealed class Mapper(PoDbContext db, RfqService rfqs)
{
    public static UserDto User(AppUser u) =>
        new(u.Id, u.Email, u.DisplayName, u.Roles.Select(r => r.Role).Order().ToArray(), u.DepartmentId, u.VendorId, u.ApprovalLimitBase, u.IsActive);

    public static VendorDto Vendor(Vendor v) =>
        new(v.Id, v.Code, v.Name, v.Email, v.Address, v.Phone, v.PanNumber, v.VatNumber, v.Status, v.BankName, v.BankAccountName, v.BankAccountNumber, v.CreatedAt, v.ApprovedBy, v.Version);

    public static BankChangeDto BankChange(VendorBankChange c, string vendorName) =>
        new(c.Id, c.VendorId, vendorName, c.NewBankName, c.NewBankAccountName, c.NewBankAccountNumber, c.Reason, c.Status, c.RequestedBy, c.FirstApprovedBy, c.SecondApprovedBy, c.CreatedAt, c.AppliedAt);

    public static CatalogItemDto Catalog(CatalogItem c, string vendorName) =>
        new(c.Id, c.VendorId, vendorName, c.Sku, c.Name, c.Category, c.Uom, c.UnitPrice, c.Currency, c.ItemType, c.ValidFrom, c.ValidTo, c.IsActive);

    public static BudgetDto Budget(Budget b, string ccCode) =>
        new(b.Id, b.CostCenterId, ccCode, b.Name, b.StartDate, b.EndDate, b.Allocated, b.Reserved, b.Committed, b.Available, b.Version);

    public static ApprovalRuleDto Rule(ApprovalRule r) =>
        new(r.Id, r.Name, r.MinAmount, r.MaxAmount, r.DepartmentId, r.Category, r.ApproverRole, r.Stage, r.SlaHours, r.IsActive);

    public static AuditDto Audit(AuditEntry a) =>
        new(a.Id, a.Timestamp, a.ActorId, a.ActorEmail, a.Action, a.EntityType, a.EntityId, a.Reason, a.BeforeJson, a.AfterJson, a.DiffJson, a.IpAddress, a.RequestId);

    public static ReceiptDto Receipt(GoodsReceipt g, IReadOnlyDictionary<Guid, PoLine> lines) =>
        new(g.Id, g.Number, g.PoId, g.ReceivedBy, g.ReceivedAt, g.DeliveryNote, g.Notes,
            g.Lines.Select(l => new ReceiptLineDto(l.PoLineId, lines.TryGetValue(l.PoLineId, out var pl) ? pl.LineNo : 0, pl?.Description ?? "", l.QuantityAccepted, l.QuantityRejected, l.RejectReason)).ToList());

    private async Task<Dictionary<Guid, string>> NamesAsync(IEnumerable<Guid?> ids)
    {
        var list = ids.Where(i => i.HasValue).Select(i => i!.Value).Distinct().ToList();
        return await db.Users.AsNoTracking().Where(u => list.Contains(u.Id)).ToDictionaryAsync(u => u.Id, u => u.DisplayName);
    }

    // ---- requisitions ----
    public async Task<List<PrDto>> PrsAsync(IReadOnlyCollection<Guid> ids, bool detail)
    {
        var prs = await db.Requisitions.AsNoTracking().Include(p => p.Lines).Include(p => p.CostCenter).Where(p => ids.Contains(p.Id)).ToListAsync();
        var attachments = detail
            ? await db.Attachments.AsNoTracking().Where(a => a.EntityType == nameof(PurchaseRequisition) && ids.Contains(a.EntityId))
                .Select(a => new { a.EntityId, Dto = new AttachmentDto(a.Id, a.FileName, a.ContentType, a.SizeBytes, a.UploadedAt, a.UploadedBy) }).ToListAsync()
            : [];
        var steps = detail ? await StepsAsync(SubjectType.Requisition, ids) : [];
        var names = await NamesAsync(prs.Select(p => (Guid?)p.RequesterId));
        var order = ids.Select((id, i) => (id, i)).ToDictionary(x => x.id, x => x.i);

        return prs.OrderBy(p => order[p.Id]).Select(p => new PrDto(p.Id, p.Number, p.Title, p.Status, p.RequesterId, names.GetValueOrDefault(p.RequesterId, "?"), p.DepartmentId, p.CostCenterId,
            p.CostCenter?.Code ?? "", p.Category, p.Justification, p.Currency, p.FxRateLocked, p.TotalAmount, p.TotalBase, p.NeededBy, p.CreatedAt, p.SubmittedAt, p.ApprovalRound, p.Version,
            p.Lines.OrderBy(l => l.LineNo).Select(l => new PrLineDto(l.Id, l.LineNo, l.CatalogItemId, l.Description, l.ItemType, l.Quantity, l.Uom, l.EstimatedUnitPrice, Money.Round(l.Quantity * l.EstimatedUnitPrice))).ToList(),
            attachments.Where(a => a.EntityId == p.Id).Select(a => a.Dto).ToList(),
            steps.Where(s => s.SubjectId == p.Id).ToList())).ToList();
    }

    public async Task<PrDto> PrAsync(Guid id) => (await PrsAsync([id], true)).Single();

    // ---- approvals ----
    public async Task<List<ApprovalStepDto>> StepsAsync(SubjectType type, IReadOnlyCollection<Guid> subjectIds)
    {
        var steps = await db.ApprovalSteps.AsNoTracking().Where(s => s.SubjectType == type && subjectIds.Contains(s.SubjectId)).OrderBy(s => s.Round).ThenBy(s => s.Stage).ToListAsync();
        return await StepDtosAsync(steps);
    }

    public async Task<List<ApprovalStepDto>> StepDtosAsync(List<ApprovalStep> steps)
    {
        var names = await NamesAsync(steps.Select(s => s.DecidedBy));
        return steps.Select(s => new ApprovalStepDto(s.Id, s.SubjectType, s.SubjectId, s.SubjectNumber, s.Round, s.Stage, s.ApproverRole, s.DepartmentScopeId, s.Status, s.AmountBase,
            s.DecidedBy, s.DecidedBy is { } d ? names.GetValueOrDefault(d) : null, s.OnBehalfOf, s.DecidedAt, s.Comment, s.DueAt, s.EscalationLevel, s.EscalatedToRole, s.Version)).ToList();
    }

    // ---- RFQ ----
    public async Task<List<RfqDto>> RfqsAsync(IReadOnlyCollection<Guid> ids)
    {
        var list = await db.Rfqs.AsNoTracking().Include(r => r.Invitations).Include(r => r.Quotes).Where(r => ids.Contains(r.Id)).ToListAsync();
        var prIds = list.Select(r => r.PrId).Distinct().ToList();
        var prs = await db.Requisitions.AsNoTracking().Where(p => prIds.Contains(p.Id)).ToDictionaryAsync(p => p.Id);
        var order = ids.Select((id, i) => (id, i)).ToDictionary(x => x.id, x => x.i);
        return list.OrderBy(r => order[r.Id]).Select(r => new RfqDto(r.Id, r.Number, r.PrId, prs[r.PrId].Number, rfqs.EffectiveStatus(r), r.Deadline, r.Notes, r.CreatedBy, r.CreatedAt,
            r.Invitations.Select(i => i.VendorId).ToList(), r.Quotes.Count(q => q.Status != QuoteStatus.Withdrawn), rfqs.IsSealed(r), r.AwardedQuoteId, prs[r.PrId].Currency)).ToList();
    }

    public async Task<RfqDto> RfqAsync(Guid id) => (await RfqsAsync([id])).Single();

    public async Task<QuoteDto> QuoteAsync(Quote q, Guid prId, QuoteComparison? cmp = null)
    {
        var prLines = await db.PrLines.AsNoTracking().Where(l => l.PrId == prId).ToDictionaryAsync(l => l.Id);
        var vendor = await db.Vendors.AsNoTracking().Where(v => v.Id == q.VendorId).Select(v => v.Name).SingleAsync();
        var totals = RfqService.Totals(q, prLines.Values);
        return new QuoteDto(q.Id, q.RfqId, q.VendorId, vendor, q.Status, totals.Subtotal, totals.Tax, totals.Total, q.DeliveryDays, q.WarrantyMonths, q.TaxRatePct, q.Notes, q.SubmittedAt,
            q.Lines.Select(l => new QuoteLineDto(l.PrLineId, prLines[l.PrLineId].Description, prLines[l.PrLineId].Quantity, l.UnitPrice, Money.Round(prLines[l.PrLineId].Quantity * l.UnitPrice))).ToList(),
            cmp?.LowestPrice, cmp?.FastestDelivery, cmp?.LongestWarranty, cmp?.Score);
    }

    // ---- purchase orders ----
    public async Task<List<PoDto>> PosAsync(IReadOnlyCollection<Guid> ids)
    {
        var list = await db.PurchaseOrders.AsNoTracking().Include(p => p.Lines).Include(p => p.Vendor).Include(p => p.Pr).Where(p => ids.Contains(p.Id)).ToListAsync();
        var cos = await db.ChangeOrders.AsNoTracking().Where(c => ids.Contains(c.PoId) && c.Status == ChangeOrderStatus.PendingApproval).ToListAsync();
        var order = ids.Select((id, i) => (id, i)).ToDictionary(x => x.id, x => x.i);
        return list.OrderBy(p => order[p.Id]).Select(p =>
        {
            var open = p.Status is PoStatus.Issued or PoStatus.Acknowledged or PoStatus.PartiallyReceived;
            var co = cos.FirstOrDefault(c => c.PoId == p.Id);
            return new PoDto(p.Id, p.Number, p.PrId, p.Pr!.Number, p.VendorId, p.Vendor!.Name, p.Status, p.CurrentVersion, p.AcknowledgedVersion, open && p.AcknowledgedVersion < p.CurrentVersion,
                p.Currency, p.FxRate, p.Subtotal, p.TaxTotal, p.Total, p.SubtotalBase, p.CommittedBase, p.PaymentTerms, p.DeliveryDate, p.WarrantyMonths, p.IssuedBy, p.IssuedAt, p.AcknowledgedAt, p.Version,
                p.Lines.OrderBy(l => l.LineNo).Select(l => new PoLineDto(l.Id, l.LineNo, l.PrLineId, l.Sku, l.Description, l.ItemType, l.Uom, l.Quantity, l.UnitPrice, l.TaxRatePct, l.ReceivedQty,
                    l.RejectedQty, l.CancelledQty, l.InvoicedQty, l.OpenBalance, PoMath.LineNet(l.Quantity, l.UnitPrice))).ToList(),
                co is null ? null : ChangeOrder(co));
        }).ToList();
    }

    public async Task<PoDto> PoAsync(Guid id) => (await PosAsync([id])).Single();

    public static ChangeOrderDto ChangeOrder(ChangeOrder c) =>
        new(c.Id, c.Number, c.PoId, c.FromVersion, c.ToVersion, c.Status, c.Reason, c.OldSubtotalBase, c.NewSubtotalBase, c.DeltaBase, c.RequiresApproval, c.RequestedBy, c.CreatedAt, c.AppliedAt,
            JsonSerializer.Deserialize<List<ChangeOrderLineRequest>>(c.ProposedLinesJson, Json.Options) ?? []);

    // ---- invoices ----
    public async Task<List<InvoiceDto>> InvoicesAsync(IReadOnlyCollection<Guid> ids)
    {
        var list = await db.Invoices.AsNoTracking().Include(i => i.Lines).Include(i => i.Discrepancies).Include(i => i.Vendor).Include(i => i.Po).ThenInclude(p => p!.Lines)
            .Where(i => ids.Contains(i.Id)).ToListAsync();
        var order = ids.Select((id, i) => (id, i)).ToDictionary(x => x.id, x => x.i);
        return list.OrderBy(i => order[i.Id]).Select(i => new InvoiceDto(i.Id, i.Number, i.VendorInvoiceNo, i.VendorId, i.Vendor!.Name, i.PoId, i.Po!.Number, i.Status, i.InvoiceDate, i.DueDate,
            i.Currency, i.Subtotal, i.TaxTotal, i.Total, i.DeclaredTotal, i.SubmittedBy, i.SubmittedAt, i.MatchedAt, i.OverriddenBy, i.OverrideReason, i.ReadyToPayBy, i.ReadyToPayAt, i.PaidBy, i.PaidAt,
            i.PaymentReference, i.Version,
            i.Lines.Select(l => new InvoiceLineDto(l.Id, l.PoLineId, i.Po.Lines.FirstOrDefault(p => p.Id == l.PoLineId)?.LineNo ?? 0, i.Po.Lines.FirstOrDefault(p => p.Id == l.PoLineId)?.Description ?? "(not on PO)",
                l.Quantity, l.UnitPrice, l.TaxRatePct, l.TaxAmount, l.Net + l.TaxAmount)).ToList(),
            i.Discrepancies.Select(d => new DiscrepancyDto(d.Id, d.Type, d.PoLineId, d.Message, d.Expected, d.Actual)).ToList())).ToList();
    }

    public async Task<InvoiceDto> InvoiceAsync(Guid id) => (await InvoicesAsync([id])).Single();
}
