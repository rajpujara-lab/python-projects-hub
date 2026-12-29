namespace PoDesk.Contracts;

public enum PrStatus { Draft, Submitted, ChangesRequested, Approved, Rejected, Cancelled, PoIssued, PartiallyReceived, Closed }
public enum PoStatus { Issued, Acknowledged, PartiallyReceived, FullyReceived, Closed, Cancelled }
public enum RfqStatus { Open, Closed, Awarded, Cancelled }
public enum QuoteStatus { Submitted, Withdrawn, Awarded, Lost }
public enum InvoiceStatus { Submitted, Matched, Exception, ReadyToPay, Paid, Rejected }
public enum VendorStatus { Pending, Approved, Suspended }
public enum StepStatus { Waiting, Pending, Approved, Rejected, ChangesRequested, Cancelled }
public enum SubjectType { Requisition, ChangeOrder }
public enum ReservationStatus { Reserved, Committed, Released }
public enum ChangeOrderStatus { PendingApproval, Applied, Rejected, Cancelled }
public enum BankChangeStatus { Pending, Approved, Rejected }
public enum ItemType { Goods, Service }
public enum DiscrepancyType { ItemNotOnPo, QuantityExceedsReceipt, PriceVariance, TaxMismatch, TotalMismatch, CurrencyMismatch }
public enum OutboxChannel { InApp, Email }
public enum OutboxStatus { Pending, Sent, DeadLetter }
public enum ApprovalDecision { Approve, Reject, RequestChanges }
public enum InvoiceResolution { Override, Reject }
