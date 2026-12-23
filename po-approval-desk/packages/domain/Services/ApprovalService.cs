using Microsoft.EntityFrameworkCore;
using PoDesk.Contracts;
using PoDesk.Domain.Entities;

namespace PoDesk.Domain.Services;

public enum ApprovalOutcome { None, Approved, Rejected, ChangesRequested }

public sealed record DecisionResult(ApprovalStep Step, ApprovalOutcome Outcome, bool Replayed);

/// <summary>
/// Rule-driven approval engine. Every active <see cref="ApprovalRule"/> matching the document (amount tier in NPR, department,
/// category) yields one step. Steps with the same Stage run in parallel; ascending stages run as a sequential chain.
/// Supports delegation, separation of duties and SLA reminders / escalation.
/// </summary>
public sealed class ApprovalService(PoDbContext db, ActorContext actor, AuditWriter audit, Notifier notifier, UserDirectory users, TimeProvider clock)
{
    private static readonly Dictionary<string, string?> EscalationRole = new()
    {
        [Roles.DeptApprover] = Roles.FinanceApprover,
        [Roles.ItReviewer] = Roles.FinanceApprover,
        [Roles.ProcurementOfficer] = Roles.FinanceApprover,
        [Roles.FinanceApprover] = null,
    };

    public static bool Matches(AppUser identity, ApprovalStep step)
    {
        bool Has(string role) => identity.Roles.Any(r => r.Role == role);
        var primary = Has(step.ApproverRole)
            && (step.DepartmentScopeId is null || step.ApproverRole != Roles.DeptApprover || identity.DepartmentId == step.DepartmentScopeId);
        var escalated = step.EscalatedToRole is not null && Has(step.EscalatedToRole);
        if (!primary && !escalated) return false;
        return identity.ApprovalLimitBase is not { } limit || step.AmountBase <= limit;
    }

    public async Task<List<Guid>> EligibleUserIdsAsync(ApprovalStep step)
    {
        var roles = new List<string> { step.ApproverRole };
        if (step.EscalatedToRole is not null) roles.Add(step.EscalatedToRole);
        var candidates = await db.Users.Include(u => u.Roles).AsNoTracking()
            .Where(u => u.IsActive && u.Roles.Any(r => roles.Contains(r.Role))).ToListAsync();
        var direct = candidates.Where(u => Matches(u, step) && u.Id != step.SubjectOwnerId).Select(u => u.Id).ToList();
        var now = clock.GetUtcNow().UtcDateTime;
        var delegates = await db.Delegations.AsNoTracking()
            .Where(d => direct.Contains(d.FromUserId) && d.RevokedAt == null && d.StartsAt <= now && d.EndsAt >= now)
            .Select(d => d.ToUserId).ToListAsync();
        return direct.Concat(delegates.Where(id => id != step.SubjectOwnerId)).Distinct().ToList();
    }

    public async Task<List<ApprovalStep>> StartAsync(SubjectType type, Guid subjectId, string number, Guid ownerId, Guid departmentId,
        string category, decimal amountBase, int round)
    {
        var rules = (await db.ApprovalRules.AsNoTracking().Where(r => r.IsActive).ToListAsync())
            .Where(r => amountBase >= r.MinAmount && (r.MaxAmount is null || amountBase < r.MaxAmount)
                        && (r.DepartmentId is null || r.DepartmentId == departmentId)
                        && (r.Category is null || string.Equals(r.Category, category, StringComparison.OrdinalIgnoreCase)))
            .ToList();
        if (rules.Count == 0)
            rules.Add(new ApprovalRule { Name = "Default department approval", ApproverRole = Roles.DeptApprover, Stage = 1, SlaHours = 24 });

        var now = clock.GetUtcNow().UtcDateTime;
        var firstStage = rules.Min(r => r.Stage);
        var steps = new List<ApprovalStep>();
        foreach (var g in rules.GroupBy(r => (r.Stage, r.ApproverRole)))
        {
            var rule = g.OrderBy(r => r.SlaHours).First();
            var step = new ApprovalStep
            {
                SubjectType = type, SubjectId = subjectId, SubjectNumber = number, SubjectOwnerId = ownerId, Round = round,
                Stage = rule.Stage, ApproverRole = rule.ApproverRole, AmountBase = amountBase, SlaHours = rule.SlaHours, CreatedAt = now,
                DepartmentScopeId = rule.ApproverRole == Roles.DeptApprover ? departmentId : null,
                Status = rule.Stage == firstStage ? StepStatus.Pending : StepStatus.Waiting,
                DueAt = rule.Stage == firstStage ? now.AddHours(rule.SlaHours) : null,
            };
            if ((await EligibleUserIdsAsync(step)).Count == 0)
                throw DomainException.Invalid("no_eligible_approver", $"No eligible '{step.ApproverRole}' approver exists for this request (other than the requester).");
            steps.Add(step);
            db.ApprovalSteps.Add(step);
        }

        audit.Event("approval.started", type.ToString(), subjectId, new { round, steps = steps.Select(s => new { s.Stage, s.ApproverRole }) });
        foreach (var s in steps.Where(s => s.Status == StepStatus.Pending)) await NotifyActivatedAsync(s);
        return steps;
    }

    private async Task NotifyActivatedAsync(ApprovalStep s) =>
        await notifier.NotifyUsersAsync(await EligibleUserIdsAsync(s), "approval.pending",
            $"Approval needed: {s.SubjectNumber}",
            $"{s.SubjectNumber} ({s.AmountBase:N2} NPR) awaits your approval as {s.ApproverRole}. SLA: {s.SlaHours}h.", $"/approvals/{s.Id}");

    public async Task<List<ApprovalStep>> InboxAsync(Guid userId)
    {
        var identities = await users.EffectiveIdentitiesAsync(userId);
        var pending = await db.ApprovalSteps.AsNoTracking().Where(s => s.Status == StepStatus.Pending).ToListAsync();
        return pending.Where(s => s.SubjectOwnerId != userId && identities.Any(i => i.Id != s.SubjectOwnerId && Matches(i, s)))
            .OrderBy(s => s.DueAt).ToList();
    }

    public async Task CancelOpenStepsAsync(SubjectType type, Guid subjectId, string reason)
    {
        var open = await db.ApprovalSteps.Where(s => s.SubjectType == type && s.SubjectId == subjectId
            && (s.Status == StepStatus.Pending || s.Status == StepStatus.Waiting)).ToListAsync();
        foreach (var s in open)
        {
            var before = audit.Snapshot(s);
            StateMachines.ApprovalStep.Ensure(s.Status, StepStatus.Cancelled);
            s.Status = StepStatus.Cancelled;
            s.Comment = reason;
            audit.Changed("approval.cancelled", s, before, reason);
        }
    }

    public async Task<DecisionResult> DecideAsync(Guid stepId, ApprovalDecision decision, string? comment)
    {
        var userId = actor.RequireUserId();
        var step = await db.ApprovalSteps.SingleOrDefaultAsync(s => s.Id == stepId) ?? throw DomainException.NotFound("Approval step", stepId);

        var target = decision switch
        {
            ApprovalDecision.Approve => StepStatus.Approved,
            ApprovalDecision.Reject => StepStatus.Rejected,
            _ => StepStatus.ChangesRequested,
        };

        // Double-click / retried request by the same actor: report the already-recorded decision instead of failing.
        if (step.Status == target && step.DecidedBy == userId)
            return new DecisionResult(step, ApprovalOutcome.None, true);
        if (step.Status != StepStatus.Pending)
            throw DomainException.Conflict("step_not_pending", $"Approval step is '{step.Status}' and can no longer be decided.");

        if (step.SubjectOwnerId == userId)
            throw DomainException.Forbidden("sod_self_approval", "Separation of duties: you cannot decide your own request.");
        if (decision == ApprovalDecision.RequestChanges && step.SubjectType != SubjectType.Requisition)
            throw DomainException.Invalid("changes_not_supported", "Only requisitions can be sent back for changes.");

        var identities = await users.EffectiveIdentitiesAsync(userId);
        var eligible = identities.FirstOrDefault(i => i.Id != step.SubjectOwnerId && Matches(i, step))
            ?? throw DomainException.Forbidden("rbac_denied", $"You are not an eligible '{step.ApproverRole}' approver for this step.");

        var alreadyDecided = await db.ApprovalSteps.AnyAsync(s => s.SubjectType == step.SubjectType && s.SubjectId == step.SubjectId
            && s.Round == step.Round && s.DecidedBy == userId && s.Status == StepStatus.Approved);
        if (alreadyDecided)
            throw DomainException.Forbidden("sod_single_approval", "Separation of duties: one person cannot approve more than one step of the same request.");

        var now = clock.GetUtcNow().UtcDateTime;
        var before = audit.Snapshot(step);
        StateMachines.ApprovalStep.Ensure(step.Status, target);
        step.Status = target;
        step.DecidedBy = userId;
        step.OnBehalfOf = eligible.Id != userId ? eligible.Id : null;
        step.DecidedAt = now;
        step.Comment = comment;
        audit.Changed($"approval.{Json.Snake(decision.ToString())}", step, before, comment);

        var siblings = await db.ApprovalSteps.Where(s => s.SubjectType == step.SubjectType && s.SubjectId == step.SubjectId && s.Round == step.Round).ToListAsync();

        if (decision != ApprovalDecision.Approve)
        {
            foreach (var s in siblings.Where(s => s.Id != step.Id && s.Status is StepStatus.Pending or StepStatus.Waiting))
            {
                var b = audit.Snapshot(s);
                StateMachines.ApprovalStep.Ensure(s.Status, StepStatus.Cancelled);
                s.Status = StepStatus.Cancelled;
                audit.Changed("approval.cancelled", s, b, "Another approver closed the request.");
            }
            return new DecisionResult(step, decision == ApprovalDecision.Reject ? ApprovalOutcome.Rejected : ApprovalOutcome.ChangesRequested, false);
        }

        if (siblings.Where(s => s.Stage == step.Stage).Any(s => s.Status != StepStatus.Approved))
            return new DecisionResult(step, ApprovalOutcome.None, false);

        var waiting = siblings.Where(s => s.Status == StepStatus.Waiting).ToList();
        if (waiting.Count == 0)
            return new DecisionResult(step, ApprovalOutcome.Approved, false);

        var nextStage = waiting.Min(s => s.Stage);
        foreach (var s in waiting.Where(s => s.Stage == nextStage))
        {
            var b = audit.Snapshot(s);
            StateMachines.ApprovalStep.Ensure(s.Status, StepStatus.Pending);
            s.Status = StepStatus.Pending;
            s.DueAt = now.AddHours(s.SlaHours);
            audit.Changed("approval.activated", s, b);
            await NotifyActivatedAsync(s);
        }
        return new DecisionResult(step, ApprovalOutcome.None, false);
    }

    // ---- SLA timers (called by the worker) ----
    public async Task<int> ProcessSlaAsync(decimal reminderFraction)
    {
        var now = clock.GetUtcNow().UtcDateTime;
        var pending = await db.ApprovalSteps.Where(s => s.Status == StepStatus.Pending && s.DueAt != null).ToListAsync();
        var touched = 0;
        foreach (var s in pending)
        {
            var due = s.DueAt!.Value;
            if (now >= due && s.EscalationLevel < 3)
            {
                var before = audit.Snapshot(s);
                s.EscalationLevel++;
                s.EscalatedToRole ??= EscalationRole.GetValueOrDefault(s.ApproverRole);
                s.DueAt = now.AddHours(s.SlaHours);
                s.ReminderSentAt = null;
                audit.Changed("approval.sla_escalated", s, before, $"SLA of {s.SlaHours}h breached (level {s.EscalationLevel}).");

                var ids = await EligibleUserIdsAsync(s);
                ids.AddRange(await users.UserIdsInRoleAsync(Roles.Admin));
                ids.Add(s.SubjectOwnerId);
                await notifier.NotifyUsersAsync(ids, "approval.escalated", $"SLA breach: {s.SubjectNumber}",
                    $"Approval for {s.SubjectNumber} is overdue (escalation level {s.EscalationLevel}).", $"/approvals/{s.Id}");
                touched++;
            }
            else if (s.ReminderSentAt is null && now >= due.AddHours(-(double)(s.SlaHours * (1 - reminderFraction))))
            {
                var before = audit.Snapshot(s);
                s.ReminderSentAt = now;
                audit.Changed("approval.sla_reminder", s, before);
                await notifier.NotifyUsersAsync(await EligibleUserIdsAsync(s), "approval.reminder", $"Reminder: {s.SubjectNumber}",
                    $"{s.SubjectNumber} is due for approval by {due:u}.", $"/approvals/{s.Id}");
                touched++;
            }
        }
        return touched;
    }
}
