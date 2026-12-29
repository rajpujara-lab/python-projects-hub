import { api } from './api.js';
import { html } from './html.js';
import { askText, toast } from './ui.js';

const ACTIONS = {
  approve: { title: 'Approve', required: false, submit: 'Approve', toast: 'Approved.' },
  reject: { title: 'Reject', required: true, submit: 'Reject', danger: true, toast: 'Rejected.' },
  'request-changes': { title: 'Request changes', required: true, submit: 'Request changes', toast: 'Changes requested.' },
};

// Prompts for a comment and records the decision. Resolves to the updated step or undefined if cancelled.
export async function decide(step, action) {
  const a = ACTIONS[action];
  const comment = await askText({
    title: `${a.title} ${step.subjectNumber}`, label: a.required ? 'Comment (required)' : 'Comment (optional)',
    required: a.required, submit: a.submit, danger: a.danger,
    message: `${step.approverRole.replace(/_/g, ' ')} · stage ${step.stage}`,
  });
  if (comment === undefined) return undefined;
  const updated = await api.post(`/approvals/steps/${step.id}/${action}`, { comment: comment || null });
  toast(a.toast, 'success');
  return updated;
}

export const decisionButtons = (step) => html`<div class="btn-row">
  <button type="button" class="btn btn-sm btn-primary" data-act="decide" data-step="${step.id}" data-action="approve">Approve</button>
  <button type="button" class="btn btn-sm" data-act="decide" data-step="${step.id}" data-action="request-changes">Request changes</button>
  <button type="button" class="btn btn-sm btn-danger" data-act="decide" data-step="${step.id}" data-action="reject">Reject</button></div>`;
