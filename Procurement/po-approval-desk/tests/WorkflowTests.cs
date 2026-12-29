using PoDesk.Contracts;

namespace PoDesk.Tests;

public sealed record ReceiptResult(ReceiptDto Receipt, PoDto PurchaseOrder);

public class WorkflowTests(ApiFactory factory) : IClassFixture<ApiFactory>
{
    private readonly Api _api = new(factory);

    [Fact]
    public async Task Full_procure_to_pay_lifecycle_with_partial_receipts_and_two_invoices()
    {
        var before = await _api.Budget("ENG-001");
        var cc = await _api.CostCenter("ENG-001");
        var chair = await _api.CatalogItem("CHAIR-ERGO");
        var ream = await _api.CatalogItem("PAPER-A4");

        var pr = await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "Office refresh", "Office", Api.Line("chairs", 10, chair.UnitPrice, chair.Id), Api.Line("paper", 100, ream.UnitPrice, ream.Id)));
        Assert.Equal(PrStatus.Draft, pr.Status);
        Assert.Equal(250_000m, pr.TotalAmount);

        pr = await _api.SubmitPr("ram.requester", pr.Id);
        Assert.Equal(PrStatus.Submitted, pr.Status);
        Assert.Equal(250_000m, pr.TotalBase);
        Assert.Equal(before.Reserved + 250_000m, (await _api.Budget("ENG-001")).Reserved);
        // >= 100k: department approval (stage 1) then finance approval (stage 2).
        Assert.Equal([1, 2], pr.Approvals.Select(a => a.Stage).Order().ToArray());
        Assert.Contains(pr.Approvals, a => a.Stage == 2 && a.Status == StepStatus.Waiting);

        pr = await _api.ApproveAll(pr.Id);
        Assert.Equal(PrStatus.Approved, pr.Status);

        var himal = await _api.Vendor("Himal");
        var po = await _api.IssuePo("pooja.procurement", new CreatePoRequest(pr.Id, himal.Id, null, null, null));
        Assert.Equal(PoStatus.Issued, po.Status);
        Assert.Equal(282_500m, po.Total);
        var afterPo = await _api.Budget("ENG-001");
        Assert.Equal(before.Reserved, afterPo.Reserved);
        Assert.Equal(before.Committed + 250_000m, afterPo.Committed);

        // Goods cannot be received before the vendor acknowledges the PO.
        var chairLine = po.Lines.Single(l => l.Sku == "CHAIR-ERGO");
        var paperLine = po.Lines.Single(l => l.Sku == "PAPER-A4");
        await Api.Fail(await _api.Post("ram.requester", $"/api/v1/purchase-orders/{po.Id}/receipts",
            new CreateReceiptRequest([new(chairLine.Id, 1, 0, null)])), 409, "po_not_receivable");

        po = await _api.AcknowledgePo("himal.vendor", po.Id);
        Assert.Equal(PoStatus.Acknowledged, po.Status);

        // GRN #1: partial shipment with one damaged chair.
        var r1 = await _api.PostOk<ReceiptResult>("ram.requester", $"/api/v1/purchase-orders/{po.Id}/receipts",
            new CreateReceiptRequest([new(chairLine.Id, 6, 1, "damaged"), new(paperLine.Id, 100, 0, null)], "DN-1"));
        Assert.Equal(PoStatus.PartiallyReceived, r1.PurchaseOrder.Status);
        Assert.Equal(4, r1.PurchaseOrder.Lines.Single(l => l.Sku == "CHAIR-ERGO").OpenBalance);
        Assert.Equal(1, r1.PurchaseOrder.Lines.Single(l => l.Sku == "CHAIR-ERGO").RejectedQty);
        Assert.Equal(PrStatus.PartiallyReceived, (await _api.Get<PrDto>("admin", $"/api/v1/requisitions/{pr.Id}")).Status);

        // Invoice #1 matches PO and GRN exactly -> auto-approved.
        var inv1 = await _api.PostOk<InvoiceDto>("himal.vendor", "/api/v1/invoices", new CreateInvoiceRequest(po.Id, "INV-001", DateTime.UtcNow, null, "NPR", 198_880m,
            [new(chairLine.Id, 6, 18_500m, 13), new(paperLine.Id, 100, 650m, 13)]));
        Assert.Equal(InvoiceStatus.Matched, inv1.Status);
        Assert.Empty(inv1.Discrepancies);
        Assert.Equal(198_880m, inv1.Total);

        inv1 = await _api.PostOk<InvoiceDto>("fiona.finance", $"/api/v1/invoices/{inv1.Id}/ready-to-pay");
        Assert.Equal(InvoiceStatus.ReadyToPay, inv1.Status);
        // Four-eyes: the person who prepared the payment cannot release it.
        await Api.Fail(await _api.Post("fiona.finance", $"/api/v1/invoices/{inv1.Id}/release-payment", new PayInvoiceRequest("BANK-1")), 403, "sod_four_eyes");
        inv1 = await _api.PostOk<InvoiceDto>("faisal.finance", $"/api/v1/invoices/{inv1.Id}/release-payment", new PayInvoiceRequest("BANK-1"));
        Assert.Equal(InvoiceStatus.Paid, inv1.Status);

        // GRN #2 + vendor can't deliver the last chair: cancel the backorder, releasing its budget.
        await _api.PostOk<ReceiptResult>("ram.requester", $"/api/v1/purchase-orders/{po.Id}/receipts", new CreateReceiptRequest([new(chairLine.Id, 3, 0, null)]));
        po = await _api.PostOk<PoDto>("pooja.procurement", $"/api/v1/purchase-orders/{po.Id}/cancel-backorder", new CancelBackorderRequest(chairLine.Id, null, "Vendor cannot supply"));
        Assert.Equal(PoStatus.FullyReceived, po.Status);
        Assert.Equal(before.Committed + 250_000m - 18_500m, (await _api.Budget("ENG-001")).Committed);

        var inv2 = await _api.PostOk<InvoiceDto>("himal.vendor", "/api/v1/invoices", new CreateInvoiceRequest(po.Id, "INV-002", DateTime.UtcNow, null, "NPR", 62_715m,
            [new(chairLine.Id, 3, 18_500m, 13)]));
        Assert.Equal(InvoiceStatus.Matched, inv2.Status);
        await _api.PostOk<InvoiceDto>("fiona.finance", $"/api/v1/invoices/{inv2.Id}/ready-to-pay");
        await _api.PostOk<InvoiceDto>("faisal.finance", $"/api/v1/invoices/{inv2.Id}/release-payment", new PayInvoiceRequest("BANK-2"));

        // Fully received + fully invoiced + paid -> PO and PR close automatically.
        Assert.Equal(PoStatus.Closed, (await _api.Get<PoDto>("admin", $"/api/v1/purchase-orders/{po.Id}")).Status);
        Assert.Equal(PrStatus.Closed, (await _api.Get<PrDto>("admin", $"/api/v1/requisitions/{pr.Id}")).Status);

        var audit = await _api.Get<PagedResult<AuditDto>>("anil.auditor", $"/api/v1/audit?entityId={po.Id}&limit=100");
        Assert.Contains(audit.Items, a => a.Action == "po.issue");
        Assert.Contains(audit.Items, a => a.Action == "po.close");
    }

    [Fact]
    public async Task Rejected_and_cancelled_requisitions_release_their_budget_hold()
    {
        var cc = await _api.CostCenter("ENG-001");
        var start = await _api.Budget("ENG-001");

        var rejected = await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "Rejected one", "Office", Api.Line("desk", 2, 25_000m)));
        rejected = await _api.SubmitPr("ram.requester", rejected.Id);
        Assert.Equal(start.Reserved + 50_000m, (await _api.Budget("ENG-001")).Reserved);
        var step = rejected.Approvals.Single(a => a.Status == StepStatus.Pending);
        await _api.PostOk<ApprovalStepDto>("hari.dept", $"/api/v1/approvals/steps/{step.Id}/reject", new DecisionRequest("Not needed"));
        Assert.Equal(PrStatus.Rejected, (await _api.Get<PrDto>("ram.requester", $"/api/v1/requisitions/{rejected.Id}")).Status);
        Assert.Equal(start.Reserved, (await _api.Budget("ENG-001")).Reserved);

        var cancelled = await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "Cancelled one", "Office", Api.Line("desk", 2, 25_000m)));
        await _api.SubmitPr("ram.requester", cancelled.Id);
        cancelled = await _api.PostOk<PrDto>("ram.requester", $"/api/v1/requisitions/{cancelled.Id}/cancel", new ReviewRequest("changed my mind"));
        Assert.Equal(PrStatus.Cancelled, cancelled.Status);
        Assert.All(cancelled.Approvals, a => Assert.Equal(StepStatus.Cancelled, a.Status));
        Assert.Equal(start.Reserved, (await _api.Budget("ENG-001")).Reserved);
    }

    [Fact]
    public async Task Changes_requested_reopens_editing_and_resubmission_starts_a_new_approval_round()
    {
        var cc = await _api.CostCenter("ENG-001");
        var pr = await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "Needs rework", "Office", Api.Line("monitor stand", 4, 5_000m)));
        pr = await _api.SubmitPr("ram.requester", pr.Id);

        // Locked while under approval.
        await Api.Fail(await _api.Put("ram.requester", $"/api/v1/requisitions/{pr.Id}", Api.Pr(cc.Id, "x", "Office", Api.Line("y", 1, 10m))), 409, "pr_not_editable");

        await _api.PostOk<ApprovalStepDto>("hari.dept", $"/api/v1/approvals/steps/{pr.Approvals.Single().Id}/request-changes", new DecisionRequest("Reduce quantity"));
        pr = await _api.Get<PrDto>("ram.requester", $"/api/v1/requisitions/{pr.Id}");
        Assert.Equal(PrStatus.ChangesRequested, pr.Status);

        var edited = await _api.Put("ram.requester", $"/api/v1/requisitions/{pr.Id}", Api.Pr(cc.Id, "Reworked", "Office", Api.Line("monitor stand", 2, 5_000m)) with { ExpectedVersion = pr.Version });
        pr = await Api.Read<PrDto>(edited);
        Assert.Equal(10_000m, pr.TotalAmount);

        // Stale optimistic version is rejected.
        await Api.Fail(await _api.Put("ram.requester", $"/api/v1/requisitions/{pr.Id}", Api.Pr(cc.Id, "Again", "Office", Api.Line("a", 1, 10m)) with { ExpectedVersion = pr.Version - 1 }), 409, "stale_version");

        pr = await _api.SubmitPr("ram.requester", pr.Id);
        Assert.Equal(2, pr.ApprovalRound);
        Assert.Equal(2, pr.Approvals.Select(a => a.Round).Distinct().Count());
        pr = await _api.ApproveAll(pr.Id);
        Assert.Equal(PrStatus.Approved, pr.Status);
    }

    [Fact]
    public async Task Multi_currency_requisition_locks_the_fx_rate_at_submission()
    {
        var cc = await _api.CostCenter("ENG-001");
        var pr = await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "Imported hardware", "Office", Api.Line("switch", 2, 1_000m)) with { Currency = "USD" });
        pr = await _api.SubmitPr("ram.requester", pr.Id);
        Assert.Equal(133.50m, pr.FxRate);
        Assert.Equal(267_000m, pr.TotalBase);

        await _api.PostOk<FxRateDto>("fiona.finance", "/api/v1/fx-rates", new FxRateRequest("USD", 140m, DateTime.UtcNow.Date));
        var again = await _api.Get<PrDto>("ram.requester", $"/api/v1/requisitions/{pr.Id}");
        Assert.Equal(133.50m, again.FxRate);
    }
}
