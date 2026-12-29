using Microsoft.EntityFrameworkCore;
using PoDesk.Contracts;
using PoDesk.Domain.Entities;

namespace PoDesk.Domain.Services;

public sealed class RequisitionService(PoDbContext db, ActorContext actor, AuditWriter audit, Notifier notifier, SequenceGenerator seq,
    TimeProvider clock, BudgetService budgets, ApprovalService approvals, UserDirectory users)
{
    private static readonly string[] Creators = [Roles.Requester, Roles.DeptApprover, Roles.ProcurementOfficer, Roles.FinanceApprover, Roles.ItReviewer];

    public IQueryable<PurchaseRequisition> Query() => db.Requisitions.Include(p => p.Lines).Include(p => p.CostCenter);

    /// <summary>Restricts a query to what the current actor may see.</summary>
    public async Task<IQueryable<PurchaseRequisition>> VisibleAsync(IQueryable<PurchaseRequisition> q)
    {
        if (actor.InAnyRole(Roles.GlobalViewers)) return q;
        var me = actor.RequireUserId();
        var identities = await users.EffectiveIdentitiesAsync(me);
        var roles = identities.SelectMany(i => i.Roles.Select(r => r.Role)).Distinct().ToList();
        var deptIds = identities.Where(i => i.DepartmentId != null && i.Roles.Any(r => r.Role == Roles.DeptApprover)).Select(i => i.DepartmentId!.Value).ToList();
        var ids = identities.Select(i => i.Id).ToList();
        return q.Where(p => ids.Contains(p.RequesterId) || deptIds.Contains(p.DepartmentId)
            || db.ApprovalSteps.Any(s => s.SubjectType == SubjectType.Requisition && s.SubjectId == p.Id && (roles.Contains(s.ApproverRole) || (s.DecidedBy != null && ids.Contains(s.DecidedBy.Value)))));
    }

    public async Task<PurchaseRequisition> GetVisibleAsync(Guid id)
    {
        var pr = await (await VisibleAsync(Query())).SingleOrDefaultAsync(p => p.Id == id) ?? throw DomainException.NotFound("Requisition", id);
        return pr;
    }

    private async Task<PurchaseRequisition> GetOwnedAsync(Guid id)
    {
        var me = actor.RequireUserId();
        var pr = await Query().SingleOrDefaultAsync(p => p.Id == id) ?? throw DomainException.NotFound("Requisition", id);
        if (pr.RequesterId != me) throw DomainException.Forbidden("not_owner", "Only the requester can perform this action.");
        return pr;
    }

    private async Task ApplyAsync(PurchaseRequisition pr, SavePrRequest req, AppUser me)
    {
        var cc = await db.CostCenters.AsNoTracking().SingleOrDefaultAsync(c => c.Id == req.CostCenterId) ?? throw DomainException.Invalid("bad_cost_center", "Unknown cost center.");
        if (me.DepartmentId != cc.DepartmentId)
            throw DomainException.Forbidden("cost_center_not_allowed", "You can only raise requisitions against your own department's cost centers.");
        if (!Categories.All.Contains(req.Category, StringComparer.OrdinalIgnoreCase))
            throw DomainException.Invalid("bad_category", $"Category must be one of: {string.Join(", ", Categories.All)}.");

        var now = clock.GetUtcNow().UtcDateTime;
        pr.Title = req.Title.Trim();
        pr.CostCenterId = cc.Id;
        pr.DepartmentId = cc.DepartmentId;
        pr.Category = Categories.All.First(c => c.Equals(req.Category, StringComparison.OrdinalIgnoreCase));
        pr.Justification = req.Justification.Trim();
        pr.Currency = req.Currency;
        pr.NeededBy = req.NeededBy;

        db.PrLines.RemoveRange(pr.Lines.ToList());
        pr.Lines.Clear();
        var no = 1;
        foreach (var l in req.Lines)
        {
            var line = new PrLine { PrId = pr.Id, LineNo = no++, ItemType = l.ItemType, Quantity = l.Quantity };
            if (l.CatalogItemId is { } cid)
            {
                var item = await db.Catalog.AsNoTracking().SingleOrDefaultAsync(c => c.Id == cid && c.IsActive)
                    ?? throw DomainException.Invalid("bad_catalog_item", $"Catalog item {cid} not found.");
                if (item.ValidFrom > now || (item.ValidTo is { } to && to < now))
                    throw DomainException.Invalid("catalog_price_expired", $"Contract price for {item.Sku} is not currently valid.");
                if (item.Currency != req.Currency)
                    throw DomainException.Invalid("catalog_currency_mismatch", $"Catalog item {item.Sku} is priced in {item.Currency}.");
                line.CatalogItemId = item.Id;
                line.Description = string.IsNullOrWhiteSpace(l.Description) ? item.Name : l.Description!;
                line.Uom = l.Uom ?? item.Uom;
                line.ItemType = item.ItemType;
                line.EstimatedUnitPrice = l.EstimatedUnitPrice ?? item.UnitPrice;
            }
            else
            {
                if (string.IsNullOrWhiteSpace(l.Description)) throw DomainException.Invalid("line_description", $"Line {line.LineNo}: description is required.");
                if (l.EstimatedUnitPrice is not > 0) throw DomainException.Invalid("line_price", $"Line {line.LineNo}: estimated unit price is required.");
                line.Description = l.Description!.Trim();
                line.Uom = l.Uom ?? "ea";
                line.EstimatedUnitPrice = l.EstimatedUnitPrice.Value;
            }
            pr.Lines.Add(line);
            // Children of an already-tracked aggregate must be added explicitly: their client-generated Guid keys
            // would otherwise make EF assume they already exist (UPDATE instead of INSERT).
            if (db.Entry(pr).State != EntityState.Detached) db.PrLines.Add(line);
        }
        pr.TotalAmount = pr.Lines.Sum(l => Money.Round(l.Quantity * l.EstimatedUnitPrice));
    }

    public async Task<PurchaseRequisition> CreateAsync(SavePrRequest req)
    {
        actor.RequireRole(Creators);
        var me = await users.GetAsync(actor.RequireUserId());
        var pr = new PurchaseRequisition
        {
            Number = await seq.NextAsync("PR"), RequesterId = me.Id, CreatedAt = clock.GetUtcNow().UtcDateTime, Status = PrStatus.Draft,
        };
        await ApplyAsync(pr, req, me);
        db.Requisitions.Add(pr);
        audit.Created("pr.create", pr);
        return pr;
    }

    public async Task<PurchaseRequisition> UpdateAsync(Guid id, SavePrRequest req)
    {
        var pr = await GetOwnedAsync(id);
        if (pr.Status is not (PrStatus.Draft or PrStatus.ChangesRequested))
            throw DomainException.Conflict("pr_not_editable", $"Requisition is '{Json.Snake(pr.Status.ToString())}'; edits are only allowed in draft or changes_requested.");
        if (req.ExpectedVersion is { } v && v != pr.Version)
            throw DomainException.Conflict("stale_version", $"Requisition was modified by someone else (version {pr.Version}, you sent {v}).");
        var me = await users.GetAsync(actor.RequireUserId());
        var before = audit.Snapshot(pr);
        await ApplyAsync(pr, req, me);
        audit.Changed("pr.update", pr, before);
        return pr;
    }

    public async Task<PurchaseRequisition> SubmitAsync(Guid id)
    {
        var pr = await GetOwnedAsync(id);
        StateMachines.Requisition.Ensure(pr.Status, PrStatus.Submitted);
        if (pr.Lines.Count == 0 || pr.TotalAmount <= 0) throw DomainException.Invalid("empty_requisition", "Add at least one priced line before submitting.");

        var now = clock.GetUtcNow().UtcDateTime;
        decimal rate = 1m;
        if (pr.Currency != Rules.BaseCurrency)
        {
            var rates = await db.FxRates.AsNoTracking().Where(f => f.Currency == pr.Currency).ToListAsync();
            rate = rates.Where(f => f.EffectiveDate <= now).OrderByDescending(f => f.EffectiveDate).FirstOrDefault()?.RateToBase
                ?? throw DomainException.Invalid("fx_rate_missing", $"No FX rate configured for {pr.Currency}.");
        }

        var before = audit.Snapshot(pr);
        pr.FxRateLocked = rate;
        pr.TotalBase = Money.Round(pr.TotalAmount * rate);
        pr.Status = PrStatus.Submitted;
        pr.SubmittedAt = now;
        pr.ApprovalRound++;

        await budgets.ReserveAsync(SubjectType.Requisition, pr.Id, pr.CostCenterId, pr.TotalBase.Value);
        await approvals.StartAsync(SubjectType.Requisition, pr.Id, pr.Number, pr.RequesterId, pr.DepartmentId, pr.Category, pr.TotalBase.Value, pr.ApprovalRound);
        audit.Changed("pr.submit", pr, before);
        return pr;
    }

    public async Task<PurchaseRequisition> CancelAsync(Guid id, string? reason)
    {
        var pr = await GetOwnedAsync(id);
        StateMachines.Requisition.Ensure(pr.Status, PrStatus.Cancelled);
        var before = audit.Snapshot(pr);
        var wasReserved = pr.Status is PrStatus.Submitted or PrStatus.Approved;
        pr.Status = PrStatus.Cancelled;
        if (wasReserved)
        {
            await approvals.CancelOpenStepsAsync(SubjectType.Requisition, pr.Id, "Requisition cancelled by requester.");
            await budgets.ReleaseReservedAsync(SubjectType.Requisition, pr.Id, "Requisition cancelled");
        }
        audit.Changed("pr.cancel", pr, before, reason);
        return pr;
    }

    // ---- approval outcomes ----
    public async Task OnApprovalOutcomeAsync(Guid prId, ApprovalOutcome outcome, string? comment)
    {
        var pr = await db.Requisitions.SingleAsync(p => p.Id == prId);
        var before = audit.Snapshot(pr);
        switch (outcome)
        {
            case ApprovalOutcome.Approved:
                StateMachines.Requisition.Ensure(pr.Status, PrStatus.Approved);
                pr.Status = PrStatus.Approved;
                audit.Changed("pr.approved", pr, before);
                await notifier.NotifyUsersAsync([pr.RequesterId], "pr.approved", $"{pr.Number} approved", $"{pr.Title} was fully approved.", $"/requisitions/{pr.Id}");
                await notifier.NotifyRoleAsync(Roles.ProcurementOfficer, "pr.approved", $"{pr.Number} ready for sourcing", $"{pr.Title} is approved; start an RFQ or issue a PO.", $"/requisitions/{pr.Id}", exclude: pr.RequesterId);
                break;
            case ApprovalOutcome.Rejected:
                StateMachines.Requisition.Ensure(pr.Status, PrStatus.Rejected);
                pr.Status = PrStatus.Rejected;
                await budgets.ReleaseReservedAsync(SubjectType.Requisition, pr.Id, "Requisition rejected");
                audit.Changed("pr.rejected", pr, before, comment);
                await notifier.NotifyUsersAsync([pr.RequesterId], "pr.rejected", $"{pr.Number} rejected", comment ?? "Your requisition was rejected.", $"/requisitions/{pr.Id}");
                break;
            case ApprovalOutcome.ChangesRequested:
                StateMachines.Requisition.Ensure(pr.Status, PrStatus.ChangesRequested);
                pr.Status = PrStatus.ChangesRequested;
                await budgets.ReleaseReservedAsync(SubjectType.Requisition, pr.Id, "Changes requested");
                audit.Changed("pr.changes_requested", pr, before, comment);
                await notifier.NotifyUsersAsync([pr.RequesterId], "pr.changes_requested", $"{pr.Number}: changes requested", comment ?? "Please revise and resubmit.", $"/requisitions/{pr.Id}");
                break;
        }
    }

    public async Task<Attachment> AddAttachmentAsync(Guid prId, string fileName, string contentType, byte[] content)
    {
        var pr = await GetOwnedAsync(prId);
        if (pr.Status is not (PrStatus.Draft or PrStatus.ChangesRequested))
            throw DomainException.Conflict("pr_not_editable", "Attachments can only be added in draft or changes_requested.");
        if (content.Length == 0 || content.Length > Rules.MaxAttachmentBytes)
            throw DomainException.Invalid("attachment_size", $"Attachment must be between 1 byte and {Rules.MaxAttachmentBytes / 1024 / 1024} MB.");
        var a = new Attachment
        {
            EntityType = nameof(PurchaseRequisition), EntityId = pr.Id, FileName = Path.GetFileName(fileName), ContentType = contentType,
            SizeBytes = content.Length, Content = content, UploadedBy = pr.RequesterId, UploadedAt = clock.GetUtcNow().UtcDateTime,
        };
        db.Attachments.Add(a);
        audit.Event("pr.attachment_added", nameof(PurchaseRequisition), pr.Id, new { a.FileName, a.SizeBytes });
        return a;
    }
}
