using System.Net;
using PoDesk.Contracts;

namespace PoDesk.Tests;

public class ConcurrencyTests(ApiFactory factory) : IClassFixture<ApiFactory>
{
    private readonly Api _api = new(factory);

    [Fact]
    public async Task Simultaneous_submissions_can_never_overspend_a_budget()
    {
        var eng = (await _api.Get<List<DepartmentDto>>("admin", "/api/v1/departments")).Single(d => d.Code == "ENG");
        var cc = await _api.PostOk<CostCenterDto>("admin", "/api/v1/cost-centers", new CostCenterRequest("ENG-TIGHT", "Tight budget", eng.Id));
        await _api.PostOk<BudgetDto>("admin", "/api/v1/budgets", new BudgetRequest(cc.Id, "Tight FY", DateTime.UtcNow.AddDays(-1), DateTime.UtcNow.AddYears(1), 100_000m));

        var drafts = new List<PrDto>();
        for (var i = 0; i < 10; i++)
            drafts.Add(await _api.CreatePr("ram.requester", Api.Pr(cc.Id, $"Concurrent {i}", "Office", Api.Line("item", 1, 30_000m))));

        var results = await Task.WhenAll(drafts.Select(d => _api.Post("ram.requester", $"/api/v1/requisitions/{d.Id}/submit")));

        var ok = results.Count(r => r.StatusCode == HttpStatusCode.OK);
        var rejected = results.Where(r => r.StatusCode == HttpStatusCode.Conflict).ToList();
        Assert.Equal(3, ok);                        // 3 x 30,000 fits in 100,000, the 4th cannot
        Assert.Equal(7, rejected.Count);
        foreach (var r in rejected) await Api.Fail(r, 409, "insufficient_budget");

        var budget = await _api.Budget("ENG-TIGHT");
        Assert.Equal(90_000m, budget.Reserved);
        Assert.Equal(10_000m, budget.Available);
        // Reservation ledger agrees with the counter.
        var reserved = await factory.WithDbAsync(db => Microsoft.EntityFrameworkCore.EntityFrameworkQueryableExtensions.ToListAsync(
            db.Reservations.Where(r => r.BudgetId == budget.Id && r.Status == ReservationStatus.Reserved)));
        Assert.Equal(3, reserved.Count);
    }

    [Fact]
    public async Task Double_clicking_approve_records_one_decision_and_a_rival_approver_gets_409()
    {
        var dept = (await _api.Get<List<DepartmentDto>>("admin", "/api/v1/departments")).Single(d => d.Code == "ENG");
        await _api.PostOk<UserDto>("admin", "/api/v1/users", new CreateUserRequest("hari.twin@podesk.local", "Hari Twin", Api.Password, [Roles.DeptApprover], dept.Id));
        var cc = await _api.CostCenter("ENG-001");

        // Same approver, two simultaneous clicks.
        var pr = await _api.SubmitPr("ram.requester", (await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "Double click", "Office", Api.Line("x", 1, 1_000m)))).Id);
        var step = pr.Approvals.Single();
        var both = await Task.WhenAll(Enumerable.Range(0, 2).Select(_ => _api.Post("hari.dept", $"/api/v1/approvals/steps/{step.Id}/approve")));
        Assert.All(both, r => Assert.Equal(HttpStatusCode.OK, r.StatusCode));
        Assert.Equal(PrStatus.Approved, (await _api.Get<PrDto>("admin", $"/api/v1/requisitions/{pr.Id}")).Status);
        var approvedEvents = await factory.WithDbAsync(db => Microsoft.EntityFrameworkCore.EntityFrameworkQueryableExtensions.CountAsync(db.AuditEntries, a => a.EntityId == pr.Id && a.Action == "pr.approved"));
        var stepEvents = await factory.WithDbAsync(db => Microsoft.EntityFrameworkCore.EntityFrameworkQueryableExtensions.CountAsync(db.AuditEntries, a => a.EntityId == step.Id && a.Action == "approval.approve"));
        Assert.Equal(1, approvedEvents);
        Assert.Equal(1, stepEvents);

        // Two different eligible approvers racing for the same step: exactly one wins.
        var pr2 = await _api.SubmitPr("ram.requester", (await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "Race", "Office", Api.Line("x", 1, 1_000m)))).Id);
        var step2 = pr2.Approvals.Single();
        var race = await Task.WhenAll(new[] { "hari.dept", "hari.twin" }.Select(u => _api.Post(u, $"/api/v1/approvals/steps/{step2.Id}/approve")));
        Assert.Equal(1, race.Count(r => r.StatusCode == HttpStatusCode.OK));
        Assert.Equal(1, race.Count(r => r.StatusCode == HttpStatusCode.Conflict));
    }

    [Fact]
    public async Task Concurrent_partial_receipts_never_exceed_the_ordered_quantity()
    {
        var (_, po) = await _api.OfficePoAsync(10, 10);
        var chair = po.Lines.Single(l => l.Sku == "CHAIR-ERGO");

        var results = await Task.WhenAll(Enumerable.Range(0, 5).Select(_ =>
            _api.Post("ram.requester", $"/api/v1/purchase-orders/{po.Id}/receipts", new CreateReceiptRequest([new(chair.Id, 3, 0, null)]))));

        Assert.Equal(3, results.Count(r => r.StatusCode == HttpStatusCode.Created));
        foreach (var r in results.Where(r => r.StatusCode != HttpStatusCode.Created)) await Api.Fail(r, 409, "over_receipt");
        var after = await _api.Get<PoDto>("admin", $"/api/v1/purchase-orders/{po.Id}");
        Assert.Equal(9, after.Lines.Single(l => l.Sku == "CHAIR-ERGO").ReceivedQty);
        Assert.Equal(1, after.Lines.Single(l => l.Sku == "CHAIR-ERGO").OpenBalance);
    }

    [Fact]
    public async Task Concurrent_invoices_cannot_bill_the_same_received_quantity_twice()
    {
        var (_, po) = await _api.OfficePoAsync(10, 10);
        var chair = po.Lines.Single(l => l.Sku == "CHAIR-ERGO");
        await _api.PostOk<ReceiptResult>("ram.requester", $"/api/v1/purchase-orders/{po.Id}/receipts", new CreateReceiptRequest([new(chair.Id, 5, 0, null)]));

        var invoices = await Task.WhenAll(Enumerable.Range(0, 2).Select(i =>
            _api.PostOk<InvoiceDto>("himal.vendor", "/api/v1/invoices", new CreateInvoiceRequest(po.Id, $"RACE-{i}", DateTime.UtcNow, null, "NPR", null, [new(chair.Id, 5, 18_500m, 13)]))));
        Assert.Equal(1, invoices.Count(i => i.Status == InvoiceStatus.Matched));
        var failed = invoices.Single(i => i.Status == InvoiceStatus.Exception);
        Assert.Contains(failed.Discrepancies, d => d.Type == DiscrepancyType.QuantityExceedsReceipt);
    }

    [Fact]
    public async Task Idempotency_key_replays_the_first_response_and_never_double_executes()
    {
        var cc = await _api.CostCenter("ENG-001");
        var req = Api.Pr(cc.Id, "Idempotent create", "Office", Api.Line("x", 1, 1_000m));

        var first = await _api.Post("ram.requester", "/api/v1/requisitions", req, "key-create-1");
        var second = await _api.Post("ram.requester", "/api/v1/requisitions", req, "key-create-1");
        var a = await Api.Read<PrDto>(first);
        var b = await Api.Read<PrDto>(second);
        Assert.Equal(a.Id, b.Id);
        Assert.Equal(a.Number, b.Number);
        Assert.True(second.Headers.Contains("Idempotent-Replayed"));
        Assert.False(first.Headers.Contains("Idempotent-Replayed"));
        Assert.Equal(1, (await _api.Get<List<PrDto>>("ram.requester", "/api/v1/requisitions")).Count(p => p.Title == "Idempotent create"));

        // Same key, different payload -> rejected.
        await Api.Fail(await _api.Post("ram.requester", "/api/v1/requisitions", req with { Title = "Different" }, "key-create-1"), 422, "idempotency_key_reuse");

        // Submitting twice with the same key reserves the budget once.
        var before = (await _api.Budget("ENG-001")).Reserved;
        var s1 = await _api.Post("ram.requester", $"/api/v1/requisitions/{a.Id}/submit", null, "key-submit-1");
        var s2 = await _api.Post("ram.requester", $"/api/v1/requisitions/{a.Id}/submit", null, "key-submit-1");
        Assert.Equal(HttpStatusCode.OK, s1.StatusCode);
        Assert.Equal(HttpStatusCode.OK, s2.StatusCode);
        Assert.Equal(before + 1_000m, (await _api.Budget("ENG-001")).Reserved);
        // Without the key a second submit is a state error.
        await Api.Fail(await _api.Post("ram.requester", $"/api/v1/requisitions/{a.Id}/submit"), 409, "invalid_state_transition");
    }

    [Fact]
    public async Task Parallel_requests_with_one_idempotency_key_execute_exactly_once()
    {
        var cc = await _api.CostCenter("ENG-001");
        var req = Api.Pr(cc.Id, "Parallel idempotent", "Office", Api.Line("x", 1, 1_000m));
        var results = await Task.WhenAll(Enumerable.Range(0, 5).Select(_ => _api.Post("ram.requester", "/api/v1/requisitions", req, "key-parallel")));

        Assert.Contains(results, r => r.StatusCode == HttpStatusCode.Created);
        Assert.All(results, r => Assert.True(r.StatusCode is HttpStatusCode.Created or HttpStatusCode.Conflict));
        Assert.Equal(1, (await _api.Get<List<PrDto>>("ram.requester", "/api/v1/requisitions")).Count(p => p.Title == "Parallel idempotent"));
    }
}
