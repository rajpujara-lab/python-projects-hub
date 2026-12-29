namespace PoDesk.Contracts;

public static class Roles
{
    public const string Requester = "requester";
    public const string DeptApprover = "dept_approver";
    public const string FinanceApprover = "finance_approver";
    public const string ProcurementOfficer = "procurement_officer";
    public const string VendorUser = "vendor_user";
    public const string Auditor = "auditor";
    // Extensions to the required set: category reviewer (IT / security) and system administrator (configuration only).
    public const string ItReviewer = "it_reviewer";
    public const string Admin = "admin";

    public static readonly string[] All =
        [Requester, DeptApprover, FinanceApprover, ProcurementOfficer, VendorUser, Auditor, ItReviewer, Admin];

    /// <summary>Roles that may read every record (read-only oversight or full procurement visibility).</summary>
    public static readonly string[] GlobalViewers = [FinanceApprover, ProcurementOfficer, Auditor, Admin];
}

public static class SettingKeys
{
    public const string PriceTolerancePct = "match.price_tolerance_pct";
    public const string QtyTolerancePct = "match.qty_tolerance_pct";
    public const string TaxToleranceAbs = "match.tax_tolerance_abs";
    public const string DefaultVatPct = "tax.default_vat_pct";
    public const string ChangeOrderTolerancePct = "po.change_order_tolerance_pct";
    public const string PoOverPrTolerancePct = "po.over_pr_tolerance_pct";
    public const string ReminderFraction = "sla.reminder_fraction";
}

public static class Categories
{
    public static readonly string[] All = ["IT", "Security", "Office", "Facilities", "Services", "Construction", "Other"];
}
