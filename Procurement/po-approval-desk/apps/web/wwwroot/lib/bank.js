import { api } from './api.js';
import { html } from './html.js';
import { hasRole, isMe } from './session.js';
import { badge, dt } from './fmt.js';
import { askText, table, toast } from './ui.js';

const canReview = (c) => c.status === 'pending' && hasRole('finance_approver', 'procurement_officer')
  && !isMe(c.requestedBy) && !isMe(c.firstApprovedBy);

export function bankChangeTable(changes, { showVendor = false } = {}) {
  return table([
    ...(showVendor ? [{ h: 'Vendor', cell: (c) => html`<a href="#/vendors/${c.vendorId}">${c.vendorName}</a>` }] : []),
    { h: 'New bank', cell: (c) => html`${c.newBankName}<div class="muted">${c.newBankAccountName} · ${c.newBankAccountNumber}</div>`, cls: 'wrap' },
    { h: 'Reason', cell: (c) => c.reason, cls: 'wrap' },
    { h: 'Status', cell: (c) => html`${badge(c.status)}${c.status === 'pending' ? html`<div class="muted">${[c.firstApprovedBy, c.secondApprovedBy].filter(Boolean).length}/2 approvals</div>` : ''}` },
    { h: 'Requested', cell: (c) => dt(c.createdAt) },
    { h: '', cell: (c) => (canReview(c)
      ? html`<div class="btn-row"><button type="button" class="btn btn-sm btn-primary" data-act="bank-review" data-id="${c.id}" data-approve="1">Approve</button>
        <button type="button" class="btn btn-sm btn-danger" data-act="bank-review" data-id="${c.id}" data-approve="0">Reject</button></div>`
      : (c.status === 'pending' ? html`<span class="muted">Needs a different approver</span>` : '')) },
  ], changes, { empty: 'No bank-change requests.' });
}

// Resolves true when the review was recorded.
export async function reviewBankChange(id, approve) {
  const comment = await askText({
    title: approve ? 'Approve bank change' : 'Reject bank change', label: 'Comment (optional)', submit: approve ? 'Approve' : 'Reject', danger: !approve,
    message: approve ? 'Bank details change only after two different approvers approve.' : undefined,
  });
  if (comment === undefined) return false;
  const res = await api.post(`/bank-changes/${id}/${approve ? 'approve' : 'reject'}`, { comment: comment || null });
  toast(approve ? (res.status === 'approved' ? 'Second approval recorded — bank details updated.' : 'First approval recorded; a second approver is needed.') : 'Bank change rejected.', 'success');
  return true;
}
