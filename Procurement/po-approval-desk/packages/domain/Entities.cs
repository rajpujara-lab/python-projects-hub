using PoDesk.Contracts;

namespace PoDesk.Domain.Entities;

public abstract class Entity
{
    public Guid Id { get; set; } = Guid.CreateVersion7();
}

/// <summary>Optimistic-concurrency token. The DbContext bumps it on every update and EF includes it in the WHERE clause.</summary>
public abstract class VersionedEntity : Entity
{
    public int Version { get; set; }
}

// ---------- Organisation ----------
public class Department : VersionedEntity
{
    public string Code { get; set; } = "";
    public string Name { get; set; } = "";
}

public class CostCenter : VersionedEntity
{
    public string Code { get; set; } = "";
    public string Name { get; set; } = "";
    public Guid DepartmentId { get; set; }
    public Department? Department { get; set; }
}

public class AppUser : VersionedEntity
{
    public string Email { get; set; } = "";
    public string DisplayName { get; set; } = "";
    public string PasswordHash { get; set; } = "";
    public Guid? DepartmentId { get; set; }
    public Guid? VendorId { get; set; }
    public decimal? ApprovalLimitBase { get; set; }
    public bool IsActive { get; set; } = true;
    public List<UserRole> Roles { get; set; } = [];
}

public class UserRole
{
    public Guid UserId { get; set; }
    public string Role { get; set; } = "";
}

public class Delegation : VersionedEntity
{
    public Guid FromUserId { get; set; }
    public Guid ToUserId { get; set; }
    public DateTime StartsAt { get; set; }
    public DateTime EndsAt { get; set; }
    public string? Reason { get; set; }
    public DateTime? RevokedAt { get; set; }
}

public class FxRate : VersionedEntity
{
    public string Currency { get; set; } = "";
    public decimal RateToBase { get; set; }
    public DateTime EffectiveDate { get; set; }
}

public class Setting
{
    public string Key { get; set; } = "";
    public string Value { get; set; } = "";
    public string? Description { get; set; }
    public int Version { get; set; }
}

// ---------- Budgets ----------
public class Budget : VersionedEntity
{
    public Guid CostCenterId { get; set; }
    public CostCenter? CostCenter { get; set; }
    public string Name { get; set; } = "";
    public DateTime StartDate { get; set; }
    public DateTime EndDate { get; set; }
    public decimal Allocated { get; set; }
    public decimal Reserved { get; set; }
    public decimal Committed { get; set; }
    public decimal Available => Allocated - Reserved - Committed;
}

public class BudgetReservation : VersionedEntity
{
    public Guid BudgetId { get; set; }
    public SubjectType SubjectType { get; set; }
    public Guid SubjectId { get; set; }
    public decimal AmountBase { get; set; }
    public ReservationStatus Status { get; set; }
    public DateTime CreatedAt { get; set; }
    public DateTime? ClosedAt { get; set; }
}

// ---------- Vendors ----------
public class Vendor : VersionedEntity
{
    public string Code { get; set; } = "";
    public string Name { get; set; } = "";
    public string Email { get; set; } = "";
    public string? Address { get; set; }
    public string? Phone { get; set; }
    public string PanNumber { get; set; } = "";
    public string? VatNumber { get; set; }
    public VendorStatus Status { get; set; } = VendorStatus.Pending;
    public string BankName { get; set; } = "";
    public string BankAccountName { get; set; } = "";
    public string BankAccountNumber { get; set; } = "";
    public Guid CreatedBy { get; set; }
    public Guid? ApprovedBy { get; set; }
    public DateTime CreatedAt { get; set; }
}

public class VendorBankChange : VersionedEntity
{
    public Guid VendorId { get; set; }
    public Vendor? Vendor { get; set; }
    public string NewBankName { get; set; } = "";
    public string NewBankAccountName { get; set; } = "";
    public string NewBankAccountNumber { get; set; } = "";
    public string Reason { get; set; } = "";
    public BankChangeStatus Status { get; set; }
    public Guid RequestedBy { get; set; }
    public Guid? FirstApprovedBy { get; set; }
    public Guid? SecondApprovedBy { get; set; }
    public DateTime CreatedAt { get; set; }
    public DateTime? AppliedAt { get; set; }
}

public class CatalogItem : VersionedEntity
{
    public Guid VendorId { get; set; }
    public Vendor? Vendor { get; set; }
    public string Sku { get; set; } = "";
    public string Name { get; set; } = "";
    public string Category { get; set; } = "";
    public string Uom { get; set; } = "";
    public decimal UnitPrice { get; set; }
    public string Currency { get; set; } = Rules.BaseCurrency;
    public ItemType ItemType { get; set; }
    public DateTime ValidFrom { get; set; }
    public DateTime? ValidTo { get; set; }
    public bool IsActive { get; set; } = true;
}

// ---------- Requisitions ----------
public class PurchaseRequisition : VersionedEntity
{
    public string Number { get; set; } = "";
    public string Title { get; set; } = "";
    public PrStatus Status { get; set; } = PrStatus.Draft;
    public Guid RequesterId { get; set; }
    public Guid DepartmentId { get; set; }
    public Guid CostCenterId { get; set; }
    public CostCenter? CostCenter { get; set; }
    public string Category { get; set; } = "Other";
    public string Justification { get; set; } = "";
    public string Currency { get; set; } = Rules.BaseCurrency;
    public decimal? FxRateLocked { get; set; }
    public decimal TotalAmount { get; set; }
    public decimal? TotalBase { get; set; }
    public DateTime? NeededBy { get; set; }
    public DateTime CreatedAt { get; set; }
    public DateTime? SubmittedAt { get; set; }
    public int ApprovalRound { get; set; }
    public List<PrLine> Lines { get; set; } = [];
}

public class PrLine : VersionedEntity
{
    public Guid PrId { get; set; }
    public int LineNo { get; set; }
    public Guid? CatalogItemId { get; set; }
    public string Description { get; set; } = "";
    public ItemType ItemType { get; set; }
    public decimal Quantity { get; set; }
    public string Uom { get; set; } = "ea";
    public decimal EstimatedUnitPrice { get; set; }
}

public class Attachment : VersionedEntity
{
    public string EntityType { get; set; } = "";
    public Guid EntityId { get; set; }
    public string FileName { get; set; } = "";
    public string ContentType { get; set; } = "application/octet-stream";
    public long SizeBytes { get; set; }
    public byte[] Content { get; set; } = [];
    public Guid UploadedBy { get; set; }
    public DateTime UploadedAt { get; set; }
}

// ---------- Approvals ----------
public class ApprovalRule : VersionedEntity
{
    public string Name { get; set; } = "";
    public decimal MinAmount { get; set; }
    public decimal? MaxAmount { get; set; }
    public Guid? DepartmentId { get; set; }
    public string? Category { get; set; }
    public string ApproverRole { get; set; } = "";
    /// <summary>Stages run sequentially (ascending); rules sharing the same stage run in parallel.</summary>
    public int Stage { get; set; } = 1;
    public int SlaHours { get; set; } = 24;
    public bool IsActive { get; set; } = true;
}

public class ApprovalStep : VersionedEntity
{
    public SubjectType SubjectType { get; set; }
    public Guid SubjectId { get; set; }
    public string SubjectNumber { get; set; } = "";
    public Guid SubjectOwnerId { get; set; }
    public int Round { get; set; }
    public int Stage { get; set; }
    public string ApproverRole { get; set; } = "";
    public Guid? DepartmentScopeId { get; set; }
    public decimal AmountBase { get; set; }
    public StepStatus Status { get; set; } = StepStatus.Waiting;
    public Guid? DecidedBy { get; set; }
    public Guid? OnBehalfOf { get; set; }
    public DateTime? DecidedAt { get; set; }
    public string? Comment { get; set; }
    public int SlaHours { get; set; }
    public DateTime? DueAt { get; set; }
    public DateTime? ReminderSentAt { get; set; }
    public int EscalationLevel { get; set; }
    public string? EscalatedToRole { get; set; }
    public DateTime CreatedAt { get; set; }
}

// ---------- RFQ ----------
public class Rfq : VersionedEntity
{
    public string Number { get; set; } = "";
    public Guid PrId { get; set; }
    public RfqStatus Status { get; set; } = RfqStatus.Open;
    public DateTime Deadline { get; set; }
    public string? Notes { get; set; }
    public Guid CreatedBy { get; set; }
    public DateTime CreatedAt { get; set; }
    public Guid? AwardedQuoteId { get; set; }
    public string? AwardReason { get; set; }
    public List<RfqInvitation> Invitations { get; set; } = [];
    public List<Quote> Quotes { get; set; } = [];
}

public class RfqInvitation
{
    public Guid RfqId { get; set; }
    public Guid VendorId { get; set; }
}

public class Quote : VersionedEntity
{
    public Guid RfqId { get; set; }
    public Guid VendorId { get; set; }
    public Vendor? Vendor { get; set; }
    public QuoteStatus Status { get; set; } = QuoteStatus.Submitted;
    public int DeliveryDays { get; set; }
    public int WarrantyMonths { get; set; }
    public decimal TaxRatePct { get; set; }
    public string? Notes { get; set; }
    public Guid SubmittedBy { get; set; }
    public DateTime SubmittedAt { get; set; }
    public List<QuoteLine> Lines { get; set; } = [];
}

public class QuoteLine : VersionedEntity
{
    public Guid QuoteId { get; set; }
    public Guid PrLineId { get; set; }
    public decimal UnitPrice { get; set; }
}

// ---------- Purchase orders ----------
public class PurchaseOrder : VersionedEntity
{
    public string Number { get; set; } = "";
    public Guid PrId { get; set; }
    public PurchaseRequisition? Pr { get; set; }
    public Guid VendorId { get; set; }
    public Vendor? Vendor { get; set; }
    public Guid? QuoteId { get; set; }
    public PoStatus Status { get; set; } = PoStatus.Issued;
    public int CurrentVersion { get; set; } = 1;
    public int AcknowledgedVersion { get; set; }
    public string Currency { get; set; } = Rules.BaseCurrency;
    public decimal FxRate { get; set; } = 1m;
    public decimal Subtotal { get; set; }
    public decimal TaxTotal { get; set; }
    public decimal Total => Subtotal + TaxTotal;
    public decimal SubtotalBase { get; set; }
    public decimal CommittedBase { get; set; }
    public string? PaymentTerms { get; set; }
    public DateTime? DeliveryDate { get; set; }
    public int WarrantyMonths { get; set; }
    public Guid IssuedBy { get; set; }
    public DateTime IssuedAt { get; set; }
    public DateTime? AcknowledgedAt { get; set; }
    public Guid? AcknowledgedBy { get; set; }
    public List<PoLine> Lines { get; set; } = [];
}

public class PoLine : VersionedEntity
{
    public Guid PoId { get; set; }
    public int LineNo { get; set; }
    public Guid? PrLineId { get; set; }
    public string Sku { get; set; } = "";
    public string Description { get; set; } = "";
    public ItemType ItemType { get; set; }
    public string Uom { get; set; } = "ea";
    public decimal Quantity { get; set; }
    public decimal UnitPrice { get; set; }
    public decimal TaxRatePct { get; set; }
    public decimal ReceivedQty { get; set; }
    public decimal RejectedQty { get; set; }
    public decimal CancelledQty { get; set; }
    public decimal InvoicedQty { get; set; }
    public decimal OpenBalance => Quantity - ReceivedQty - CancelledQty;
}

public class PoVersion
{
    public Guid PoId { get; set; }
    public int VersionNo { get; set; }
    public string Reason { get; set; } = "";
    public string SnapshotJson { get; set; } = "";
    public Guid ChangedBy { get; set; }
    public DateTime CreatedAt { get; set; }
}

public class ChangeOrder : VersionedEntity
{
    public string Number { get; set; } = "";
    public Guid PoId { get; set; }
    public int FromVersion { get; set; }
    public int ToVersion { get; set; }
    public ChangeOrderStatus Status { get; set; }
    public string Reason { get; set; } = "";
    public string ProposedLinesJson { get; set; } = "[]";
    public decimal OldSubtotalBase { get; set; }
    public decimal NewSubtotalBase { get; set; }
    public decimal DeltaBase { get; set; }
    public bool RequiresApproval { get; set; }
    public Guid RequestedBy { get; set; }
    public DateTime CreatedAt { get; set; }
    public DateTime? AppliedAt { get; set; }
}

// ---------- Receipts ----------
public class GoodsReceipt : VersionedEntity
{
    public string Number { get; set; } = "";
    public Guid PoId { get; set; }
    public Guid ReceivedBy { get; set; }
    public DateTime ReceivedAt { get; set; }
    public string? DeliveryNote { get; set; }
    public string? Notes { get; set; }
    public List<GrnLine> Lines { get; set; } = [];
}

public class GrnLine : VersionedEntity
{
    public Guid GrnId { get; set; }
    public Guid PoLineId { get; set; }
    public decimal QuantityAccepted { get; set; }
    public decimal QuantityRejected { get; set; }
    public string? RejectReason { get; set; }
}

// ---------- Invoices ----------
public class Invoice : VersionedEntity
{
    public string Number { get; set; } = "";
    public string VendorInvoiceNo { get; set; } = "";
    public string VendorInvoiceNoNormalized { get; set; } = "";
    public Guid VendorId { get; set; }
    public Vendor? Vendor { get; set; }
    public Guid PoId { get; set; }
    public PurchaseOrder? Po { get; set; }
    public InvoiceStatus Status { get; set; } = InvoiceStatus.Submitted;
    public DateTime InvoiceDate { get; set; }
    public DateTime? DueDate { get; set; }
    public string Currency { get; set; } = Rules.BaseCurrency;
    public decimal Subtotal { get; set; }
    public decimal TaxTotal { get; set; }
    public decimal Total => Subtotal + TaxTotal;
    public decimal? DeclaredTotal { get; set; }
    public Guid SubmittedBy { get; set; }
    public DateTime SubmittedAt { get; set; }
    public DateTime? MatchedAt { get; set; }
    public Guid? OverriddenBy { get; set; }
    public string? OverrideReason { get; set; }
    public Guid? ReadyToPayBy { get; set; }
    public DateTime? ReadyToPayAt { get; set; }
    public Guid? PaidBy { get; set; }
    public DateTime? PaidAt { get; set; }
    public string? PaymentReference { get; set; }
    public string? PaidToAccount { get; set; }
    public List<InvoiceLine> Lines { get; set; } = [];
    public List<Discrepancy> Discrepancies { get; set; } = [];
}

public class InvoiceLine : VersionedEntity
{
    public Guid InvoiceId { get; set; }
    public Guid PoLineId { get; set; }
    public decimal Quantity { get; set; }
    public decimal UnitPrice { get; set; }
    public decimal TaxRatePct { get; set; }
    public decimal Net => Math.Round(Quantity * UnitPrice, 2, MidpointRounding.AwayFromZero);
    public decimal TaxAmount => Math.Round(Net * TaxRatePct / 100m, 2, MidpointRounding.AwayFromZero);
}

public class Discrepancy : Entity
{
    public Guid InvoiceId { get; set; }
    public DiscrepancyType Type { get; set; }
    public Guid? PoLineId { get; set; }
    public string Message { get; set; } = "";
    public string? Expected { get; set; }
    public string? Actual { get; set; }
}

// ---------- Cross-cutting ----------
public class AuditEntry
{
    public long Id { get; set; }
    public DateTime Timestamp { get; set; }
    public Guid? ActorId { get; set; }
    public string ActorEmail { get; set; } = "system";
    public string ActorRoles { get; set; } = "";
    public string Action { get; set; } = "";
    public string EntityType { get; set; } = "";
    public Guid? EntityId { get; set; }
    public string? Reason { get; set; }
    public string? BeforeJson { get; set; }
    public string? AfterJson { get; set; }
    public string? DiffJson { get; set; }
    public string? IpAddress { get; set; }
    public string RequestId { get; set; } = "";
}

public class OutboxMessage : VersionedEntity
{
    public OutboxChannel Channel { get; set; }
    public string Topic { get; set; } = "";
    public Guid? RecipientUserId { get; set; }
    public string? RecipientEmail { get; set; }
    public string Subject { get; set; } = "";
    public string Body { get; set; } = "";
    public string? Link { get; set; }
    public OutboxStatus Status { get; set; } = OutboxStatus.Pending;
    public int Attempts { get; set; }
    public DateTime CreatedAt { get; set; }
    public DateTime AvailableAt { get; set; }
    public DateTime? LockedUntil { get; set; }
    public DateTime? ProcessedAt { get; set; }
    public string? LastError { get; set; }
}

public class Notification : Entity
{
    public Guid UserId { get; set; }
    public Guid OutboxMessageId { get; set; }
    public string Title { get; set; } = "";
    public string Body { get; set; } = "";
    public string? Link { get; set; }
    public bool IsRead { get; set; }
    public DateTime CreatedAt { get; set; }
}

public class IdempotencyRecord : Entity
{
    public string Scope { get; set; } = "";
    public string Key { get; set; } = "";
    public string RequestHash { get; set; } = "";
    public bool Completed { get; set; }
    public int ResponseStatus { get; set; }
    public string? ResponseBody { get; set; }
    public string? ResponseContentType { get; set; }
    public DateTime CreatedAt { get; set; }
}

public class SequenceCounter : VersionedEntity
{
    public string Key { get; set; } = "";
    public long Value { get; set; }
}
