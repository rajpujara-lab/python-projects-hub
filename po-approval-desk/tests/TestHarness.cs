using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Microsoft.Extensions.Time.Testing;
using PoDesk.Contracts;
using PoDesk.Domain;
using PoDesk.Domain.Services;

namespace PoDesk.Tests;

/// <summary>Boots the real API on a throw-away SQLite file with a controllable clock and the demo seed data.</summary>
public sealed class ApiFactory : WebApplicationFactory<Program>
{
    private readonly string _dir = Path.Combine(Path.GetTempPath(), "podesk-tests-" + Guid.NewGuid().ToString("N"));
    private readonly string? _pgServer = Environment.GetEnvironmentVariable("PODESK_TEST_PG");
    private readonly string _pgDb = "podesk_t_" + Guid.NewGuid().ToString("N");
    public FakeTimeProvider Clock { get; } = new(DateTimeOffset.UtcNow);
    public string MailDir => Path.Combine(_dir, "mail");

    public ApiFactory() => Directory.CreateDirectory(_dir);

    protected override void ConfigureWebHost(IWebHostBuilder builder)
    {
        builder.UseEnvironment("Development");
        if (_pgServer is not null)
        {
            builder.UseSetting("Database:Provider", "Postgres");
            builder.UseSetting("ConnectionStrings:Default", $"{_pgServer.TrimEnd(';')};Database={_pgDb}");
        }
        else
        {
            builder.UseSetting("ConnectionStrings:Default", $"Data Source={Path.Combine(_dir, "t.db")};Default Timeout=30");
        }
        builder.UseSetting("Seed:Demo", "true");
        builder.UseSetting("Email:Directory", Path.Combine(_dir, "mail"));
        builder.UseSetting("Jwt:Key", "test-key-test-key-test-key-test-key-0123456789");
        builder.ConfigureTestServices(s =>
        {
            s.RemoveAll<TimeProvider>();
            s.AddSingleton<TimeProvider>(Clock);
        });
    }

    public async Task<T> WithDbAsync<T>(Func<PoDbContext, Task<T>> work)
    {
        await using var scope = Services.CreateAsyncScope();
        return await work(scope.ServiceProvider.GetRequiredService<PoDbContext>());
    }

    public async Task<int> DispatchOutboxAsync()
    {
        var total = 0;
        for (var i = 0; i < 20; i++)
        {
            var n = await Services.GetRequiredService<OutboxDispatcher>().DispatchBatchAsync(200);
            total += n;
            if (n == 0) break;
        }
        return total;
    }

    protected override void Dispose(bool disposing)
    {
        base.Dispose(disposing);
        try { Directory.Delete(_dir, true); } catch { /* best effort */ }
        if (_pgServer is not null)
        {
            try
            {
                using var c = new Npgsql.NpgsqlConnection(_pgServer);
                c.Open();
                using var cmd = c.CreateCommand();
                cmd.CommandText = $"DROP DATABASE IF EXISTS \"{_pgDb}\" WITH (FORCE)";
                cmd.ExecuteNonQuery();
            }
            catch { /* best effort */ }
        }
    }
}

public sealed record Problem(string? Code, int Status, string? Detail);

public sealed class Api(ApiFactory factory)
{
    public const string Password = "Passw0rd!";
    private readonly Dictionary<string, HttpClient> _clients = [];
    public ApiFactory Factory { get; } = factory;

    public async Task<HttpClient> As(string who)
    {
        lock (_clients) if (_clients.TryGetValue(who, out var cached)) return cached;
        var anon = Factory.CreateClient();
        var res = await anon.PostAsJsonAsync("/api/v1/auth/login", new LoginRequest($"{who}@podesk.local", Password), Json.Options);
        var login = await Read<LoginResponse>(res);
        var c = Factory.CreateClient();
        c.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", login.Token);
        lock (_clients) _clients[who] = c;
        return c;
    }

    public static async Task<T> Read<T>(HttpResponseMessage r)
    {
        var text = await r.Content.ReadAsStringAsync();
        Assert.True(r.IsSuccessStatusCode, $"Expected success but got {(int)r.StatusCode}: {text}");
        return JsonSerializer.Deserialize<T>(text, Json.Options)!;
    }

    public static async Task<Problem> Fail(HttpResponseMessage r, int status, string? code = null)
    {
        var text = await r.Content.ReadAsStringAsync();
        Assert.True((int)r.StatusCode == status, $"Expected {status} but got {(int)r.StatusCode}: {text}");
        using var doc = JsonDocument.Parse(text);
        var c = doc.RootElement.TryGetProperty("code", out var cp) ? cp.GetString() : null;
        if (code is not null) Assert.Equal(code, c);
        return new Problem(c, status, doc.RootElement.TryGetProperty("detail", out var d) ? d.GetString() : null);
    }

    public async Task<HttpResponseMessage> Post(string who, string path, object? body = null, string? key = null)
    {
        var c = await As(who);
        var req = new HttpRequestMessage(HttpMethod.Post, path) { Content = JsonContent.Create(body ?? new { }, options: Json.Options) };
        if (key is not null) req.Headers.Add("Idempotency-Key", key);
        return await c.SendAsync(req);
    }

    public async Task<T> PostOk<T>(string who, string path, object? body = null, string? key = null) => await Read<T>(await Post(who, path, body, key));
    public async Task<T> Get<T>(string who, string path) => await Read<T>(await (await As(who)).GetAsync(path));
    public async Task<HttpResponseMessage> GetRaw(string who, string path) => await (await As(who)).GetAsync(path);
    public async Task<HttpResponseMessage> Put(string who, string path, object body) => await (await As(who)).PutAsJsonAsync(path, body, Json.Options);
    public async Task PutSetting(string who, string key, string value) => await Read<SettingDto>(await Put(who, $"/api/v1/settings/{key}", new SettingUpdateRequest(value)));

    // ---- lookups against the seeded org ----
    public async Task<CostCenterDto> CostCenter(string code) => (await Get<List<CostCenterDto>>("admin", "/api/v1/cost-centers")).Single(c => c.Code == code);
    public async Task<VendorDto> Vendor(string codeLike) => (await Get<List<VendorDto>>("admin", "/api/v1/vendors")).Single(v => v.Name.Contains(codeLike));
    public async Task<CatalogItemDto> CatalogItem(string sku) => (await Get<List<CatalogItemDto>>("pooja.procurement", "/api/v1/catalog")).Single(c => c.Sku == sku);
    public Task<List<BudgetDto>> Budgets() => Get<List<BudgetDto>>("fiona.finance", "/api/v1/budgets");
    public async Task<BudgetDto> Budget(string ccCode) => (await Budgets()).Single(b => b.CostCenterCode == ccCode);

    // ---- common flows ----
    public static PrLineRequest Line(string desc, decimal qty, decimal price, Guid? catalog = null, ItemType type = ItemType.Goods) =>
        new(catalog, desc, type, qty, "ea", price);

    public static SavePrRequest Pr(Guid cc, string title, string category, params PrLineRequest[] lines) =>
        new(title, cc, category, "Business justification for the purchase.", "NPR", null, lines.ToList());

    public async Task<PrDto> CreatePr(string who, SavePrRequest req) => await PostOk<PrDto>(who, "/api/v1/requisitions", req);
    public async Task<PrDto> SubmitPr(string who, Guid id) => await PostOk<PrDto>(who, $"/api/v1/requisitions/{id}/submit");

    /// <summary>Approves every pending step with the matching demo approver until the requisition leaves 'submitted'.</summary>
    public async Task<PrDto> ApproveAll(Guid prId)
    {
        for (var i = 0; i < 6; i++)
        {
            var pr = await Get<PrDto>("admin", $"/api/v1/requisitions/{prId}");
            if (pr.Status != PrStatus.Submitted) return pr;
            foreach (var s in pr.Approvals.Where(s => s.Status == StepStatus.Pending))
            {
                var approver = s.ApproverRole switch
                {
                    Roles.DeptApprover => await DeptApproverFor(s.DepartmentScopeId!.Value),
                    Roles.ItReviewer => "ishan.it",
                    Roles.FinanceApprover => "fiona.finance",
                    Roles.ProcurementOfficer => "prakash.procurement",
                    _ => throw new InvalidOperationException(s.ApproverRole),
                };
                await PostOk<ApprovalStepDto>(approver, $"/api/v1/approvals/steps/{s.Id}/approve", new DecisionRequest("ok"));
            }
        }
        return await Get<PrDto>("admin", $"/api/v1/requisitions/{prId}");
    }

    private async Task<string> DeptApproverFor(Guid deptId)
    {
        var eng = (await Get<List<DepartmentDto>>("admin", "/api/v1/departments")).Single(d => d.Code == "ENG").Id;
        return deptId == eng ? "hari.dept" : "gita.dept";
    }

    public async Task<PoDto> IssuePo(string who, CreatePoRequest req) => await PostOk<PoDto>(who, "/api/v1/purchase-orders", req);

    public async Task<PoDto> AcknowledgePo(string vendorUser, Guid poId) => await PostOk<PoDto>(vendorUser, $"/api/v1/purchase-orders/{poId}/acknowledge");

    /// <summary>Approved ENG requisition → issued, acknowledged PO to Himal Office Supplies (vendor user: himal.vendor).</summary>
    public async Task<(PrDto Pr, PoDto Po)> OfficePoAsync(decimal chairs = 10, decimal paper = 100, string who = "ram.requester")
    {
        var cc = await CostCenter("ENG-001");
        var chair = await CatalogItem("CHAIR-ERGO");
        var ream = await CatalogItem("PAPER-A4");
        var pr = await CreatePr(who, Pr(cc.Id, "Office refresh", "Office", Line("chairs", chairs, chair.UnitPrice, chair.Id), Line("paper", paper, ream.UnitPrice, ream.Id)));
        await SubmitPr(who, pr.Id);
        pr = await ApproveAll(pr.Id);
        Assert.Equal(PrStatus.Approved, pr.Status);
        var himal = await Vendor("Himal");
        var po = await IssuePo("pooja.procurement", new CreatePoRequest(pr.Id, himal.Id, null, null, null));
        po = await AcknowledgePo("himal.vendor", po.Id);
        return (pr, po);
    }
}
