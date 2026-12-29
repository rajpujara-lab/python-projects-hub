using Microsoft.EntityFrameworkCore;
using PoDesk.Contracts;
using PoDesk.Domain.Entities;

namespace PoDesk.Domain.Services;

/// <summary>
/// Budget encumbrance. Reserved = held for submitted/approved PRs, Committed = issued POs.
/// Every mutation loads the budget row under a lock (PostgreSQL: SELECT ... FOR UPDATE) and always under the
/// optimistic Version token, so two simultaneous requests can never overspend the same budget.
/// Budgets track net (ex-VAT) amounts in the base currency (NPR); VAT is recoverable input tax.
/// </summary>
public sealed class BudgetService(PoDbContext db, TimeProvider clock, AuditWriter audit)
{
    private async Task<Budget> LoadForUpdateAsync(Guid budgetId)
    {
        await db.LockRowAsync("Budgets", budgetId);
        return await db.Budgets.SingleOrDefaultAsync(b => b.Id == budgetId) ?? throw DomainException.NotFound("Budget", budgetId);
    }

    public async Task<Budget> FindActiveForUpdateAsync(Guid costCenterId)
    {
        var now = clock.GetUtcNow().UtcDateTime;
        var candidates = await db.Budgets.AsNoTracking().Where(b => b.CostCenterId == costCenterId).ToListAsync();
        var match = candidates.FirstOrDefault(b => b.StartDate <= now && b.EndDate >= now)
            ?? throw DomainException.Invalid("no_active_budget", "The cost center has no active budget for today.");
        return await LoadForUpdateAsync(match.Id);
    }

    public async Task ReserveAsync(SubjectType type, Guid subjectId, Guid costCenterId, decimal amountBase)
    {
        var budget = await FindActiveForUpdateAsync(costCenterId);
        if (budget.Available < amountBase)
            throw DomainException.Conflict("insufficient_budget",
                $"Budget '{budget.Name}' has {budget.Available:N2} NPR available but {amountBase:N2} NPR is required.");

        var before = audit.Snapshot(budget);
        budget.Reserved += amountBase;
        db.Reservations.Add(new BudgetReservation
        {
            BudgetId = budget.Id, SubjectType = type, SubjectId = subjectId, AmountBase = amountBase,
            Status = ReservationStatus.Reserved, CreatedAt = clock.GetUtcNow().UtcDateTime,
        });
        audit.Changed("budget.reserve", budget, before, $"{type} {subjectId}");
    }

    public async Task ReleaseReservedAsync(SubjectType type, Guid subjectId, string reason)
    {
        var res = await db.Reservations.SingleOrDefaultAsync(r => r.SubjectType == type && r.SubjectId == subjectId && r.Status == ReservationStatus.Reserved);
        if (res is null) return;
        var budget = await LoadForUpdateAsync(res.BudgetId);
        var before = audit.Snapshot(budget);
        StateMachines.Reservation.Ensure(res.Status, ReservationStatus.Released);
        budget.Reserved -= res.AmountBase;
        res.Status = ReservationStatus.Released;
        res.ClosedAt = clock.GetUtcNow().UtcDateTime;
        audit.Changed("budget.release", budget, before, reason);
    }

    /// <summary>Converts the PR hold into a commitment for the PO subtotal (releases the surplus, or checks the extra).</summary>
    public async Task<Guid> CommitFromRequisitionAsync(Guid prId, decimal poSubtotalBase)
    {
        var res = await db.Reservations.SingleOrDefaultAsync(r => r.SubjectType == SubjectType.Requisition && r.SubjectId == prId && r.Status == ReservationStatus.Reserved)
            ?? throw DomainException.Conflict("no_reservation", "The requisition has no active budget reservation.");
        var budget = await LoadForUpdateAsync(res.BudgetId);
        var before = audit.Snapshot(budget);

        budget.Reserved -= res.AmountBase;
        if (budget.Available < poSubtotalBase)
            throw DomainException.Conflict("insufficient_budget", $"Budget '{budget.Name}' cannot cover the PO amount of {poSubtotalBase:N2} NPR.");
        budget.Committed += poSubtotalBase;

        StateMachines.Reservation.Ensure(res.Status, ReservationStatus.Committed);
        res.Status = ReservationStatus.Committed;
        res.AmountBase = poSubtotalBase;
        res.ClosedAt = clock.GetUtcNow().UtcDateTime;
        audit.Changed("budget.commit", budget, before, $"PR {prId}");
        return budget.Id;
    }

    public Task<Guid> BudgetIdForRequisitionAsync(Guid prId) =>
        db.Reservations.AsNoTracking().Where(r => r.SubjectType == SubjectType.Requisition && r.SubjectId == prId && r.Status == ReservationStatus.Committed)
            .Select(r => r.BudgetId).SingleOrDefaultAsync();

    /// <summary>Immediate commitment change for a PO (positive = more, negative = release).</summary>
    public async Task AdjustCommitmentAsync(Guid budgetId, decimal deltaBase, string reason)
    {
        if (deltaBase == 0) return;
        var budget = await LoadForUpdateAsync(budgetId);
        var before = audit.Snapshot(budget);
        if (deltaBase > 0 && budget.Available < deltaBase)
            throw DomainException.Conflict("insufficient_budget", $"Budget '{budget.Name}' has {budget.Available:N2} NPR available but {deltaBase:N2} NPR more is required.");
        budget.Committed += deltaBase;
        audit.Changed(deltaBase > 0 ? "budget.commit" : "budget.release_commitment", budget, before, reason);
    }

    /// <summary>Moves a reserved change-order delta into committed.</summary>
    public async Task CommitReservedAsync(SubjectType type, Guid subjectId)
    {
        var res = await db.Reservations.SingleOrDefaultAsync(r => r.SubjectType == type && r.SubjectId == subjectId && r.Status == ReservationStatus.Reserved);
        if (res is null) return;
        var budget = await LoadForUpdateAsync(res.BudgetId);
        var before = audit.Snapshot(budget);
        StateMachines.Reservation.Ensure(res.Status, ReservationStatus.Committed);
        budget.Reserved -= res.AmountBase;
        budget.Committed += res.AmountBase;
        res.Status = ReservationStatus.Committed;
        res.ClosedAt = clock.GetUtcNow().UtcDateTime;
        audit.Changed("budget.commit", budget, before, $"{type} {subjectId}");
    }
}
