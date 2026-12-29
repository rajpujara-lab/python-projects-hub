using Microsoft.EntityFrameworkCore;
using PoDesk.Contracts;
using PoDesk.Domain.Entities;

namespace PoDesk.Domain;

/// <summary>Demo organisation: 2 departments, users for every role, 3 vendors with contracted prices, budgets, FX rates and approval rules.</summary>
public static class DemoData
{
    public const string DemoPassword = "Passw0rd!";

    public static async Task SeedAsync(PoDbContext db, TimeProvider clock, CancellationToken ct = default)
    {
        if (await db.Departments.AnyAsync(ct)) return;
        var now = clock.GetUtcNow().UtcDateTime;

        var eng = new Department { Code = "ENG", Name = "Engineering" };
        var ops = new Department { Code = "OPS", Name = "Operations" };
        db.Departments.AddRange(eng, ops);
        var engCc = new CostCenter { Code = "ENG-001", Name = "Engineering - Platform", DepartmentId = eng.Id };
        var opsCc = new CostCenter { Code = "OPS-001", Name = "Operations - Branch", DepartmentId = ops.Id };
        db.CostCenters.AddRange(engCc, opsCc);

        var start = new DateTime(now.Year, 1, 1, 0, 0, 0, DateTimeKind.Utc);
        db.Budgets.AddRange(
            new Budget { CostCenterId = engCc.Id, Name = $"ENG FY{now.Year}", StartDate = start, EndDate = start.AddYears(2).AddSeconds(-1), Allocated = 5_000_000m },
            new Budget { CostCenterId = opsCc.Id, Name = $"OPS FY{now.Year}", StartDate = start, EndDate = start.AddYears(2).AddSeconds(-1), Allocated = 2_000_000m });

        var effective = now.Date.AddDays(-30);
        db.FxRates.AddRange(
            new FxRate { Currency = "USD", RateToBase = 133.50m, EffectiveDate = effective },
            new FxRate { Currency = "EUR", RateToBase = 145.20m, EffectiveDate = effective },
            new FxRate { Currency = "INR", RateToBase = 1.60m, EffectiveDate = effective });

        db.ApprovalRules.AddRange(
            new ApprovalRule { Name = "Department approval (all amounts)", MinAmount = 0, ApproverRole = Roles.DeptApprover, Stage = 1, SlaHours = 24 },
            new ApprovalRule { Name = "IT category review", MinAmount = 0, Category = "IT", ApproverRole = Roles.ItReviewer, Stage = 1, SlaHours = 24 },
            new ApprovalRule { Name = "Security category review", MinAmount = 0, Category = "Security", ApproverRole = Roles.ItReviewer, Stage = 1, SlaHours = 24 },
            new ApprovalRule { Name = "Finance approval >= NPR 100,000", MinAmount = 100_000m, ApproverRole = Roles.FinanceApprover, Stage = 2, SlaHours = 48 },
            new ApprovalRule { Name = "Procurement review >= NPR 500,000 (parallel with finance)", MinAmount = 500_000m, ApproverRole = Roles.ProcurementOfficer, Stage = 2, SlaHours = 48 });

        var vendors = new[]
        {
            NewVendor("VEN-DEMO-1", "Himal Office Supplies Pvt. Ltd.", "accounts@himaloffice.example", "301234567", "301234567", "Nabil Bank", "Himal Office Supplies", "0101234567890"),
            NewVendor("VEN-DEMO-2", "Everest IT Traders", "sales@everestit.example", "302345678", "302345678", "Global IME Bank", "Everest IT Traders", "0209876543210"),
            NewVendor("VEN-DEMO-3", "Annapurna Facility Services", "ops@annapurnafs.example", "303456789", null, "NIC Asia Bank", "Annapurna Facility Services", "0305551234567"),
        };
        db.Vendors.AddRange(vendors);
        var systemUser = Guid.Empty;
        foreach (var v in vendors) { v.CreatedBy = systemUser; v.ApprovedBy = systemUser; v.CreatedAt = now; v.Status = VendorStatus.Approved; }

        db.Catalog.AddRange(
            Item(vendors[0], "PAPER-A4", "A4 copy paper (ream)", "Office", "ream", 650m, ItemType.Goods, now),
            Item(vendors[0], "CHAIR-ERGO", "Ergonomic office chair", "Office", "ea", 18_500m, ItemType.Goods, now),
            Item(vendors[1], "LAPTOP-14", "Business laptop 14\"", "IT", "ea", 145_000m, ItemType.Goods, now),
            Item(vendors[1], "MON-27", "27\" monitor", "IT", "ea", 38_000m, ItemType.Goods, now),
            Item(vendors[2], "CLEAN-MONTH", "Monthly cleaning service", "Services", "month", 60_000m, ItemType.Service, now));

        AddUser(db, "ram.requester", "Ram Thapa", [Roles.Requester], eng.Id);
        AddUser(db, "sita.requester", "Sita Gurung", [Roles.Requester], ops.Id);
        AddUser(db, "hari.dept", "Hari Adhikari", [Roles.DeptApprover], eng.Id);
        AddUser(db, "gita.dept", "Gita Shrestha", [Roles.DeptApprover], ops.Id);
        AddUser(db, "fiona.finance", "Fiona Karki", [Roles.FinanceApprover], null);
        AddUser(db, "faisal.finance", "Faisal Rai", [Roles.FinanceApprover], null);
        AddUser(db, "pooja.procurement", "Pooja Bhandari", [Roles.ProcurementOfficer], null);
        AddUser(db, "prakash.procurement", "Prakash Joshi", [Roles.ProcurementOfficer], null);
        AddUser(db, "ishan.it", "Ishan Maharjan", [Roles.ItReviewer], null);
        AddUser(db, "anil.auditor", "Anil Pandey", [Roles.Auditor], null);
        AddUser(db, "admin", "System Admin", [Roles.Admin], null);
        AddUser(db, "himal.vendor", "Himal Vendor Rep", [Roles.VendorUser], null, vendors[0].Id);
        AddUser(db, "everest.vendor", "Everest Vendor Rep", [Roles.VendorUser], null, vendors[1].Id);
        AddUser(db, "annapurna.vendor", "Annapurna Vendor Rep", [Roles.VendorUser], null, vendors[2].Id);

        await db.SaveChangesAsync(ct);
    }

    private static Vendor NewVendor(string code, string name, string email, string pan, string? vat, string bank, string acctName, string acct) =>
        new() { Code = code, Name = name, Email = email, PanNumber = pan, VatNumber = vat, BankName = bank, BankAccountName = acctName, BankAccountNumber = acct, Address = "Kathmandu, Nepal" };

    private static CatalogItem Item(Vendor v, string sku, string name, string cat, string uom, decimal price, ItemType type, DateTime now) =>
        new() { VendorId = v.Id, Sku = sku, Name = name, Category = cat, Uom = uom, UnitPrice = price, ItemType = type, ValidFrom = now.AddMonths(-1), ValidTo = now.AddYears(1) };

    private static void AddUser(PoDbContext db, string local, string name, string[] roles, Guid? dept, Guid? vendor = null) =>
        db.Users.Add(new AppUser
        {
            Email = $"{local}@podesk.local", DisplayName = name, PasswordHash = PasswordHasher.Hash(DemoPassword), DepartmentId = dept, VendorId = vendor,
            Roles = roles.Select(r => new UserRole { Role = r }).ToList(),
        });
}
