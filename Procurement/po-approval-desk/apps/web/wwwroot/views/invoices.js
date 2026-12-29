import { api } from '../lib/api.js';
import { html, render } from '../lib/html.js';
import { hasRole, isMe } from '../lib/session.js';
import { badge, money, day, dt, label } from '../lib/fmt.js';
import { rematch, resolveInvoice } from '../lib/invoice-actions.js';
import { bind, field, pageHeader, card, table } from '../lib/ui.js';

export const INVOICE_STATUSES = ['submitted', 'matched', 'exception', 'ready_to_pay', 'paid', 'rejected'];
const GOOD = ['procurement_officer', 'finance_approver', 'auditor', 'admin'];

export const discrepancyList = (inv) => (inv.discrepancies.length ? html`<ul class="plain">${inv.discrepancies.map((d) => html`<li><span class="badge badge-bad">${label(d.type)}</span> ${d.message}${d.expected || d.actual ? html` <span class="muted">(expected ${d.expected ?? '—'}, actual ${d.actual ?? '—'})</span>` : ''}</li>`)}</ul>` : html`<span class="muted">None</span>`);

export default async function invoices({ root, path, query, setTitle, reload }) {
  const queue = path === '/invoices/queue';
  setTitle(queue ? 'Discrepancy queue' : 'Invoices');
  const f = { status: query.status || '', q: '' };
  const canCreate = hasRole('vendor_user', 'procurement_officer');
  const canResolve = hasRole('procurement_officer', 'finance_approver');

  render(root, html`${pageHeader(queue ? 'Invoice discrepancy queue' : 'Invoices', {
    subtitle: queue ? 'Invoices that failed three-way matching and need a decision: rematch, override, or reject.' : 'Vendor invoices and their match / payment status.',
    actions: html`${canCreate && !queue ? html`<a class="btn btn-primary" href="#/invoices/new">New invoice</a>` : ''}
      ${queue ? html`<a class="btn" href="#/invoices">All invoices</a>` : hasRole(...GOOD) ? html`<a class="btn" href="#/invoices/queue">Discrepancy queue</a>` : ''}` })}
    ${queue ? '' : html`<div class="toolbar">${field({ label: 'Status', name: 'status', type: 'select', value: f.status, 'data-change': 'status', options: [{ value: '', label: 'All statuses' }, ...INVOICE_STATUSES.map((s) => ({ value: s, label: label(s) }))] })}
      ${field({ label: 'Search', name: 'q', type: 'search', placeholder: 'Invoice, vendor, PO…', 'data-input': 'q' })}
      ${query.poId ? html`<a class="btn btn-sm" href="#/invoices">Clear PO filter ✕</a>` : ''}</div>`}
    <div id="list"></div>`);

  let rows = [];
  const draw = () => {
    const q = f.q.toLowerCase();
    const shown = rows.filter((i) => !q || [i.number, i.vendorInvoiceNo, i.vendorName, i.poNumber].some((x) => x.toLowerCase().includes(q)));
    const cols = [
      { h: 'Invoice', cell: (i) => html`<a href="#/invoices/${i.id}"><strong>${i.number}</strong></a><div class="muted">${i.vendorInvoiceNo}</div>` },
      { h: 'Vendor', cell: (i) => i.vendorName }, { h: 'PO', cell: (i) => html`<a href="#/purchase-orders/${i.poId}">${i.poNumber}</a>` },
      { h: 'Total', num: true, cell: (i) => money(i.total, i.currency) }, { h: 'Invoice date', cell: (i) => day(i.invoiceDate) },
      { h: 'Status', cell: (i) => badge(i.status) }, { h: 'Submitted', cell: (i) => dt(i.submittedAt) },
    ];
    if (queue) {
      cols.splice(5, 1, { h: 'Discrepancies', cls: 'wrap', cell: discrepancyList });
      cols.push({ h: 'Actions', cell: (i) => (canResolve ? html`<div class="btn-row"><button type="button" class="btn btn-sm" data-act="rematch" data-id="${i.id}">Rematch</button>
        ${isMe(i.submittedBy) ? html`<span class="muted">You submitted this</span>` : html`<button type="button" class="btn btn-sm btn-primary" data-act="resolve" data-res="override" data-id="${i.id}">Override</button>
        <button type="button" class="btn btn-sm btn-danger" data-act="resolve" data-res="reject" data-id="${i.id}">Reject</button>`}</div>` : '') });
    }
    render(root.querySelector('#list'), card('', table(cols, shown, { empty: queue ? 'No invoices are waiting in the discrepancy queue.' : 'No invoices found.' })));
  };
  const load = async () => {
    rows = queue ? await api.get('/invoices/discrepancy-queue') : await api.get('/invoices', { status: f.status, poId: query.poId });
    draw();
  };

  bind(root, {
    change: { status: (el) => { f.status = el.value; return load(); } },
    input: { q: (el) => { f.q = el.value; draw(); } },
    click: {
      rematch: async (el) => { await rematch(el.dataset.id); reload(); },
      resolve: async (el) => { if (await resolveInvoice(el.dataset.id, el.dataset.res)) reload(); },
    },
  });
  await load();
}
