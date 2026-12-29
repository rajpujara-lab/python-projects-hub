import { api } from '../lib/api.js';
import { html, render } from '../lib/html.js';
import { hasRole, isMe } from '../lib/session.js';
import { badge, money, num, pct, day, dt, label } from '../lib/fmt.js';
import { userNames } from '../lib/lookups.js';
import { rematch, resolveInvoice, markReady, releasePayment } from '../lib/invoice-actions.js';
import { bind, pageHeader, card, kv, table } from '../lib/ui.js';

export default async function invoiceDetail({ root, params, setTitle, reload }) {
  const [inv, names] = await Promise.all([api.get(`/invoices/${params.id}`), userNames()]);
  setTitle(inv.number);
  const who = (id) => (id ? names.get(id) || `user ${String(id).slice(0, 8)}` : '—');
  const canResolve = hasRole('procurement_officer', 'finance_approver') && inv.status === 'exception';
  const fin = hasRole('finance_approver');

  const actions = html`
    ${canResolve ? html`<button type="button" class="btn" data-act="rematch">Rematch</button>
      ${isMe(inv.submittedBy) ? '' : html`<button type="button" class="btn btn-primary" data-act="resolve" data-res="override">Override</button><button type="button" class="btn btn-danger" data-act="resolve" data-res="reject">Reject</button>`}` : ''}
    ${fin && inv.status === 'matched' ? html`<button type="button" class="btn btn-primary" data-act="ready">Mark ready to pay</button>` : ''}
    ${fin && inv.status === 'ready_to_pay' ? html`<button type="button" class="btn btn-primary" data-act="pay">Release payment</button>` : ''}
    ${hasRole('procurement_officer', 'finance_approver') && inv.status === 'matched' ? html`<button type="button" class="btn btn-danger" data-act="resolve" data-res="reject">Reject</button>` : ''}`;

  render(root, html`${pageHeader(html`${inv.number} ${badge(inv.status)}`, { back: { href: '/invoices', label: 'Invoices' }, actions, subtitle: `Vendor invoice ${inv.vendorInvoiceNo}` })}
    ${inv.status === 'exception' ? html`<div class="alert alert-bad" role="status"><strong>Three-way match failed.</strong> Review the discrepancies below. Procurement or finance can rematch (after fixing the cause), override with a reason, or reject. ${isMe(inv.submittedBy) ? 'You submitted this invoice, so you cannot resolve it yourself.' : ''}</div>` : ''}
    ${inv.status === 'matched' && fin ? html`<div class="alert alert-info">Four-eyes: the person who prepares payment (marks ready) cannot release it, and cannot have submitted or overridden the invoice.</div>` : ''}
    ${card('Summary', kv([
      ['Vendor', inv.vendorName], ['Purchase order', html`<a href="#/purchase-orders/${inv.poId}">${inv.poNumber}</a>`], ['Invoice date', day(inv.invoiceDate)], ['Due date', day(inv.dueDate)],
      ['Currency', inv.currency], ['Subtotal', money(inv.subtotal, inv.currency)], ['Tax', money(inv.taxTotal, inv.currency)], ['Total', money(inv.total, inv.currency)],
      ['Declared total', inv.declaredTotal == null ? '—' : money(inv.declaredTotal, inv.currency)],
      ['Submitted', `${dt(inv.submittedAt)} by ${who(inv.submittedBy)}`], ['Matched', dt(inv.matchedAt)],
      ['Overridden', inv.overriddenBy ? `${who(inv.overriddenBy)} — ${inv.overrideReason || ''}` : '—'],
      ['Ready to pay', inv.readyToPayBy ? `${dt(inv.readyToPayAt)} by ${who(inv.readyToPayBy)}` : '—'],
      ['Paid', inv.paidBy ? `${dt(inv.paidAt)} by ${who(inv.paidBy)}` : '—'], ['Payment reference', inv.paymentReference],
    ]))}
    ${card(`Discrepancies (${inv.discrepancies.length})`, table([
      { h: 'Type', cell: (d) => html`<span class="badge badge-bad">${label(d.type)}</span>` }, { h: 'Line', cell: (d) => inv.lines.find((l) => l.poLineId === d.poLineId)?.lineNo ?? '—' },
      { h: 'Message', cell: (d) => d.message, cls: 'wrap' }, { h: 'Expected', cell: (d) => d.expected ?? '—' }, { h: 'Actual', cell: (d) => d.actual ?? '—' },
    ], inv.discrepancies, { empty: 'No discrepancies — the invoice matched the PO and receipts.' }))}
    ${card('Lines', table([
      { h: '#', cell: (l) => l.lineNo }, { h: 'Description', cell: (l) => l.description, cls: 'wrap' }, { h: 'Qty', num: true, cell: (l) => num(l.quantity) },
      { h: 'Unit price', num: true, cell: (l) => money(l.unitPrice) }, { h: 'Tax %', num: true, cell: (l) => pct(l.taxRatePct) }, { h: 'Tax', num: true, cell: (l) => money(l.taxAmount) },
      { h: 'Line total', num: true, cell: (l) => money(l.lineTotal) },
    ], inv.lines))}`);

  bind(root, {
    click: {
      rematch: async () => { await rematch(inv.id); reload(); },
      resolve: async (el) => { if (await resolveInvoice(inv.id, el.dataset.res)) reload(); },
      ready: async () => { await markReady(inv.id); reload(); },
      pay: async () => { if (await releasePayment(inv)) reload(); },
    },
  });
}
