import { api } from '../lib/api.js';
import { html, render } from '../lib/html.js';
import { hasRole } from '../lib/session.js';
import { badge, dt, toLocalInput, localInputToIso, money } from '../lib/fmt.js';
import { vendors as loadVendors } from '../lib/lookups.js';
import { bind, field, pageHeader, card, table, toast, run } from '../lib/ui.js';

export default async function rfqs(ctx) {
  if (ctx.path === '/rfqs/new') return newRfq(ctx);
  const { root, setTitle } = ctx;
  setTitle('RFQs');
  const list = await api.get('/rfqs');
  const vendor = hasRole('vendor_user');
  render(root, html`${pageHeader('Requests for quotation', {
    subtitle: vendor ? 'RFQs you have been invited to quote on. Bids are sealed until the deadline.' : 'Sealed-bid sourcing for approved requisitions.',
    actions: hasRole('procurement_officer') ? html`<a class="btn btn-primary" href="#/rfqs/new">New RFQ</a>` : '' })}
    ${card('', table([
      { h: 'RFQ', cell: (r) => html`<a href="#/rfqs/${r.id}"><strong>${r.number}</strong></a>` },
      { h: 'Requisition', cell: (r) => (vendor ? r.prNumber : html`<a href="#/requisitions/${r.prId}">${r.prNumber}</a>`) },
      { h: 'Status', cell: (r) => html`${badge(r.status)}${r.sealed ? html` <span class="badge badge-info">sealed</span>` : ''}` },
      { h: 'Deadline', cell: (r) => dt(r.deadline) },
      { h: 'Invited', num: true, cell: (r) => r.invitedVendorIds.length },
      { h: vendor ? 'Quotes' : 'Quotes received', num: true, cell: (r) => r.quoteCount },
      { h: 'Currency', cell: (r) => r.currency },
    ], list, { empty: 'No RFQs yet.' }))}`);
}

async function newRfq({ root, query, go, setTitle }) {
  setTitle('New RFQ');
  const [prs, allVendors, rfqList] = await Promise.all([api.get('/requisitions', { status: 'approved', limit: 200 }), loadVendors(), api.get('/rfqs')]);
  const taken = new Set(rfqList.filter((r) => r.status !== 'cancelled').map((r) => r.prId));
  const eligible = prs.filter((p) => !taken.has(p.id));
  const approved = allVendors.filter((v) => v.status === 'approved');
  const soon = new Date(Date.now() + 3 * 86400000);
  soon.setMinutes(0, 0, 0);

  render(root, html`${pageHeader('New RFQ', { back: { href: '/rfqs', label: 'RFQs' }, subtitle: 'Invited vendors submit sealed quotes before the deadline; quotes stay hidden from the buying side until then.' })}
    <form data-submit="create">${card('', html`<div class="form-grid">
      ${field({ label: 'Approved requisition', name: 'prId', type: 'select', required: true, value: query.prId, wide: true,
        options: eligible.length ? [{ value: '', label: 'Select…' }, ...eligible.map((p) => ({ value: p.id, label: `${p.number} — ${p.title} (${money(p.totalAmount, p.currency)})` }))] : [{ value: '', label: 'No approved requisitions without an RFQ' }] })}
      ${field({ label: 'Bidding deadline', name: 'deadline', type: 'datetime-local', required: true, value: toLocalInput(soon), help: 'Your local time' })}
      ${field({ label: 'Notes to vendors', name: 'notes', type: 'textarea', rows: 2, wide: true })}
      <fieldset class="field-wide"><legend>Invite vendors (approved only) <span class="req">*</span></legend>
        <div class="check-list">${approved.map((v) => html`<label><input type="checkbox" name="vendorIds" value="${v.id}"> ${v.name}</label>`)}</div></fieldset>
    </div>`)}
    <div class="form-actions"><button class="btn btn-primary" type="submit">Create RFQ</button><a class="btn" href="#/rfqs">Cancel</a></div></form>`);

  bind(root, {
    submit: {
      create: (f) => run(f, async () => {
        const vendorIds = [...f.querySelectorAll('[name=vendorIds]:checked')].map((c) => c.value);
        if (!vendorIds.length) { toast('Select at least one vendor.', 'error'); return; }
        const rfq = await api.post('/rfqs', { prId: f.prId.value, deadline: localInputToIso(f.deadline.value), vendorIds, notes: f.notes.value.trim() || null });
        toast(`${rfq.number} created.`, 'success');
        go(`/rfqs/${rfq.id}`);
      }),
    },
  });
}
