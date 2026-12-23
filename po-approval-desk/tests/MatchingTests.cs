using PoDesk.Contracts;

namespace PoDesk.Tests;

public class MatchingTests(ApiFactory factory) : IClassFixture<ApiFactory>
{
    private readonly Api _api = new(factory);

    private async Task<(PoDto Po, PoLineDto Chair, PoLineDto Paper)> ReceivedPoAsync(decimal receivedChairs = 10)
    {
        var (_, po) = await _api.OfficePoAsync(10, 100);
        var chair = po.Lines.Single(l => l.Sku == "CHAIR-ERGO");
        var paper = po.Lines.Single(l => l.Sku == "PAPER-A4");
        await _api.PostOk<ReceiptResult>("ram.requester", $"/api/v1/purchase-orders/{po.Id}/receipts",
            new CreateReceiptRequest([new(chair.Id, receivedChairs, 0, null), new(paper.Id, 100, 0, null)]));
        return (po, chair, paper);
    }

    private Task<HttpResponseMessage> Invoice(Guid poId, string number, Guid lineId, decimal qty, decimal price, decimal tax = 13, string who = "himal.vendor") =>
        _api.Post(who, "/api/v1/invoices", new CreateInvoiceRequest(poId, number, DateTime.UtcNow, null, "NPR", null, [new(lineId, qty, price, tax)]));

    [Fact]
    public async Task Price_variance_inside_tolerance_is_auto_approved_and_outside_goes_to_the_discrepancy_queue()
    {
        var (po, chair, _) = await ReceivedPoAsync();

        var within = await Api.Read<InvoiceDto>(await Invoice(po.Id, "TOL-1", chair.Id, 2, 18_592.50m));   // +0.5%
        Assert.Equal(InvoiceStatus.Matched, within.Status);

        var outside = await Api.Read<InvoiceDto>(await Invoice(po.Id, "TOL-2", chair.Id, 2, 19_055m));      // +3%
        Assert.Equal(InvoiceStatus.Exception, outside.Status);
        var d = Assert.Single(outside.Discrepancies);
        Assert.Equal(DiscrepancyType.PriceVariance, d.Type);

        var queue = await _api.Get<List<InvoiceDto>>("pooja.procurement", "/api/v1/invoices/discrepancy-queue");
        Assert.Contains(queue, i => i.Id == outside.Id);
        Assert.DoesNotContain(queue, i => i.Id == within.Id);

        // The tolerance is configurable and changes are audited.
        await _api.PutSetting("admin", "match.price_tolerance_pct", "5");
        var relaxed = await Api.Read<InvoiceDto>(await Invoice(po.Id, "TOL-3", chair.Id, 1, 19_055m));
        Assert.Equal(InvoiceStatus.Matched, relaxed.Status);
        await _api.PutSetting("admin", "match.price_tolerance_pct", "1");
        var audit = await _api.Get<PagedResult<AuditDto>>("anil.auditor", "/api/v1/audit?action=setting.update");
        Assert.Contains(audit.Items, a => a.AfterJson!.Contains("match.price_tolerance_pct"));
    }

    [Fact]
    public async Task Duplicate_invoice_numbers_are_blocked_per_vendor_case_insensitively()
    {
        var (po, chair, _) = await ReceivedPoAsync();
        await Api.Read<InvoiceDto>(await Invoice(po.Id, "Inv-DUP-1", chair.Id, 1, 18_500m));
        await Api.Fail(await Invoice(po.Id, " inv-dup-1 ", chair.Id, 1, 18_500m), 409, "duplicate_invoice");
    }

    [Fact]
    public async Task Billing_more_than_received_or_with_a_wrong_tax_rate_creates_discrepancies()
    {
        var (po, chair, _) = await ReceivedPoAsync(receivedChairs: 4);

        var over = await Api.Read<InvoiceDto>(await Invoice(po.Id, "QTY-1", chair.Id, 8, 18_500m));
        Assert.Equal(InvoiceStatus.Exception, over.Status);
        Assert.Contains(over.Discrepancies, d => d.Type == DiscrepancyType.QuantityExceedsReceipt);

        var tax = await Api.Read<InvoiceDto>(await Invoice(po.Id, "TAX-1", chair.Id, 1, 18_500m, tax: 15));
        Assert.Contains(tax.Discrepancies, d => d.Type == DiscrepancyType.TaxMismatch);

        var unknown = await Api.Read<InvoiceDto>(await _api.Post("himal.vendor", "/api/v1/invoices",
            new CreateInvoiceRequest(po.Id, "ITEM-1", DateTime.UtcNow, null, "NPR", null, [new(Guid.NewGuid(), 1, 100m, 13)])));
        Assert.Contains(unknown.Discrepancies, d => d.Type == DiscrepancyType.ItemNotOnPo);

        var total = await Api.Read<InvoiceDto>(await _api.Post("himal.vendor", "/api/v1/invoices",
            new CreateInvoiceRequest(po.Id, "TOT-1", DateTime.UtcNow, null, "NPR", 99_999m, [new(chair.Id, 1, 18_500m, 13)])));
        Assert.Contains(total.Discrepancies, d => d.Type == DiscrepancyType.TotalMismatch);
    }

    [Fact]
    public async Task Late_goods_receipt_lets_an_exception_invoice_be_rematched()
    {
        var (po, chair, _) = await ReceivedPoAsync(receivedChairs: 5);
        var inv = await Api.Read<InvoiceDto>(await Invoice(po.Id, "LATE-1", chair.Id, 8, 18_500m));
        Assert.Equal(InvoiceStatus.Exception, inv.Status);

        // Still short: re-match keeps it in exception.
        inv = await _api.PostOk<InvoiceDto>("pooja.procurement", $"/api/v1/invoices/{inv.Id}/rematch");
        Assert.Equal(InvoiceStatus.Exception, inv.Status);

        await _api.PostOk<ReceiptResult>("ram.requester", $"/api/v1/purchase-orders/{po.Id}/receipts", new CreateReceiptRequest([new(chair.Id, 3, 0, null)]));
        inv = await _api.PostOk<InvoiceDto>("pooja.procurement", $"/api/v1/invoices/{inv.Id}/rematch");
        Assert.Equal(InvoiceStatus.Matched, inv.Status);
        Assert.Empty(inv.Discrepancies);
    }

    [Fact]
    public async Task Exceptions_can_be_overridden_with_a_reason_or_rejected_and_every_step_is_audited()
    {
        var (po, chair, _) = await ReceivedPoAsync();
        var bad = await Api.Read<InvoiceDto>(await Invoice(po.Id, "OVR-1", chair.Id, 2, 19_055m));
        var other = await Api.Read<InvoiceDto>(await Invoice(po.Id, "OVR-2", chair.Id, 3, 19_055m));
        Assert.Equal(InvoiceStatus.Exception, bad.Status);

        // The vendor cannot resolve; a reason is mandatory; payment is blocked while in exception.
        await Api.Fail(await _api.Post("himal.vendor", $"/api/v1/invoices/{bad.Id}/resolve", new ResolveInvoiceRequest(InvoiceResolution.Override, "please approve")), 403);
        await Api.Fail(await _api.Post("pooja.procurement", $"/api/v1/invoices/{bad.Id}/resolve", new ResolveInvoiceRequest(InvoiceResolution.Override, "ok")), 400, "validation_failed");
        await Api.Fail(await _api.Post("fiona.finance", $"/api/v1/invoices/{bad.Id}/ready-to-pay"), 409, "invalid_state_transition");

        var matched = await _api.PostOk<InvoiceDto>("pooja.procurement", $"/api/v1/invoices/{bad.Id}/resolve", new ResolveInvoiceRequest(InvoiceResolution.Override, "Approved price increase per contract amendment"));
        Assert.Equal(InvoiceStatus.Matched, matched.Status);
        Assert.NotNull(matched.OverriddenBy);
        // Finance (a different person from the overrider) can now release it for payment.
        await _api.PostOk<InvoiceDto>("fiona.finance", $"/api/v1/invoices/{bad.Id}/ready-to-pay");

        var before = (await _api.Get<PoDto>("admin", $"/api/v1/purchase-orders/{po.Id}")).Lines.Single(l => l.Sku == "CHAIR-ERGO").InvoicedQty;
        var rejected = await _api.PostOk<InvoiceDto>("prakash.procurement", $"/api/v1/invoices/{other.Id}/resolve", new ResolveInvoiceRequest(InvoiceResolution.Reject, "Wrong price, please re-issue"));
        Assert.Equal(InvoiceStatus.Rejected, rejected.Status);
        var after = (await _api.Get<PoDto>("admin", $"/api/v1/purchase-orders/{po.Id}")).Lines.Single(l => l.Sku == "CHAIR-ERGO").InvoicedQty;
        Assert.Equal(before - 3, after);

        var audit = await _api.Get<PagedResult<AuditDto>>("anil.auditor", $"/api/v1/audit?entityId={bad.Id}");
        var ovr = audit.Items.Single(a => a.Action == "invoice.tolerance_override");
        Assert.Contains("contract amendment", ovr.Reason);
    }
}
