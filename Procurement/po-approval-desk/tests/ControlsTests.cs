using Microsoft.Data.Sqlite;
using Microsoft.EntityFrameworkCore;
using PoDesk.Contracts;
using PoDesk.Domain.Entities;

namespace PoDesk.Tests;

public class ControlsTests(ApiFactory factory) : IClassFixture<ApiFactory>
{
    private readonly Api _api = new(factory);

    private async Task<UserDto> CreateUser(string local, string[] roles, bool eng = true)
    {
        var dept = (await _api.Get<List<DepartmentDto>>("admin", "/api/v1/departments")).Single(d => d.Code == (eng ? "ENG" : "OPS"));
        return await _api.PostOk<UserDto>("admin", "/api/v1/users", new CreateUserRequest($"{local}@podesk.local", local, Api.Password, roles, dept.Id));
    }

    [Fact]
    public async Task Requester_cannot_approve_own_requisition_even_when_holding_the_approver_role()
    {
        await CreateUser("dual.role", [Roles.Requester, Roles.DeptApprover]);
        var cc = await _api.CostCenter("ENG-001");
        var pr = await _api.SubmitPr("dual.role", (await _api.CreatePr("dual.role", Api.Pr(cc.Id, "Own request", "Office", Api.Line("pens", 10, 100m)))).Id);

        var step = pr.Approvals.Single();
        await Api.Fail(await _api.Post("dual.role", $"/api/v1/approvals/steps/{step.Id}/approve"), 403, "sod_self_approval");
        // An unrelated requester is not an approver at all.
        await Api.Fail(await _api.Post("sita.requester", $"/api/v1/approvals/steps/{step.Id}/approve"), 403, "rbac_denied");
        // A dept approver of another department is out of scope.
        await Api.Fail(await _api.Post("gita.dept", $"/api/v1/approvals/steps/{step.Id}/approve"), 403, "rbac_denied");
        await _api.PostOk<ApprovalStepDto>("hari.dept", $"/api/v1/approvals/steps/{step.Id}/approve");
    }

    [Fact]
    public async Task One_person_cannot_approve_two_steps_of_the_same_requisition()
    {
        await CreateUser("combo.approver", [Roles.DeptApprover, Roles.FinanceApprover]);
        var cc = await _api.CostCenter("ENG-001");
        var pr = await _api.SubmitPr("ram.requester", (await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "Big one", "Office", Api.Line("racks", 1, 300_000m)))).Id);

        var dept = pr.Approvals.Single(a => a.ApproverRole == Roles.DeptApprover);
        await _api.PostOk<ApprovalStepDto>("combo.approver", $"/api/v1/approvals/steps/{dept.Id}/approve");
        pr = await _api.Get<PrDto>("admin", $"/api/v1/requisitions/{pr.Id}");
        var fin = pr.Approvals.Single(a => a.ApproverRole == Roles.FinanceApprover);
        Assert.Equal(StepStatus.Pending, fin.Status);
        await Api.Fail(await _api.Post("combo.approver", $"/api/v1/approvals/steps/{fin.Id}/approve"), 403, "sod_single_approval");
        await _api.PostOk<ApprovalStepDto>("fiona.finance", $"/api/v1/approvals/steps/{fin.Id}/approve");
    }

    [Fact]
    public async Task Marking_your_own_invoice_ready_to_pay_is_blocked()
    {
        await CreateUser("buyer.finance", [Roles.ProcurementOfficer, Roles.FinanceApprover]);
        var (_, po) = await _api.OfficePoAsync(2, 10);
        var chair = po.Lines.Single(l => l.Sku == "CHAIR-ERGO");
        await _api.PostOk<ReceiptResult>("ram.requester", $"/api/v1/purchase-orders/{po.Id}/receipts", new CreateReceiptRequest([new(chair.Id, 2, 0, null)]));

        var inv = await _api.PostOk<InvoiceDto>("buyer.finance", "/api/v1/invoices", new CreateInvoiceRequest(po.Id, "SOD-1", DateTime.UtcNow, null, "NPR", null, [new(chair.Id, 2, 18_500m, 13)]));
        Assert.Equal(InvoiceStatus.Matched, inv.Status);
        await Api.Fail(await _api.Post("buyer.finance", $"/api/v1/invoices/{inv.Id}/ready-to-pay"), 403, "sod_self_approval");
        await _api.PostOk<InvoiceDto>("fiona.finance", $"/api/v1/invoices/{inv.Id}/ready-to-pay");
    }

    [Fact]
    public async Task Roles_are_enforced_on_the_server()
    {
        var cc = await _api.CostCenter("ENG-001");
        // Auditors are read-only; vendors cannot raise requisitions or see internal data.
        await Api.Fail(await _api.Post("anil.auditor", "/api/v1/requisitions", Api.Pr(cc.Id, "nope", "Office", Api.Line("x", 1, 10m))), 403);
        await Api.Fail(await _api.Post("himal.vendor", "/api/v1/requisitions", Api.Pr(cc.Id, "nope", "Office", Api.Line("x", 1, 10m))), 403);
        await Api.Fail(await _api.GetRaw("himal.vendor", "/api/v1/users"), 403);
        await Api.Fail(await _api.GetRaw("ram.requester", "/api/v1/audit"), 403);
        await Api.Fail(await _api.Post("ram.requester", "/api/v1/approval-rules", new ApprovalRuleRequest("x", 0, null, null, null, Roles.DeptApprover, 1, 24)), 403);
        await Api.Fail(await _api.Post("ram.requester", "/api/v1/purchase-orders", new CreatePoRequest(Guid.NewGuid(), Guid.NewGuid(), null, null, null)), 403);
        Assert.Equal(System.Net.HttpStatusCode.Unauthorized, (await factory.CreateClient().GetAsync("/api/v1/requisitions")).StatusCode);

        // Requesters see only their own requisitions.
        var pr = await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "Private", "Office", Api.Line("x", 1, 10m)));
        Assert.DoesNotContain(await _api.Get<List<PrDto>>("sita.requester", "/api/v1/requisitions"), p => p.Id == pr.Id);
        Assert.Equal(System.Net.HttpStatusCode.NotFound, (await _api.GetRaw("sita.requester", $"/api/v1/requisitions/{pr.Id}")).StatusCode);
        await Api.Fail(await _api.Post("sita.requester", $"/api/v1/requisitions/{pr.Id}/submit"), 403, "not_owner");
        // Another department cannot charge a cost center that isn't theirs.
        await Api.Fail(await _api.Post("sita.requester", "/api/v1/requisitions", Api.Pr(cc.Id, "Wrong dept", "Office", Api.Line("x", 1, 10m))), 403, "cost_center_not_allowed");
    }

    [Fact]
    public async Task Server_rejects_out_of_order_transitions()
    {
        var cc = await _api.CostCenter("ENG-001");
        var pr = await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "Order test", "Office", Api.Line("x", 1, 1_000m)));
        pr = await _api.SubmitPr("ram.requester", pr.Id);

        var again = await Api.Fail(await _api.Post("ram.requester", $"/api/v1/requisitions/{pr.Id}/submit"), 409, "invalid_state_transition");
        Assert.Contains("Submitted", again.Detail);
        // PO from a requisition that is not approved yet.
        await Api.Fail(await _api.Post("pooja.procurement", "/api/v1/purchase-orders", new CreatePoRequest(pr.Id, (await _api.Vendor("Himal")).Id, null, null, null)), 409, "invalid_state_transition");

        await _api.ApproveAll(pr.Id);
        await Api.Fail(await _api.Post("ram.requester", $"/api/v1/requisitions/{pr.Id}/submit"), 409, "invalid_state_transition");
        // Approving an already-decided step by someone else.
        var step = (await _api.Get<PrDto>("admin", $"/api/v1/requisitions/{pr.Id}")).Approvals.Single();
        await Api.Fail(await _api.Post("hari.dept", $"/api/v1/approvals/steps/{step.Id}/reject"), 409, "step_not_pending");

        var meta = await _api.Get<JsonElementWrapper>("ram.requester", "/api/v1/meta");
        Assert.True(meta.StateMachines.GetProperty("requisition").GetProperty("draft").GetArrayLength() == 2);
    }

    public sealed record JsonElementWrapper(System.Text.Json.JsonElement StateMachines);

    [Fact]
    public async Task Input_validation_and_vendor_compliance_rules()
    {
        // PAN/VAT must be 9 digits (Nepal).
        var bad = new VendorRegisterRequest("Bad Vendor", "bad@x.example", "12345", null, "Bank", "Acct", "1234567890");
        await Api.Fail(await _api.Post("pooja.procurement", "/api/v1/vendors", bad), 400, "validation_failed");
        var good = new VendorRegisterRequest("Kathmandu Stationers", "ks@x.example", "309876543", "309876543", "Bank", "KS", "1234567890");
        var v = await _api.PostOk<VendorDto>("pooja.procurement", "/api/v1/vendors", good);
        Assert.Equal(VendorStatus.Pending, v.Status);
        await Api.Fail(await _api.Post("pooja.procurement", "/api/v1/vendors", good with { Email = "other@x.example" }), 409, "duplicate_vendor");

        // Onboarding approval: finance only, and never by the registrant.
        await Api.Fail(await _api.Post("prakash.procurement", $"/api/v1/vendors/{v.Id}/approve"), 403, "rbac_denied");
        v = await _api.PostOk<VendorDto>("fiona.finance", $"/api/v1/vendors/{v.Id}/approve");
        Assert.Equal(VendorStatus.Approved, v.Status);
        // Requesters never see bank account numbers.
        var seen = (await _api.Get<List<VendorDto>>("ram.requester", "/api/v1/vendors")).Single(x => x.Id == v.Id);
        Assert.StartsWith("****", seen.BankAccountNumber);

        var cc = await _api.CostCenter("ENG-001");
        await Api.Fail(await _api.Post("ram.requester", "/api/v1/requisitions", Api.Pr(cc.Id, "bad qty", "Office", Api.Line("x", -1, 10m))), 400, "validation_failed");
        await Api.Fail(await _api.Post("ram.requester", "/api/v1/requisitions", Api.Pr(cc.Id, "bad cat", "Nonsense", Api.Line("x", 1, 10m))), 422, "bad_category");
    }

    [Fact]
    public async Task Vendor_bank_changes_need_two_independent_approvals_and_are_audited()
    {
        var himal = await _api.Vendor("Himal");
        var change = await _api.PostOk<BankChangeDto>("pooja.procurement", $"/api/v1/vendors/{himal.Id}/bank-changes", new BankChangeRequest("Nepal Investment Bank", "Himal Office", "9998887776665", "Bank merger"));
        await Api.Fail(await _api.Post("pooja.procurement", $"/api/v1/vendors/{himal.Id}/bank-changes", new BankChangeRequest("X", "Y", "123456789", "dup")), 409, "bank_change_pending");

        await Api.Fail(await _api.Post("pooja.procurement", $"/api/v1/bank-changes/{change.Id}/approve"), 403, "sod_self_approval");
        await _api.PostOk<BankChangeDto>("prakash.procurement", $"/api/v1/bank-changes/{change.Id}/approve");
        await Api.Fail(await _api.Post("prakash.procurement", $"/api/v1/bank-changes/{change.Id}/approve"), 403, "sod_single_approval");
        Assert.Equal(himal.BankAccountNumber, (await _api.Vendor("Himal")).BankAccountNumber);

        var done = await _api.PostOk<BankChangeDto>("fiona.finance", $"/api/v1/bank-changes/{change.Id}/approve");
        Assert.Equal(BankChangeStatus.Approved, done.Status);
        Assert.Equal("9998887776665", (await _api.Vendor("Himal")).BankAccountNumber);

        var audit = await _api.Get<PagedResult<AuditDto>>("anil.auditor", $"/api/v1/audit?entityId={himal.Id}&action=vendor.bank");
        var edit = audit.Items.Single(a => a.Action == "vendor.bank_details_edit");
        Assert.Contains("bankAccountNumber", edit.DiffJson);
        Assert.Contains("9998887776665", edit.DiffJson);
    }

    [Fact]
    public async Task Audit_log_records_actor_request_and_diffs_and_is_immutable()
    {
        var cc = await _api.CostCenter("ENG-001");
        var pr = await _api.SubmitPr("ram.requester", (await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "Audit me", "Office", Api.Line("x", 1, 1_000m)))).Id);

        var page = await _api.Get<PagedResult<AuditDto>>("anil.auditor", $"/api/v1/audit?entityId={pr.Id}");
        var submit = page.Items.Single(a => a.Action == "pr.submit");
        Assert.Equal("ram.requester@podesk.local", submit.ActorEmail);
        Assert.False(string.IsNullOrEmpty(submit.RequestId));
        Assert.Contains("\"status\":\"draft\"", submit.BeforeJson);
        Assert.Contains("\"status\":\"submitted\"", submit.AfterJson);
        Assert.Contains("status", submit.DiffJson);

        // Immutable at the database level (trigger) and in the ORM.
        await factory.WithDbAsync(async db =>
        {
            await Assert.ThrowsAnyAsync<Exception>(() => db.Database.ExecuteSqlRawAsync("UPDATE \"AuditEntries\" SET \"Action\" = 'tampered'"));
            await Assert.ThrowsAnyAsync<Exception>(() => db.Database.ExecuteSqlRawAsync("DELETE FROM \"AuditEntries\""));
            var entry = await db.AuditEntries.FirstAsync();
            entry.Action = "tampered";
            await Assert.ThrowsAsync<InvalidOperationException>(() => db.SaveChangesAsync());
            return 0;
        });
    }

    [Fact]
    public async Task Delegation_lets_a_colleague_approve_on_behalf_of_an_absent_approver()
    {
        var cc = await _api.CostCenter("ENG-001");
        var pr = await _api.SubmitPr("ram.requester", (await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "While Hari is away", "Office", Api.Line("x", 1, 1_000m)))).Id);
        var step = pr.Approvals.Single();
        await Api.Fail(await _api.Post("gita.dept", $"/api/v1/approvals/steps/{step.Id}/approve"), 403, "rbac_denied");

        var users = await _api.Get<List<UserDto>>("admin", "/api/v1/users");
        var gita = users.Single(u => u.Email.StartsWith("gita.dept"));
        var hari = users.Single(u => u.Email.StartsWith("hari.dept"));
        await _api.PostOk<System.Text.Json.JsonElement>("hari.dept", "/api/v1/delegations", new DelegationRequest(gita.Id, DateTime.UtcNow.AddHours(-1), DateTime.UtcNow.AddDays(2), "Annual leave"));

        var inbox = await _api.Get<List<ApprovalStepDto>>("gita.dept", "/api/v1/approvals/inbox");
        Assert.Contains(inbox, s => s.Id == step.Id);
        var done = await _api.PostOk<ApprovalStepDto>("gita.dept", $"/api/v1/approvals/steps/{step.Id}/approve");
        Assert.Equal(hari.Id, done.OnBehalfOf);
        Assert.Equal(gita.Id, done.DecidedBy);
        Assert.Equal(PrStatus.Approved, (await _api.Get<PrDto>("admin", $"/api/v1/requisitions/{pr.Id}")).Status);
    }

    [Fact]
    public async Task Category_overrides_add_parallel_reviewers()
    {
        var cc = await _api.CostCenter("ENG-001");
        var pr = await _api.SubmitPr("ram.requester", (await _api.CreatePr("ram.requester", Api.Pr(cc.Id, "Servers", "IT", Api.Line("server", 1, 700_000m)))).Id);
        // dept + IT review in parallel (stage 1), finance + procurement in parallel (stage 2).
        Assert.Equal(2, pr.Approvals.Count(a => a.Stage == 1 && a.Status == StepStatus.Pending));
        Assert.Equal(2, pr.Approvals.Count(a => a.Stage == 2 && a.Status == StepStatus.Waiting));
        Assert.Contains(pr.Approvals, a => a.ApproverRole == Roles.ItReviewer);

        pr = await _api.ApproveAll(pr.Id);
        Assert.Equal(PrStatus.Approved, pr.Status);
        Assert.All(pr.Approvals, a => Assert.Equal(StepStatus.Approved, a.Status));
    }
}
