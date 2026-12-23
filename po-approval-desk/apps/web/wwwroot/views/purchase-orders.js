import { api } from '../lib/api.js';
import { html, render } from '../lib/html.js';
import { hasRole } from '../lib/session.js';
import { badge, money, day, dt, label, dateInputToIso } from '../lib/fmt.js';
import { vendors as loadVendors } from '../lib/lookups.js';
import { bind, field, pageHeader, card, table, toast, run } from '../lib/ui.js';

export const PO_STATUSES = ['issued', 'acknowledged', 'partially_received', 'fully_received', 'closed', 'cancelled'];

export default async function purchaseOrders(ctx) {
  if (ctx.path === '/purchase-orders/new') return issuePo(ctx);
  const { root, query, setTitle } = ctx;
  setTitle('Purchase orders');
  const f = { status: query.status || '', q: '' };
  render(root, html`${pageHeader('Purchase orders', {
    subtitle: hasRole('vendor_user') ? 'Orders issued to your company.' : 'Issued purchase orders and their fulfilment.',
    actions: hasRole('procurement_officer') ? html`<a class="btn btn-primary" href="#/purchase-orders/new">Issue PO</a>` : '' })}
    <div class="toolbar">${field({ label: 'Status', name: 'status', type: 'select', value: f.status, 'data-change': 'status', options: [{ value: '', label: 'All statuses' }, ...PO_STATUSES.map((s) => ({ value: s, label: label(s) }))] })}
      ${field({ label: 'Search', name: 'q', type: 'search', placeholder: 'PO, vendor, requisition…', 'data-input': 'q' })}</div><div id="list"></div>`);
  let rows = [];
  const draw = () => {
    const q = f.q.toLowerCase();
    const shown = rows.filter((p) => !q || [p.number, p.vendorName, p.prNumber].some((x) => x.toLowerCase().includes(q)));
    render(root.querySelector('#list'), card('', table([
      { h: 'PO', cell: (p) => html`<a href="#/purchase-orders/${p.id}"><strong>${p.number}</strong></a> <span class="muted">v${p.currentVersion}</span>` },
      { h: 'Vendor', cell: (p) => p.vendorName }, { h: 'Requisition', cell: (p) => p.prNumber },
      { h: 'Status', cell: (p) => html`${badge(p.status)}${p.needsAcknowledgement ? html` <span class="badge badge-warn">needs ack</span>` : ''}${p.pendingChangeOrder ? html` <span class="badge badge-info">change order</span>` : ''}` },
      { h: 'Total', num: true, cell: (p) => money(p.total, p.currency) }, { h: 'Delivery', cell: (p) => day(p.deliveryDate) }, { h: 'Issued', cell: (p) => dt(p.issuedAt) },
    ], shown, { empty: 'No purchase orders found.' })));
  };
  const load = async () => { rows = await api.get('/purchase-orders', { status: f.status }); draw(); };
  bind(root, { change: { status: (el) => { f.status = el.value; return load(); } }, input: { q: (el) => { f.q = el.value; draw(); } } });
  await load();
}

async function issuePo({ root, query, go, setTitle }) {
  setTitle('Issue purchase order');
  const [prs, vendorList, rfqList] = await Promise.all([api.get('/requisitions', { status: 'approved', limit: 200 }), loadVendors(), api.get('/rfqs')]);
  const approvedVendors = vendorList.filter((v) => v.status === 'approved');
  const awarded = (prId) => rfqList.find((r) => r.prId === prId && r.status === 'awarded' && r.awardedQuoteId);
  const activeRfq = (prId) => rfqList.find((r) => r.prId === prId && ['open', 'closed'].includes(r.status));

  render(root, html`${pageHeader('Issue purchase order', { back: { href: '/purchase-orders', label: 'Purchase orders' }, subtitle: 'From an approved requisition (direct buy) or from the awarded quote of its RFQ.' })}
    <form data-submit="create">${card('', html`<div class="form-grid">
      ${field({ label: 'Approved requisition', name: 'prId', type: 'select', required: true, value: query.prId, wide: true, 'data-change': 'pr',
        options: prs.length ? [{ value: '', label: 'Select…' }, ...prs.map((p) => ({ value: p.id, label: `${p.number} — ${p.title} (${money(p.totalAmount, p.currency)})` }))] : [{ value: '', label: 'No approved requisitions' }] })}
      <div id="source" class="field-wide"></div>
      ${field({ label: 'Payment terms', name: 'paymentTerms', placeholder: 'e.g. Net 30' })}
      ${field({ label: 'Delivery date', name: 'deliveryDate', type: 'date' })}</div>`)}
      <div class="form-actions"><button class="btn btn-primary" type="submit">Issue PO</button><a class="btn" href="#/purchase-orders">Cancel</a></div></form>`);

  const source = root.querySelector('#source');
  function drawSource() {
    const prId = root.querySelector('[name=prId]').value;
    const aw = prId && awarded(prId);
    if (!prId) render(source, html`<p class="muted">Select a requisition to continue.</p>`);
    else if (aw) render(source, html`<div class="alert alert-info">RFQ <a href="#/rfqs/${aw.id}">${aw.number}</a> is awarded — the PO will be issued to the winning vendor using the awarded quote.</div>`);
    else render(source, html`${activeRfq(prId) ? html`<div class="alert alert-warn">An RFQ is in progress for this requisition (<a href="#/rfqs/${activeRfq(prId).id}">${activeRfq(prId).number}</a>). Wait for the award, then issue the PO from the awarded quote.</div>` : ''}
      ${field({ label: 'Vendor (approved)', name: 'vendorId', type: 'select', required: true, options: [{ value: '', label: 'Select…' }, ...approvedVendors.map((v) => ({ value: v.id, label: v.name }))] })}`);
  }
  drawSource();

  bind(root, {
    change: { pr: drawSource },
    submit: {
      create: (f) => run(f, async () => {
        const aw = awarded(f.prId.value);
        const po = await api.post('/purchase-orders', {
          prId: f.prId.value, vendorId: aw ? null : f.vendorId?.value || null, quoteId: aw ? aw.awardedQuoteId : null,
          paymentTerms: f.paymentTerms.value.trim() || null, deliveryDate: dateInputToIso(f.deliveryDate.value),
        });
        toast(`${po.number} issued to ${po.vendorName}.`, 'success');
        go(`/purchase-orders/${po.id}`);
      }),
    },
  });
}
