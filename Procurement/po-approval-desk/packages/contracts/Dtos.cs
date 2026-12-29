using System.ComponentModel.DataAnnotations;

namespace PoDesk.Contracts;

// ===== Auth / organisation =====
public sealed record LoginRequest([Required, EmailAddress] string Email, [Required] string Password);
public sealed record UserDto(Guid Id, string Email, string DisplayName, string[] Roles, Guid? DepartmentId, Guid? VendorId, decimal? ApprovalLimit, bool IsActive);
public sealed record LoginResponse(string Token, DateTime ExpiresAt, UserDto User);

public sealed record CreateUserRequest(
    [Required, EmailAddress] string Email, [Required, StringLength(120)] string DisplayName,
    [Required, MinLength(8)] string Password, [Required, MinLength(1)] string[] Roles,
    Guid? DepartmentId = null, Guid? VendorId = null, decimal? ApprovalLimit = null);
public sealed record UpdateUserRolesRequest([Required] string[] Roles, Guid? DepartmentId = null, decimal? ApprovalLimit = null, bool IsActive = true);

public sealed record DepartmentRequest([Required, StringLength(20)] string Code, [Required, StringLength(120)] string Name);
public sealed record DepartmentDto(Guid Id, string Code, string Name);
public sealed record CostCenterRequest([Required, StringLength(20)] string Code, [Required, StringLength(120)] string Name, [Required] Guid DepartmentId);
public sealed record CostCenterDto(Guid Id, string Code, string Name, Guid DepartmentId);

public sealed record BudgetRequest([Required] Guid CostCenterId, [Required, StringLength(80)] string Name,
    [Required] DateTime StartDate, [Required] DateTime EndDate, [Range(0.01, 1e12)] decimal Allocated);
public sealed record BudgetDto(Guid Id, Guid CostCenterId, string CostCenterCode, string Name, DateTime StartDate, DateTime EndDate,
    decimal Allocated, decimal Reserved, decimal Committed, decimal Available, int Version);

public sealed record FxRateRequest([Required, Currency] string Currency, [Range(0.000001, 1e9)] decimal RateToBase, [Required] DateTime EffectiveDate);
public sealed record FxRateDto(Guid Id, string Currency, decimal RateToBase, DateTime EffectiveDate);

public sealed record DelegationRequest([Required] Guid ToUserId, [Required] DateTime StartsAt, [Required] DateTime EndsAt, string? Reason = null, Guid? FromUserId = null);
public sealed record DelegationDto(Guid Id, Guid FromUserId, string FromName, Guid ToUserId, string ToName, DateTime StartsAt, DateTime EndsAt, string? Reason, DateTime? RevokedAt);

public sealed record SettingDto(string Key, string Value, string? Description);
public sealed record SettingUpdateRequest([Required] string Value);

// ===== Vendors =====
public sealed record VendorRegisterRequest(
    [Required, StringLength(160)] string Name, [Required, EmailAddress] string Email,
    [Required, NepalTaxId] string PanNumber, [NepalTaxId] string? VatNumber,
    [Required] string BankName, [Required] string BankAccountName, [Required, StringLength(40, MinimumLength = 6)] string BankAccountNumber,
    string? Address = null, string? Phone = null);
public sealed record VendorUpdateRequest([Required, StringLength(160)] string Name, [Required, EmailAddress] string Email, string? Address, string? Phone);
public sealed record VendorDto(Guid Id, string Code, string Name, string Email, string? Address, string? Phone, string PanNumber, string? VatNumber,
    VendorStatus Status, string BankName, string BankAccountName, string BankAccountNumber, DateTime CreatedAt, Guid? ApprovedBy, int Version);
public sealed record BankChangeRequest([Required] string BankName, [Required] string BankAccountName, [Required, StringLength(40, MinimumLength = 6)] string BankAccountNumber, [Required] string Reason);
public sealed record BankChangeDto(Guid Id, Guid VendorId, string VendorName, string NewBankName, string NewBankAccountName, string NewBankAccountNumber,
    string Reason, BankChangeStatus Status, Guid RequestedBy, Guid? FirstApprovedBy, Guid? SecondApprovedBy, DateTime CreatedAt, DateTime? AppliedAt);
public sealed record ReviewRequest(string? Comment = null);

public sealed record CatalogItemRequest([Required, StringLength(60)] string Sku, [Required, StringLength(200)] string Name, [Required] string Category,
    [Required] string Uom, [Range(0.01, 1e12)] decimal UnitPrice, [Required, Currency] string Currency, ItemType ItemType, [Required] DateTime ValidFrom, DateTime? ValidTo);
public sealed record CatalogItemDto(Guid Id, Guid VendorId, string VendorName, string Sku, string Name, string Category, string Uom, decimal UnitPrice,
    string Currency, ItemType ItemType, DateTime ValidFrom, DateTime? ValidTo, bool IsActive);

// ===== Requisitions =====
public sealed record PrLineRequest(Guid? CatalogItemId, string? Description, ItemType ItemType, [Range(0.001, 1e9)] decimal Quantity, string? Uom, decimal? EstimatedUnitPrice);
public sealed record SavePrRequest(
    [Required, StringLength(200)] string Title, [Required] Guid CostCenterId, [Required] string Category,
    [Required, StringLength(2000, MinimumLength = 10)] string Justification, [Required, Currency] string Currency,
    DateTime? NeededBy, [Required, MinLength(1)] List<PrLineRequest> Lines, int? ExpectedVersion = null);
public sealed record PrLineDto(Guid Id, int LineNo, Guid? CatalogItemId, string Description, ItemType ItemType, decimal Quantity, string Uom, decimal EstimatedUnitPrice, decimal LineTotal);
public sealed record AttachmentDto(Guid Id, string FileName, string ContentType, long SizeBytes, DateTime UploadedAt, Guid UploadedBy);
public sealed record PrDto(Guid Id, string Number, string Title, PrStatus Status, Guid RequesterId, string RequesterName, Guid DepartmentId, Guid CostCenterId, string CostCenterCode,
    string Category, string Justification, string Currency, decimal? FxRate, decimal TotalAmount, decimal? TotalBase, DateTime? NeededBy,
    DateTime CreatedAt, DateTime? SubmittedAt, int ApprovalRound, int Version, List<PrLineDto> Lines, List<AttachmentDto> Attachments, List<ApprovalStepDto> Approvals);

// ===== Approvals =====
public sealed record DecisionRequest(string? Comment = null);
public sealed record ApprovalStepDto(Guid Id, SubjectType SubjectType, Guid SubjectId, string SubjectNumber, int Round, int Stage, string ApproverRole, Guid? DepartmentScopeId,
    StepStatus Status, decimal AmountBase, Guid? DecidedBy, string? DecidedByName, Guid? OnBehalfOf, DateTime? DecidedAt, string? Comment,
    DateTime? DueAt, int EscalationLevel, string? EscalatedToRole, int Version);
public sealed record ApprovalRuleRequest([Required, StringLength(120)] string Name, [Range(0, 1e13)] decimal MinAmount, decimal? MaxAmount, Guid? DepartmentId, string? Category,
    [Required] string ApproverRole, [Range(1, 20)] int Stage, [Range(1, 720)] int SlaHours, bool IsActive = true);
public sealed record ApprovalRuleDto(Guid Id, string Name, decimal MinAmount, decimal? MaxAmount, Guid? DepartmentId, string? Category, string ApproverRole, int Stage, int SlaHours, bool IsActive);

// ===== RFQ =====
public sealed record CreateRfqRequest([Required] Guid PrId, [Required] DateTime Deadline, [Required, MinLength(1)] List<Guid> VendorIds, string? Notes = null);
public sealed record QuoteLineRequest([Required] Guid PrLineId, [Range(0.01, 1e12)] decimal UnitPrice);
public sealed record SubmitQuoteRequest([Required, MinLength(1)] List<QuoteLineRequest> Lines, [Range(0, 3650)] int DeliveryDays, [Range(0, 600)] int WarrantyMonths,
    [Range(0, 100)] decimal TaxRatePct, string? Notes = null, Guid? VendorId = null);
public sealed record AwardRequest([Required] Guid QuoteId, [Required, MinLength(5)] string Reason);
public sealed record QuoteLineDto(Guid PrLineId, string Description, decimal Quantity, decimal UnitPrice, decimal LineTotal);
public sealed record QuoteDto(Guid Id, Guid RfqId, Guid VendorId, string VendorName, QuoteStatus Status, decimal Subtotal, decimal TaxAmount, decimal Total,
    int DeliveryDays, int WarrantyMonths, decimal TaxRatePct, string? Notes, DateTime SubmittedAt, List<QuoteLineDto> Lines,
    bool? LowestPrice = null, bool? FastestDelivery = null, bool? LongestWarranty = null, decimal? Score = null);
public sealed record RfqDto(Guid Id, string Number, Guid PrId, string PrNumber, RfqStatus Status, DateTime Deadline, string? Notes, Guid CreatedBy, DateTime CreatedAt,
    List<Guid> InvitedVendorIds, int QuoteCount, bool Sealed, Guid? AwardedQuoteId, string Currency);
public sealed record ComparisonDto(RfqDto Rfq, List<QuoteDto> Quotes, string ScoringNote);

// ===== Purchase orders =====
public sealed record CreatePoRequest([Required] Guid PrId, Guid? VendorId, Guid? QuoteId, string? PaymentTerms, DateTime? DeliveryDate);
public sealed record PoLineDto(Guid Id, int LineNo, Guid? PrLineId, string Sku, string Description, ItemType ItemType, string Uom, decimal Quantity, decimal UnitPrice, decimal TaxRatePct,
    decimal ReceivedQty, decimal RejectedQty, decimal CancelledQty, decimal InvoicedQty, decimal OpenBalance, decimal LineTotal);
public sealed record PoDto(Guid Id, string Number, Guid PrId, string PrNumber, Guid VendorId, string VendorName, PoStatus Status, int CurrentVersion, int AcknowledgedVersion, bool NeedsAcknowledgement,
    string Currency, decimal FxRate, decimal Subtotal, decimal TaxTotal, decimal Total, decimal SubtotalBase, decimal CommittedBase, string? PaymentTerms, DateTime? DeliveryDate,
    int WarrantyMonths, Guid IssuedBy, DateTime IssuedAt, DateTime? AcknowledgedAt, int Version, List<PoLineDto> Lines, ChangeOrderDto? PendingChangeOrder);
public sealed record ChangeOrderLineRequest([Required] Guid PoLineId, [Range(0, 1e9)] decimal Quantity, [Range(0.01, 1e12)] decimal UnitPrice);
public sealed record ChangeOrderRequest([Required, MinLength(5)] string Reason, [Required, MinLength(1)] List<ChangeOrderLineRequest> Lines);
public sealed record ChangeOrderDto(Guid Id, string Number, Guid PoId, int FromVersion, int ToVersion, ChangeOrderStatus Status, string Reason, decimal OldSubtotalBase, decimal NewSubtotalBase,
    decimal DeltaBase, bool RequiresApproval, Guid RequestedBy, DateTime CreatedAt, DateTime? AppliedAt, List<ChangeOrderLineRequest> Lines);
public sealed record PoVersionDto(int VersionNo, string Reason, Guid ChangedBy, DateTime CreatedAt, string SnapshotJson);

// ===== Goods receipt =====
public sealed record ReceiptLineRequest([Required] Guid PoLineId, [Range(0, 1e9)] decimal QuantityAccepted, [Range(0, 1e9)] decimal QuantityRejected, string? RejectReason = null);
public sealed record CreateReceiptRequest([Required, MinLength(1)] List<ReceiptLineRequest> Lines, string? DeliveryNote = null, string? Notes = null);
public sealed record ReceiptLineDto(Guid PoLineId, int LineNo, string Description, decimal QuantityAccepted, decimal QuantityRejected, string? RejectReason);
public sealed record ReceiptDto(Guid Id, string Number, Guid PoId, Guid ReceivedBy, DateTime ReceivedAt, string? DeliveryNote, string? Notes, List<ReceiptLineDto> Lines);
public sealed record CancelBackorderRequest([Required] Guid PoLineId, decimal? Quantity, [Required, MinLength(5)] string Reason);

// ===== Invoices =====
public sealed record InvoiceLineRequest([Required] Guid PoLineId, [Range(0.001, 1e9)] decimal Quantity, [Range(0.01, 1e12)] decimal UnitPrice, [Range(0, 100)] decimal TaxRatePct);
public sealed record CreateInvoiceRequest([Required] Guid PoId, [Required, StringLength(60)] string VendorInvoiceNo, [Required] DateTime InvoiceDate, DateTime? DueDate,
    [Required, Currency] string Currency, decimal? DeclaredTotal, [Required, MinLength(1)] List<InvoiceLineRequest> Lines);
public sealed record ResolveInvoiceRequest([Required] InvoiceResolution Resolution, [Required, MinLength(5)] string Reason);
public sealed record PayInvoiceRequest([Required, StringLength(80)] string PaymentReference);
public sealed record DiscrepancyDto(Guid Id, DiscrepancyType Type, Guid? PoLineId, string Message, string? Expected, string? Actual);
public sealed record InvoiceLineDto(Guid Id, Guid PoLineId, int LineNo, string Description, decimal Quantity, decimal UnitPrice, decimal TaxRatePct, decimal TaxAmount, decimal LineTotal);
public sealed record InvoiceDto(Guid Id, string Number, string VendorInvoiceNo, Guid VendorId, string VendorName, Guid PoId, string PoNumber, InvoiceStatus Status, DateTime InvoiceDate, DateTime? DueDate,
    string Currency, decimal Subtotal, decimal TaxTotal, decimal Total, decimal? DeclaredTotal, Guid SubmittedBy, DateTime SubmittedAt, DateTime? MatchedAt,
    Guid? OverriddenBy, string? OverrideReason, Guid? ReadyToPayBy, DateTime? ReadyToPayAt, Guid? PaidBy, DateTime? PaidAt, string? PaymentReference,
    int Version, List<InvoiceLineDto> Lines, List<DiscrepancyDto> Discrepancies);

// ===== Ops =====
public sealed record AuditDto(long Id, DateTime Timestamp, Guid? ActorId, string ActorEmail, string Action, string EntityType, Guid? EntityId, string? Reason,
    string? BeforeJson, string? AfterJson, string? DiffJson, string? IpAddress, string RequestId);
public sealed record NotificationDto(Guid Id, string Title, string Body, string? Link, bool IsRead, DateTime CreatedAt);
public sealed record OutboxDto(Guid Id, OutboxChannel Channel, string Topic, Guid? RecipientUserId, string Subject, OutboxStatus Status, int Attempts, DateTime CreatedAt, DateTime? ProcessedAt, string? LastError);
public sealed record PagedResult<T>(List<T> Items, int Total, int Page, int PageSize);
