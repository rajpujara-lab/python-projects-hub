using Microsoft.EntityFrameworkCore;
using PoDesk.Contracts;
using PoDesk.Domain.Entities;

namespace PoDesk.Domain.Services;

public sealed record QuoteTotals(decimal Subtotal, decimal Tax, decimal Total);

public sealed record QuoteComparison(Quote Quote, QuoteTotals Totals, bool LowestPrice, bool FastestDelivery, bool LongestWarranty, decimal Score);

/// <summary>RFQ with sealed bidding: quotes are invisible to the buying side until the deadline has passed.</summary>
public sealed class RfqService(PoDbContext db, ActorContext actor, AuditWriter audit, Notifier notifier, SequenceGenerator seq, TimeProvider clock)
{
    public static QuoteTotals Totals(Quote q, IEnumerable<PrLine> prLines)
    {
        var qty = prLines.ToDictionary(l => l.Id, l => l.Quantity);
        var subtotal = q.Lines.Sum(l => Money.Round(qty.GetValueOrDefault(l.PrLineId) * l.UnitPrice));
        var tax = Money.Round(subtotal * q.TaxRatePct / 100m);
        return new QuoteTotals(subtotal, tax, subtotal + tax);
    }

    public RfqStatus EffectiveStatus(Rfq r) =>
        r.Status == RfqStatus.Open && clock.GetUtcNow().UtcDateTime >= r.Deadline ? RfqStatus.Closed : r.Status;

    public bool IsSealed(Rfq r) => EffectiveStatus(r) == RfqStatus.Open;

    private IQueryable<Rfq> Query() => db.Rfqs.Include(r => r.Invitations).Include(r => r.Quotes).ThenInclude(q => q.Lines);

    public async Task<Rfq> GetAsync(Guid id)
    {
        var rfq = await Query().SingleOrDefaultAsync(r => r.Id == id) ?? throw DomainException.NotFound("RFQ", id);
        if (actor.InRole(Roles.VendorUser) && !rfq.Invitations.Any(i => i.VendorId == actor.VendorId))
            throw DomainException.NotFound("RFQ", id);
        return rfq;
    }

    public async Task<List<Rfq>> ListAsync()
    {
        var all = await Query().OrderByDescending(r => r.CreatedAt).ToListAsync();
        if (actor.InRole(Roles.VendorUser)) all = all.Where(r => r.Invitations.Any(i => i.VendorId == actor.VendorId)).ToList();
        return all;
    }

    private void CloseIfDue(Rfq r)
    {
        if (r.Status == RfqStatus.Open && EffectiveStatus(r) == RfqStatus.Closed)
        {
            var before = audit.Snapshot(r);
            StateMachines.Rfq.Ensure(r.Status, RfqStatus.Closed);
            r.Status = RfqStatus.Closed;
            audit.Changed("rfq.closed", r, before, "Deadline reached; bids unsealed.");
        }
    }

    public async Task<int> CloseDueAsync()
    {
        var now = clock.GetUtcNow().UtcDateTime;
        var due = await db.Rfqs.Where(r => r.Status == RfqStatus.Open && r.Deadline <= now).ToListAsync();
        foreach (var r in due)
        {
            CloseIfDue(r);
            await notifier.NotifyUsersAsync([r.CreatedBy], "rfq.closed", $"{r.Number} bidding closed", "Quotes are now open for comparison.", $"/rfqs/{r.Id}");
        }
        return due.Count;
    }

    public async Task<Rfq> CreateAsync(CreateRfqRequest req)
    {
        actor.RequireRole(Roles.ProcurementOfficer);
        var now = clock.GetUtcNow().UtcDateTime;
        var pr = await db.Requisitions.AsNoTracking().SingleOrDefaultAsync(p => p.Id == req.PrId) ?? throw DomainException.NotFound("Requisition", req.PrId);
        if (pr.Status != PrStatus.Approved) throw DomainException.Conflict("pr_not_approved", "RFQs can only be raised for approved requisitions.");
        if (req.Deadline <= now) throw DomainException.Invalid("bad_deadline", "Deadline must be in the future.");
        if (await db.Rfqs.AnyAsync(r => r.PrId == pr.Id && r.Status != RfqStatus.Cancelled))
            throw DomainException.Conflict("rfq_exists", "An RFQ already exists for this requisition.");

        var vendorIds = req.VendorIds.Distinct().ToList();
        var vendors = await db.Vendors.AsNoTracking().Where(v => vendorIds.Contains(v.Id)).ToListAsync();
        if (vendors.Count != vendorIds.Count) throw DomainException.Invalid("unknown_vendor", "One or more vendors do not exist.");
        var bad = vendors.FirstOrDefault(v => v.Status != VendorStatus.Approved);
        if (bad is not null) throw DomainException.Invalid("vendor_not_approved", $"Vendor {bad.Name} is not approved.");

        var rfq = new Rfq
        {
            Number = await seq.NextAsync("RFQ"), PrId = pr.Id, Deadline = req.Deadline, Notes = req.Notes,
            CreatedBy = actor.RequireUserId(), CreatedAt = now, Status = RfqStatus.Open,
            Invitations = vendorIds.Select(id => new RfqInvitation { VendorId = id }).ToList(),
        };
        db.Rfqs.Add(rfq);
        audit.Created("rfq.create", rfq);
        foreach (var v in vendors)
            await notifier.NotifyVendorAsync(v.Id, "rfq.invited", $"RFQ {rfq.Number}: invitation to quote", $"Submit your sealed quote before {rfq.Deadline:u}.", $"/rfqs/{rfq.Id}");
        return rfq;
    }

    public async Task<Quote> SubmitQuoteAsync(Guid rfqId, SubmitQuoteRequest req)
    {
        actor.RequireRole(Roles.VendorUser);
        var vendorId = actor.VendorId ?? throw DomainException.Forbidden("rbac_denied", "Your account is not linked to a vendor.");
        var rfq = await GetAsync(rfqId);
        if (EffectiveStatus(rfq) != RfqStatus.Open) throw DomainException.Conflict("rfq_closed", "The bidding deadline has passed.");
        if (!rfq.Invitations.Any(i => i.VendorId == vendorId)) throw DomainException.Forbidden("not_invited", "Your company was not invited to this RFQ.");

        var prLines = await db.PrLines.AsNoTracking().Where(l => l.PrId == rfq.PrId).ToListAsync();
        var submitted = req.Lines.Select(l => l.PrLineId).ToList();
        if (submitted.Count != submitted.Distinct().Count() || submitted.Count != prLines.Count || prLines.Any(l => !submitted.Contains(l.Id)))
            throw DomainException.Invalid("incomplete_quote", "A quote must price every requisition line exactly once.");

        var existing = rfq.Quotes.SingleOrDefault(q => q.VendorId == vendorId);
        var now = clock.GetUtcNow().UtcDateTime;
        if (existing is null)
        {
            existing = new Quote { RfqId = rfq.Id, VendorId = vendorId };
            db.Quotes.Add(existing);
            rfq.Quotes.Add(existing);
        }
        else
        {
            db.QuoteLines.RemoveRange(existing.Lines.ToList());
            existing.Lines.Clear();
        }
        existing.Status = QuoteStatus.Submitted;
        existing.DeliveryDays = req.DeliveryDays;
        existing.WarrantyMonths = req.WarrantyMonths;
        existing.TaxRatePct = req.TaxRatePct;
        existing.Notes = req.Notes;
        existing.SubmittedBy = actor.RequireUserId();
        existing.SubmittedAt = now;
        foreach (var l in req.Lines)
        {
            var line = new QuoteLine { QuoteId = existing.Id, PrLineId = l.PrLineId, UnitPrice = l.UnitPrice };
            existing.Lines.Add(line);
            db.QuoteLines.Add(line);
        }

        // Sealed bidding: the audit record carries no prices, only the fact of submission.
        audit.Event("rfq.quote_submitted", nameof(Rfq), rfq.Id, new { vendorId, quoteId = existing.Id });
        return existing;
    }

    public async Task<List<QuoteComparison>> CompareAsync(Guid rfqId)
    {
        var rfq = await GetAsync(rfqId);
        if (actor.InRole(Roles.VendorUser)) throw DomainException.Forbidden("rbac_denied", "Vendors cannot see competing quotes.");
        if (IsSealed(rfq)) throw DomainException.Forbidden("rfq_sealed", "Bids are sealed until the deadline has passed.");

        var prLines = await db.PrLines.AsNoTracking().Where(l => l.PrId == rfq.PrId).ToListAsync();
        var quotes = rfq.Quotes.Where(q => q.Status != QuoteStatus.Withdrawn).ToList();
        if (quotes.Count == 0) return [];
        var totals = quotes.ToDictionary(q => q.Id, q => Totals(q, prLines));

        var minTotal = totals.Values.Min(t => t.Total);
        var minDays = quotes.Min(q => q.DeliveryDays);
        var maxWarranty = quotes.Max(q => q.WarrantyMonths);
        var maxDays = quotes.Max(q => q.DeliveryDays);

        return quotes.Select(q =>
        {
            var t = totals[q.Id];
            var price = t.Total == 0 ? 0 : minTotal / t.Total;
            var speed = q.DeliveryDays <= 0 ? 1m : (minDays <= 0 ? 1m : (decimal)minDays / q.DeliveryDays);
            var warranty = maxWarranty == 0 ? 1m : (decimal)q.WarrantyMonths / maxWarranty;
            var score = Math.Round(100m * (0.6m * price + 0.25m * speed + 0.15m * warranty), 2);
            return new QuoteComparison(q, t, t.Total == minTotal, q.DeliveryDays == minDays && maxDays >= minDays, q.WarrantyMonths == maxWarranty, score);
        }).OrderByDescending(c => c.Score).ToList();
    }

    public async Task<Rfq> AwardAsync(Guid rfqId, AwardRequest req)
    {
        actor.RequireRole(Roles.ProcurementOfficer);
        var rfq = await GetAsync(rfqId);
        CloseIfDue(rfq);
        var pr = await db.Requisitions.AsNoTracking().SingleAsync(p => p.Id == rfq.PrId);
        if (pr.RequesterId == actor.UserId) throw DomainException.Forbidden("sod_conflict_of_interest", "You cannot award an RFQ for your own requisition.");
        if (rfq.Status != RfqStatus.Closed) throw DomainException.Conflict("rfq_not_closed", $"RFQ is '{Json.Snake(rfq.Status.ToString())}'; it can only be awarded after the deadline.");
        var winner = rfq.Quotes.SingleOrDefault(q => q.Id == req.QuoteId && q.Status == QuoteStatus.Submitted) ?? throw DomainException.Invalid("bad_quote", "Quote not found on this RFQ.");

        var before = audit.Snapshot(rfq);
        StateMachines.Rfq.Ensure(rfq.Status, RfqStatus.Awarded);
        rfq.Status = RfqStatus.Awarded;
        rfq.AwardedQuoteId = winner.Id;
        rfq.AwardReason = req.Reason;
        winner.Status = QuoteStatus.Awarded;
        foreach (var q in rfq.Quotes.Where(q => q.Id != winner.Id && q.Status == QuoteStatus.Submitted)) q.Status = QuoteStatus.Lost;
        audit.Changed("rfq.award", rfq, before, req.Reason);
        await notifier.NotifyVendorAsync(winner.VendorId, "rfq.awarded", $"RFQ {rfq.Number} awarded to you", "Expect a purchase order shortly.", $"/rfqs/{rfq.Id}");
        foreach (var q in rfq.Quotes.Where(q => q.Status == QuoteStatus.Lost))
            await notifier.NotifyVendorAsync(q.VendorId, "rfq.lost", $"RFQ {rfq.Number} closed", "Thank you for quoting; the award went to another vendor.", $"/rfqs/{rfq.Id}");
        return rfq;
    }

    public async Task<Rfq> CancelAsync(Guid rfqId, string? reason)
    {
        actor.RequireRole(Roles.ProcurementOfficer);
        var rfq = await GetAsync(rfqId);
        var before = audit.Snapshot(rfq);
        StateMachines.Rfq.Ensure(rfq.Status, RfqStatus.Cancelled);
        rfq.Status = RfqStatus.Cancelled;
        audit.Changed("rfq.cancel", rfq, before, reason);
        return rfq;
    }
}
