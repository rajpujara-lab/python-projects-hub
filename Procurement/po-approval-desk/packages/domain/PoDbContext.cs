using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.ChangeTracking;
using Microsoft.EntityFrameworkCore.Storage.ValueConversion;
using PoDesk.Domain.Entities;

namespace PoDesk.Domain;

public sealed class PoDbContext(DbContextOptions<PoDbContext> options) : DbContext(options)
{
    public DbSet<Department> Departments => Set<Department>();
    public DbSet<CostCenter> CostCenters => Set<CostCenter>();
    public DbSet<AppUser> Users => Set<AppUser>();
    public DbSet<UserRole> UserRoles => Set<UserRole>();
    public DbSet<Delegation> Delegations => Set<Delegation>();
    public DbSet<FxRate> FxRates => Set<FxRate>();
    public DbSet<Setting> Settings => Set<Setting>();
    public DbSet<Budget> Budgets => Set<Budget>();
    public DbSet<BudgetReservation> Reservations => Set<BudgetReservation>();
    public DbSet<Vendor> Vendors => Set<Vendor>();
    public DbSet<VendorBankChange> BankChanges => Set<VendorBankChange>();
    public DbSet<CatalogItem> Catalog => Set<CatalogItem>();
    public DbSet<PurchaseRequisition> Requisitions => Set<PurchaseRequisition>();
    public DbSet<PrLine> PrLines => Set<PrLine>();
    public DbSet<Attachment> Attachments => Set<Attachment>();
    public DbSet<ApprovalRule> ApprovalRules => Set<ApprovalRule>();
    public DbSet<ApprovalStep> ApprovalSteps => Set<ApprovalStep>();
    public DbSet<Rfq> Rfqs => Set<Rfq>();
    public DbSet<RfqInvitation> RfqInvitations => Set<RfqInvitation>();
    public DbSet<Quote> Quotes => Set<Quote>();
    public DbSet<QuoteLine> QuoteLines => Set<QuoteLine>();
    public DbSet<PurchaseOrder> PurchaseOrders => Set<PurchaseOrder>();
    public DbSet<PoLine> PoLines => Set<PoLine>();
    public DbSet<PoVersion> PoVersions => Set<PoVersion>();
    public DbSet<ChangeOrder> ChangeOrders => Set<ChangeOrder>();
    public DbSet<GoodsReceipt> Receipts => Set<GoodsReceipt>();
    public DbSet<GrnLine> GrnLines => Set<GrnLine>();
    public DbSet<Invoice> Invoices => Set<Invoice>();
    public DbSet<InvoiceLine> InvoiceLines => Set<InvoiceLine>();
    public DbSet<Discrepancy> Discrepancies => Set<Discrepancy>();
    public DbSet<AuditEntry> AuditEntries => Set<AuditEntry>();
    public DbSet<OutboxMessage> Outbox => Set<OutboxMessage>();
    public DbSet<Notification> Notifications => Set<Notification>();
    public DbSet<IdempotencyRecord> Idempotency => Set<IdempotencyRecord>();
    public DbSet<SequenceCounter> Sequences => Set<SequenceCounter>();

    private sealed class UtcConverter() : ValueConverter<DateTime, DateTime>(
        v => v.Kind == DateTimeKind.Utc ? v : v.ToUniversalTime(), v => DateTime.SpecifyKind(v, DateTimeKind.Utc));

    private sealed class NullableUtcConverter() : ValueConverter<DateTime?, DateTime?>(
        v => v == null ? null : (v.Value.Kind == DateTimeKind.Utc ? v : v.Value.ToUniversalTime()),
        v => v == null ? null : DateTime.SpecifyKind(v.Value, DateTimeKind.Utc));

    protected override void ConfigureConventions(ModelConfigurationBuilder cfg)
    {
        cfg.Properties<DateTime>().HaveConversion<UtcConverter>();
        cfg.Properties<DateTime?>().HaveConversion<NullableUtcConverter>();
        cfg.Properties<decimal>().HavePrecision(18, 4);
    }

    protected override void OnModelCreating(ModelBuilder b)
    {
        b.Entity<UserRole>().HasKey(x => new { x.UserId, x.Role });
        b.Entity<AppUser>().HasMany(u => u.Roles).WithOne().HasForeignKey(r => r.UserId);
        b.Entity<AppUser>().HasIndex(u => u.Email).IsUnique();

        b.Entity<RfqInvitation>().HasKey(x => new { x.RfqId, x.VendorId });
        b.Entity<PoVersion>().HasKey(x => new { x.PoId, x.VersionNo });
        b.Entity<Setting>().HasKey(x => x.Key);

        b.Entity<PurchaseRequisition>().HasMany(x => x.Lines).WithOne().HasForeignKey(l => l.PrId);
        b.Entity<Rfq>().HasMany(x => x.Invitations).WithOne().HasForeignKey(l => l.RfqId);
        b.Entity<Rfq>().HasMany(x => x.Quotes).WithOne().HasForeignKey(l => l.RfqId);
        b.Entity<Quote>().HasMany(x => x.Lines).WithOne().HasForeignKey(l => l.QuoteId);
        b.Entity<PurchaseOrder>().HasMany(x => x.Lines).WithOne().HasForeignKey(l => l.PoId);
        b.Entity<GoodsReceipt>().HasMany(x => x.Lines).WithOne().HasForeignKey(l => l.GrnId);
        b.Entity<Invoice>().HasMany(x => x.Lines).WithOne().HasForeignKey(l => l.InvoiceId);
        b.Entity<Invoice>().HasMany(x => x.Discrepancies).WithOne().HasForeignKey(l => l.InvoiceId);

        b.Entity<Vendor>().HasIndex(x => x.PanNumber).IsUnique();
        b.Entity<Vendor>().HasIndex(x => x.Code).IsUnique();
        b.Entity<Department>().HasIndex(x => x.Code).IsUnique();
        b.Entity<CostCenter>().HasIndex(x => x.Code).IsUnique();
        b.Entity<PurchaseRequisition>().HasIndex(x => x.Number).IsUnique();
        b.Entity<PurchaseRequisition>().HasIndex(x => new { x.RequesterId, x.Status });
        b.Entity<Rfq>().HasIndex(x => x.Number).IsUnique();
        b.Entity<Quote>().HasIndex(x => new { x.RfqId, x.VendorId }).IsUnique();
        b.Entity<PurchaseOrder>().HasIndex(x => x.Number).IsUnique();
        b.Entity<PurchaseOrder>().HasIndex(x => x.PrId);
        b.Entity<GoodsReceipt>().HasIndex(x => x.Number).IsUnique();
        b.Entity<Invoice>().HasIndex(x => x.Number).IsUnique();
        // Duplicate vendor invoice numbers are blocked per vendor at the database level.
        b.Entity<Invoice>().HasIndex(x => new { x.VendorId, x.VendorInvoiceNoNormalized }).IsUnique();
        b.Entity<ApprovalStep>().HasIndex(x => new { x.SubjectType, x.SubjectId, x.Round });
        b.Entity<ApprovalStep>().HasIndex(x => x.Status);
        b.Entity<Budget>().HasIndex(x => new { x.CostCenterId, x.StartDate });
        b.Entity<BudgetReservation>().HasIndex(x => new { x.SubjectType, x.SubjectId });
        b.Entity<FxRate>().HasIndex(x => new { x.Currency, x.EffectiveDate }).IsUnique();
        b.Entity<AuditEntry>().HasIndex(x => new { x.EntityType, x.EntityId });
        b.Entity<AuditEntry>().HasIndex(x => x.Timestamp);
        b.Entity<OutboxMessage>().HasIndex(x => new { x.Status, x.AvailableAt });
        b.Entity<Notification>().HasIndex(x => x.OutboxMessageId).IsUnique();
        b.Entity<Notification>().HasIndex(x => new { x.UserId, x.IsRead });
        b.Entity<IdempotencyRecord>().HasIndex(x => new { x.Scope, x.Key }).IsUnique();
        b.Entity<SequenceCounter>().HasIndex(x => x.Key).IsUnique();
        b.Entity<Attachment>().HasIndex(x => new { x.EntityType, x.EntityId });

        foreach (var et in b.Model.GetEntityTypes())
        {
            foreach (var p in et.GetProperties())
            {
                var t = Nullable.GetUnderlyingType(p.ClrType) ?? p.ClrType;
                if (t.IsEnum) p.SetProviderClrType(typeof(string));
                if (p.Name == "Version" && p.ClrType == typeof(int)) p.IsConcurrencyToken = true;
            }
        }
    }

    public override Task<int> SaveChangesAsync(bool acceptAllChangesOnSuccess, CancellationToken ct = default)
    {
        foreach (var e in ChangeTracker.Entries())
        {
            if (e.Entity is AuditEntry && e.State is EntityState.Modified or EntityState.Deleted)
                throw new InvalidOperationException("AuditEntries are immutable (append-only).");

            if (e.State == EntityState.Modified && e.Metadata.FindProperty("Version") is { ClrType: var ct2 } && ct2 == typeof(int))
            {
                var v = e.Property("Version");
                v.CurrentValue = (int)v.OriginalValue! + 1;
            }
        }
        return base.SaveChangesAsync(acceptAllChangesOnSuccess, ct);
    }

    /// <summary>On PostgreSQL takes a pessimistic row lock (SELECT ... FOR UPDATE) held until the transaction ends. No-op elsewhere.</summary>
    public async Task LockRowAsync(string table, Guid id)
    {
        if (Database.IsNpgsql() && Database.CurrentTransaction is not null)
            await Database.ExecuteSqlRawAsync($"SELECT 1 FROM \"{table}\" WHERE \"Id\" = {{0}} FOR UPDATE", id);
    }
}
