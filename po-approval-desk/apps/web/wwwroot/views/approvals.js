import { api } from '../lib/api.js';
import { html, render } from '../lib/html.js';
import { badge, money, roleName, dueInfo } from '../lib/fmt.js';
import { decide, decisionButtons } from '../lib/approval.js';
import { bind, pageHeader, card, table } from '../lib/ui.js';

export default async function approvals({ root, setTitle, reload }) {
  setTitle('Approval inbox');
  const steps = await api.get('/approvals/inbox');
  // Change-order steps reference the change order id; find the owning PO via the PO list.
  const poByCo = new Map();
  if (steps.some((s) => s.subjectType === 'change_order')) {
    for (const po of await api.get('/purchase-orders').catch(() => [])) if (po.pendingChangeOrder) poByCo.set(po.pendingChangeOrder.id, po);
  }

  const subject = (s) => {
    if (s.subjectType === 'requisition') return html`<a href="#/requisitions/${s.subjectId}"><strong>${s.subjectNumber}</strong></a>`;
    const po = poByCo.get(s.subjectId);
    return po ? html`<a href="#/purchase-orders/${po.id}"><strong>${s.subjectNumber}</strong></a><div class="muted">PO ${po.number} · ${po.vendorName}</div>` : html`<strong>${s.subjectNumber}</strong>`;
  };
  const detail = (s) => {
    const co = poByCo.get(s.subjectId)?.pendingChangeOrder;
    return co ? html`<div class="muted">${co.reason}</div><div>Δ ${money(co.deltaBase)} NPR</div>` : '';
  };

  render(root, html`${pageHeader('Approval inbox', { subtitle: 'Steps waiting for your decision (including delegated ones).' })}
    ${card('', table([
      { h: 'Subject', cell: (s) => html`${badge(s.subjectType)} ${subject(s)}${detail(s)}`, cls: 'wrap' },
      { h: 'Role / stage', cell: (s) => html`${roleName(s.approverRole)}<div class="muted">Stage ${s.stage} · round ${s.round}</div>` },
      { h: 'Amount (NPR)', num: true, cell: (s) => money(s.amountBase) },
      { h: 'Due', cell: (s) => html`${dueInfo(s.dueAt)}${s.escalationLevel ? html`<div class="text-warn">Escalated L${s.escalationLevel}${s.escalatedToRole ? ` → ${roleName(s.escalatedToRole)}` : ''}</div>` : ''}` },
      { h: 'Delegation', cell: (s) => (s.onBehalfOf ? badge('delegated') : '') },
      { h: 'Decision', cell: (s) => decisionButtons(s) },
    ], steps, { empty: 'Your inbox is empty — nothing to approve.' }))}`);

  bind(root, {
    click: {
      decide: async (el) => {
        const step = steps.find((s) => s.id === el.dataset.step);
        if (await decide(step, el.dataset.action)) { window.dispatchEvent(new Event('podesk:notifications')); reload(); }
      },
    },
  });
}
