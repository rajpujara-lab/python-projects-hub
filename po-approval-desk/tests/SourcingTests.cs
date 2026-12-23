using PoDesk.Contracts;

namespace PoDesk.Tests;

public class SourcingTests(ApiFactory factory) : IClassFixture<ApiFactory>
{
    private readonly Api _api = new(factory);

    [Fact]
    public async Task Sealed_bidding_rfq_comparison_award_and_po_from_winning_quote()
    {
        var cc = await _api.CostCenter("ENG-001");
        var pr = await _api.SubmitPr("ram.requester", (await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "Chairs by RFQ", "Office", Api.Line("chairs", 5, 20_000m)))).Id);
        pr = await _api.ApproveAll(pr.Id);
        var himal = await _api.Vendor("Himal");
        var everest = await _api.Vendor("Everest");
        var annapurna = await _api.Vendor("Annapurna");
        var now = factory.Clock.GetUtcNow().UtcDateTime;

        await Api.Fail(await _api.Post("pooja.procurement", "/api/v1/rfqs", new CreateRfqRequest(pr.Id, now.AddHours(-1), [himal.Id])), 422, "bad_deadline");
        var rfq = await _api.PostOk<RfqDto>("pooja.procurement", "/api/v1/rfqs", new CreateRfqRequest(pr.Id, now.AddDays(2), [himal.Id, everest.Id], "Please quote delivered prices"));
        Assert.Equal(RfqStatus.Open, rfq.Status);
        Assert.True(rfq.Sealed);
        await Api.Fail(await _api.Post("pooja.procurement", "/api/v1/purchase-orders", new CreatePoRequest(pr.Id, himal.Id, null, null, null)), 409, "rfq_in_progress");

        var lineId = pr.Lines.Single().Id;
        await _api.PostOk<QuoteDto>("himal.vendor", $"/api/v1/rfqs/{rfq.Id}/quotes", new SubmitQuoteRequest([new(lineId, 19_000m)], 7, 12, 13));
        await _api.PostOk<QuoteDto>("everest.vendor", $"/api/v1/rfqs/{rfq.Id}/quotes", new SubmitQuoteRequest([new(lineId, 18_500m)], 10, 24, 13));
        // A vendor that was not invited cannot even see the RFQ.
        Assert.Equal(System.Net.HttpStatusCode.NotFound, (await _api.Post("annapurna.vendor", $"/api/v1/rfqs/{rfq.Id}/quotes", new SubmitQuoteRequest([new(lineId, 1m)], 1, 1, 13))).StatusCode);
        // Incomplete quotes are refused; resubmission before the deadline replaces the earlier quote.
        await Api.Fail(await _api.Post("himal.vendor", $"/api/v1/rfqs/{rfq.Id}/quotes", new SubmitQuoteRequest([new(Guid.NewGuid(), 1m)], 1, 1, 13)), 422, "incomplete_quote");
        await _api.PostOk<QuoteDto>("himal.vendor", $"/api/v1/rfqs/{rfq.Id}/quotes", new SubmitQuoteRequest([new(lineId, 18_900m)], 7, 12, 13));

        // Sealed: the buying side sees nothing before the deadline; vendors only their own quote.
        await Api.Fail(await _api.GetRaw("pooja.procurement", $"/api/v1/rfqs/{rfq.Id}/quotes"), 403, "rfq_sealed");
        await Api.Fail(await _api.GetRaw("pooja.procurement", $"/api/v1/rfqs/{rfq.Id}/comparison"), 403, "rfq_sealed");
        await Api.Fail(await _api.Post("pooja.procurement", $"/api/v1/rfqs/{rfq.Id}/award", new AwardRequest(Guid.NewGuid(), "too early")), 409, "rfq_not_closed");
        var own = await _api.Get<List<QuoteDto>>("himal.vendor", $"/api/v1/rfqs/{rfq.Id}/quotes");
        Assert.Single(own);
        Assert.Equal("Himal Office Supplies Pvt. Ltd.", own[0].VendorName);
        Assert.Single(await _api.Get<List<RfqDto>>("everest.vendor", "/api/v1/rfqs"));

        factory.Clock.Advance(TimeSpan.FromDays(3));
        await Api.Fail(await _api.Post("everest.vendor", $"/api/v1/rfqs/{rfq.Id}/quotes", new SubmitQuoteRequest([new(lineId, 1m)], 1, 1, 13)), 409, "rfq_closed");

        var cmp = await _api.Get<ComparisonDto>("pooja.procurement", $"/api/v1/rfqs/{rfq.Id}/comparison");
        Assert.Equal(RfqStatus.Closed, cmp.Rfq.Status);
        Assert.Equal(2, cmp.Quotes.Count);
        var qE = cmp.Quotes.Single(q => q.VendorId == everest.Id);
        var qH = cmp.Quotes.Single(q => q.VendorId == himal.Id);
        Assert.Equal(104_525m, qE.Total);                 // 5 x 18,500 + 13% VAT
        Assert.True(qE.LowestPrice); Assert.False(qH.LowestPrice);
        Assert.True(qH.FastestDelivery); Assert.True(qE.LongestWarranty);

        await Api.Fail(await _api.Post("pooja.procurement", $"/api/v1/rfqs/{rfq.Id}/award", new AwardRequest(qE.Id, "ok")), 400, "validation_failed");
        await _api.PostOk<RfqDto>("pooja.procurement", $"/api/v1/rfqs/{rfq.Id}/award", new AwardRequest(qE.Id, "Best price and longest warranty"));
        await Api.Fail(await _api.Post("pooja.procurement", "/api/v1/purchase-orders", new CreatePoRequest(pr.Id, null, qH.Id, null, null)), 409, "quote_not_awarded");

        var before = await _api.Budget("ENG-001");
        var po = await _api.IssuePo("pooja.procurement", new CreatePoRequest(pr.Id, null, qE.Id, "Net 45", null));
        Assert.Equal(everest.Id, po.VendorId);
        Assert.Equal(18_500m, po.Lines.Single().UnitPrice);
        Assert.Equal(24, po.WarrantyMonths);
        Assert.Equal(92_500m, po.SubtotalBase);
        var after = await _api.Budget("ENG-001");
        Assert.Equal(before.Reserved - 100_000m, after.Reserved);          // PR hold released ...
        Assert.Equal(before.Committed + 92_500m, after.Committed);         // ... and converted to the PO commitment

        var pdf = await (await _api.GetRaw("pooja.procurement", $"/api/v1/purchase-orders/{po.Id}/pdf")).Content.ReadAsByteArrayAsync();
        Assert.Equal("%PDF-", System.Text.Encoding.ASCII.GetString(pdf, 0, 5));
        Assert.Contains(po.Number, System.Text.Encoding.ASCII.GetString(pdf));
        var html = await (await _api.GetRaw("everest.vendor", $"/api/v1/purchase-orders/{po.Id}/print")).Content.ReadAsStringAsync();
        Assert.Contains(po.Number, html);
        // Another vendor cannot read this PO.
        Assert.Equal(System.Net.HttpStatusCode.NotFound, (await _api.GetRaw("himal.vendor", $"/api/v1/purchase-orders/{po.Id}")).StatusCode);
    }

    [Fact]
    public async Task Change_orders_are_versioned_and_only_re_approved_above_the_tolerance()
    {
        var b0 = await _api.Budget("ENG-001");
        var (_, po) = await _api.OfficePoAsync(10, 100);     // subtotal 250,000
        var chair = po.Lines.Single(l => l.Sku == "CHAIR-ERGO");

        // +2% (within the 5% tolerance): applied immediately as v2.
        var co1 = await _api.PostOk<ChangeOrderDto>("pooja.procurement", $"/api/v1/purchase-orders/{po.Id}/change-orders",
            new ChangeOrderRequest("Price indexation", [new(chair.Id, 10, 19_000m)]));
        Assert.Equal(ChangeOrderStatus.Applied, co1.Status);
        Assert.False(co1.RequiresApproval);
        po = await _api.Get<PoDto>("pooja.procurement", $"/api/v1/purchase-orders/{po.Id}");
        Assert.Equal(2, po.CurrentVersion);
        Assert.True(po.NeedsAcknowledgement);
        Assert.Equal(b0.Committed + 255_000m, (await _api.Budget("ENG-001")).Committed);
        po = await _api.AcknowledgePo("himal.vendor", po.Id);
        Assert.False(po.NeedsAcknowledgement);

        // +37%: needs approval; budget for the delta is reserved meanwhile.
        var co2 = await _api.PostOk<ChangeOrderDto>("pooja.procurement", $"/api/v1/purchase-orders/{po.Id}/change-orders",
            new ChangeOrderRequest("Extra chairs for new floor", [new(chair.Id, 15, 19_000m)]));
        Assert.Equal(ChangeOrderStatus.PendingApproval, co2.Status);
        Assert.True(co2.RequiresApproval);
        Assert.Equal(95_000m, co2.DeltaBase);
        Assert.Equal(b0.Reserved + 95_000m, (await _api.Budget("ENG-001")).Reserved);
        await Api.Fail(await _api.Post("pooja.procurement", $"/api/v1/purchase-orders/{po.Id}/change-orders", new ChangeOrderRequest("another", [new(chair.Id, 16, 19_000m)])), 409, "change_order_pending");
        Assert.Equal(2, (await _api.Get<PoDto>("admin", $"/api/v1/purchase-orders/{po.Id}")).CurrentVersion);

        var steps = await _api.Get<List<ApprovalStepDto>>("admin", $"/api/v1/approvals/steps?type=ChangeOrder&subjectId={co2.Id}");
        Assert.Equal(2, steps.Count);
        // The requester of the change order cannot approve it.
        await Api.Fail(await _api.Post("pooja.procurement", $"/api/v1/approvals/steps/{steps.First(s => s.Stage == 1).Id}/approve"), 403);
        await _api.PostOk<ApprovalStepDto>("hari.dept", $"/api/v1/approvals/steps/{steps.Single(s => s.Stage == 1).Id}/approve");
        await _api.PostOk<ApprovalStepDto>("fiona.finance", $"/api/v1/approvals/steps/{steps.Single(s => s.Stage == 2).Id}/approve");

        po = await _api.Get<PoDto>("admin", $"/api/v1/purchase-orders/{po.Id}");
        Assert.Equal(3, po.CurrentVersion);
        Assert.Equal(15, po.Lines.Single(l => l.Sku == "CHAIR-ERGO").Quantity);
        var b = await _api.Budget("ENG-001");
        Assert.Equal(b0.Committed + 350_000m, b.Committed);
        Assert.Equal(b0.Reserved, b.Reserved);

        var versions = await _api.Get<List<PoVersionDto>>("pooja.procurement", $"/api/v1/purchase-orders/{po.Id}/versions");
        Assert.Equal([1, 2, 3], versions.Select(v => v.VersionNo).ToArray());

        // A rejected change order releases its reservation and leaves the PO untouched.
        var co3 = await _api.PostOk<ChangeOrderDto>("pooja.procurement", $"/api/v1/purchase-orders/{po.Id}/change-orders", new ChangeOrderRequest("Huge expansion", [new(chair.Id, 40, 19_000m)]));
        var step3 = (await _api.Get<List<ApprovalStepDto>>("admin", $"/api/v1/approvals/steps?type=ChangeOrder&subjectId={co3.Id}")).Single(s => s.Stage == 1);
        await _api.PostOk<ApprovalStepDto>("hari.dept", $"/api/v1/approvals/steps/{step3.Id}/reject", new DecisionRequest("Not justified"));
        Assert.Equal(b0.Reserved, (await _api.Budget("ENG-001")).Reserved);
        Assert.Equal(3, (await _api.Get<PoDto>("admin", $"/api/v1/purchase-orders/{po.Id}")).CurrentVersion);
        Assert.Contains(await _api.Get<List<ChangeOrderDto>>("pooja.procurement", $"/api/v1/purchase-orders/{po.Id}/change-orders"), c => c.Id == co3.Id && c.Status == ChangeOrderStatus.Rejected);

        // Cannot drop below what was already received.
        await _api.PostOk<ReceiptResult>("ram.requester", $"/api/v1/purchase-orders/{po.Id}/receipts", new CreateReceiptRequest([new(chair.Id, 6, 0, null)]));
        await Api.Fail(await _api.Post("pooja.procurement", $"/api/v1/purchase-orders/{po.Id}/change-orders", new ChangeOrderRequest("shrink", [new(chair.Id, 5, 19_000m)])), 422, "qty_below_received");
        // Reductions never need approval and release committed funds.
        var co4 = await _api.PostOk<ChangeOrderDto>("pooja.procurement", $"/api/v1/purchase-orders/{po.Id}/change-orders", new ChangeOrderRequest("Reduce order", [new(chair.Id, 12, 19_000m)]));
        Assert.Equal(ChangeOrderStatus.Applied, co4.Status);
        Assert.Equal(b0.Committed + 350_000m - 57_000m, (await _api.Budget("ENG-001")).Committed);
    }

    [Fact]
    public async Task Cancelling_a_po_releases_the_commitment_and_closes_the_requisition()
    {
        var b0 = await _api.Budget("ENG-001");
        var (pr, po) = await _api.OfficePoAsync(2, 10);
        Assert.Equal(b0.Committed + 43_500m, (await _api.Budget("ENG-001")).Committed);
        po = await _api.PostOk<PoDto>("pooja.procurement", $"/api/v1/purchase-orders/{po.Id}/cancel", new ReviewRequest("Vendor withdrew"));
        Assert.Equal(PoStatus.Cancelled, po.Status);
        Assert.Equal(b0.Committed, (await _api.Budget("ENG-001")).Committed);
        Assert.Equal(PrStatus.Closed, (await _api.Get<PrDto>("admin", $"/api/v1/requisitions/{pr.Id}")).Status);
    }
}
