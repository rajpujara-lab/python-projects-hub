namespace PoDesk.Contracts;

public sealed class InvalidStateTransitionException(string machine, string from, string to, IReadOnlyCollection<string> allowed)
    : Exception($"{machine}: transition '{from}' -> '{to}' is not allowed. Allowed from '{from}': [{string.Join(", ", allowed)}].")
{
    public string Machine { get; } = machine;
    public string From { get; } = from;
    public string To { get; } = to;
    public IReadOnlyCollection<string> Allowed { get; } = allowed;
}

/// <summary>Explicit, table-driven state machine. All status changes on the server go through <see cref="Ensure"/>.</summary>
public sealed class StateMachine<T> where T : struct, Enum
{
    private readonly Dictionary<T, T[]> _map;
    public string Name { get; }

    public StateMachine(string name, Dictionary<T, T[]> map)
    {
        Name = name;
        _map = map;
    }

    public IReadOnlyCollection<T> AllowedFrom(T from) => _map.TryGetValue(from, out var to) ? to : [];
    public bool Can(T from, T to) => AllowedFrom(from).Contains(to);

    public void Ensure(T from, T to)
    {
        if (!Can(from, to))
            throw new InvalidStateTransitionException(Name, from.ToString(), to.ToString(), AllowedFrom(from).Select(x => x.ToString()).ToArray());
    }

    public bool IsTerminal(T state) => AllowedFrom(state).Count == 0;

    public Dictionary<string, string[]> Describe() =>
        Enum.GetValues<T>().ToDictionary(s => Json.Snake(s.ToString()), s => AllowedFrom(s).Select(x => Json.Snake(x.ToString())).ToArray());
}

public static class StateMachines
{
    public static readonly StateMachine<PrStatus> Requisition = new("PurchaseRequisition", new()
    {
        [PrStatus.Draft] = [PrStatus.Submitted, PrStatus.Cancelled],
        [PrStatus.Submitted] = [PrStatus.Approved, PrStatus.Rejected, PrStatus.ChangesRequested, PrStatus.Cancelled],
        [PrStatus.ChangesRequested] = [PrStatus.Submitted, PrStatus.Cancelled],
        [PrStatus.Approved] = [PrStatus.PoIssued, PrStatus.Cancelled],
        [PrStatus.PoIssued] = [PrStatus.PartiallyReceived, PrStatus.Closed],
        [PrStatus.PartiallyReceived] = [PrStatus.Closed],
    });

    public static readonly StateMachine<PoStatus> PurchaseOrder = new("PurchaseOrder", new()
    {
        [PoStatus.Issued] = [PoStatus.Acknowledged, PoStatus.Cancelled],
        [PoStatus.Acknowledged] = [PoStatus.PartiallyReceived, PoStatus.FullyReceived, PoStatus.Cancelled],
        [PoStatus.PartiallyReceived] = [PoStatus.FullyReceived, PoStatus.Closed],
        [PoStatus.FullyReceived] = [PoStatus.Closed],
    });

    public static readonly StateMachine<RfqStatus> Rfq = new("Rfq", new()
    {
        [RfqStatus.Open] = [RfqStatus.Closed, RfqStatus.Cancelled],
        [RfqStatus.Closed] = [RfqStatus.Awarded, RfqStatus.Cancelled],
    });

    public static readonly StateMachine<InvoiceStatus> Invoice = new("Invoice", new()
    {
        [InvoiceStatus.Submitted] = [InvoiceStatus.Matched, InvoiceStatus.Exception],
        [InvoiceStatus.Exception] = [InvoiceStatus.Matched, InvoiceStatus.Rejected],
        [InvoiceStatus.Matched] = [InvoiceStatus.ReadyToPay, InvoiceStatus.Rejected],
        [InvoiceStatus.ReadyToPay] = [InvoiceStatus.Paid],
    });

    public static readonly StateMachine<VendorStatus> Vendor = new("Vendor", new()
    {
        [VendorStatus.Pending] = [VendorStatus.Approved],
        [VendorStatus.Approved] = [VendorStatus.Suspended],
        [VendorStatus.Suspended] = [VendorStatus.Approved],
    });

    public static readonly StateMachine<StepStatus> ApprovalStep = new("ApprovalStep", new()
    {
        [StepStatus.Waiting] = [StepStatus.Pending, StepStatus.Cancelled],
        [StepStatus.Pending] = [StepStatus.Approved, StepStatus.Rejected, StepStatus.ChangesRequested, StepStatus.Cancelled],
    });

    public static readonly StateMachine<ChangeOrderStatus> ChangeOrder = new("ChangeOrder", new()
    {
        [ChangeOrderStatus.PendingApproval] = [ChangeOrderStatus.Applied, ChangeOrderStatus.Rejected, ChangeOrderStatus.Cancelled],
    });

    public static readonly StateMachine<ReservationStatus> Reservation = new("BudgetReservation", new()
    {
        [ReservationStatus.Reserved] = [ReservationStatus.Committed, ReservationStatus.Released],
        [ReservationStatus.Committed] = [ReservationStatus.Released],
    });

    public static readonly StateMachine<BankChangeStatus> BankChange = new("VendorBankChange", new()
    {
        [BankChangeStatus.Pending] = [BankChangeStatus.Approved, BankChangeStatus.Rejected],
    });

    public static Dictionary<string, Dictionary<string, string[]>> DescribeAll() => new()
    {
        ["requisition"] = Requisition.Describe(),
        ["purchase_order"] = PurchaseOrder.Describe(),
        ["rfq"] = Rfq.Describe(),
        ["invoice"] = Invoice.Describe(),
        ["vendor"] = Vendor.Describe(),
        ["approval_step"] = ApprovalStep.Describe(),
        ["change_order"] = ChangeOrder.Describe(),
    };
}
