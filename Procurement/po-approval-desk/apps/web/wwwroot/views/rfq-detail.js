import { api } from '../lib/api.js';
import { html, render } from '../lib/html.js';
import { hasRole } from '../lib/session.js';
import { badge, money, num, dt, label } from '../lib/fmt.js';
import { vendors as loadVendors } from '../lib/lookups.js';
import { bind, field, pageHeader, card, kv, table, toast, askText, run, dialog, empty } from '../lib/ui.js';

export default async function rfqDetail({ root, params, setTitle, reload }) {
  const rfq = await api.get(`/rfqs/${params.id}`);
  setTitle(rfq.number);
  return hasRole('vendor_user') ? vendorView({ root, rfq, reload }) : staffView({ root, rfq, reload });
}

const best = (flag) => (flag ? 'best' : '');

async function staffView({ root, rfq, reload }) {
  const proc = hasRole('procurement_officer');
  const vendorList = await loadVendors().catch(() => []);
  const names = new Map(vendorList.map((v) => [v.id, v.name]));
  const cmp = rfq.sealed || rfq.status === 'cancelled' ? null : await api.get(`/rfqs/${rfq.id}/comparison`).catch(() => null);
  const quotes = cmp?.quotes ?? [];
  const canAward = proc && rfq.status === 'closed';

  const actions = html`
    ${proc && ['open', 'closed'].includes(rfq.status) ? html`<button type="button" class="btn btn-danger" data-act="cancel">Cancel RFQ</button>` : ''}
    ${proc && rfq.status === 'awarded' ? html`<a class="btn btn-primary" href="#/purchase-orders/new?prId=${rfq.prId}&quoteId=${rfq.awardedQuoteId}">Issue PO from awarded quote</a>` : ''}`;

  render(root, html`${pageHeader(html`${rfq.number} ${badge(rfq.status)}`, { back: { href: '/rfqs', label: 'RFQs' }, actions,
    subtitle: html`Requisition <a href="#/requisitions/${rfq.prId}">${rfq.prNumber}</a>` })}
    ${card('Details', kv([
      ['Deadline', dt(rfq.deadline)], ['Currency', rfq.currency], ['Quotes received', rfq.quoteCount], ['Created', dt(rfq.createdAt)],
      ['Invited vendors', html`${rfq.invitedVendorIds.map((id) => html`<span class="chip">${names.get(id) || id.slice(0, 8)}</span>`)}`], ['Notes', rfq.notes],
    ]))}
    ${rfq.sealed ? html`<div class="alert alert-info" role="status"><strong>Bids are sealed.</strong> ${rfq.quoteCount} quote(s) received. Prices stay hidden until the deadline (${dt(rfq.deadline)}) passes; then this page shows the comparison.</div>` : ''}
    ${!rfq.sealed && rfq.status !== 'cancelled' ? card('Quote comparison', html`
      <p class="muted">${cmp?.scoringNote || ''} Highlighted cells: lowest price, fastest delivery, longest warranty.</p>
      ${quotes.length ? html`<div class="table-wrap"><table><thead><tr><th>Vendor</th><th class="num">Subtotal</th><th class="num">Tax</th><th class="num">Total</th><th class="num">Delivery (days)</th><th class="num">Warranty (months)</th><th class="num">Score</th><th>Status</th><th></th></tr></thead>
        <tbody>${quotes.map((q) => html`<tr class="${q.id === rfq.awardedQuoteId ? 'hl-row' : ''}">
          <td style="min-width:200px"><strong>${q.vendorName}</strong><details><summary class="muted">Line prices</summary>${q.lines.map((l) => html`<div>${l.description} — ${num(l.quantity)} × ${money(l.unitPrice)} = ${money(l.lineTotal)}</div>`)}${q.notes ? html`<div class="muted">Note: ${q.notes}</div>` : ''}</details></td>
          <td class="num">${money(q.subtotal)}</td><td class="num">${money(q.taxAmount)} <small class="muted">(${num(q.taxRatePct, 2)}%)</small></td>
          <td class="num ${best(q.lowestPrice)}">${money(q.total, rfq.currency)}${q.lowestPrice ? ' ★' : ''}</td>
          <td class="num ${best(q.fastestDelivery)}">${num(q.deliveryDays)}${q.fastestDelivery ? ' ★' : ''}</td>
          <td class="num ${best(q.longestWarranty)}">${num(q.warrantyMonths)}${q.longestWarranty ? ' ★' : ''}</td>
          <td class="num"><strong>${num(q.score, 2)}</strong></td><td>${badge(q.status)}</td>
          <td>${canAward && q.status === 'submitted' ? html`<button type="button" class="btn btn-sm btn-primary" data-act="award" data-id="${q.id}" data-vendor="${q.vendorName}">Award</button>` : ''}</td></tr>`)}</tbody></table></div>`
        : empty('No quotes were submitted.')}
      ${rfq.status === 'closed' && !proc ? html`<p class="muted">Only procurement officers can award this RFQ.</p>` : ''}`) : ''}`);

  bind(root, {
    click: {
      award: async (el) => {
        const ok = await dialog({
          title: `Award to ${el.dataset.vendor}`, submit: 'Award RFQ',
          body: html`<p>Other quotes are marked as lost and vendors are notified.</p>${field({ label: 'Award reason (min 5 characters)', name: 'reason', type: 'textarea', required: true, minlength: 5, rows: 3 })}`,
          onSubmit: (f) => api.post(`/rfqs/${rfq.id}/award`, { quoteId: el.dataset.id, reason: f.reason.value.trim() }),
        });
        if (ok) { toast('RFQ awarded.', 'success'); reload(); }
      },
      cancel: async () => {
        const reason = await askText({ title: `Cancel ${rfq.number}`, label: 'Reason (optional)', submit: 'Cancel RFQ', danger: true });
        if (reason === undefined) return;
        await api.post(`/rfqs/${rfq.id}/cancel`, { comment: reason || null });
        toast('RFQ cancelled.', 'success');
        reload();
      },
    },
  });
}

async function vendorView({ root, rfq, reload }) {
  const quotes = await api.get(`/rfqs/${rfq.id}/quotes`);
  const mine = quotes[0];
  const open = rfq.status === 'open';
  let rows = mine?.lines?.map((l) => ({ id: l.prLineId, description: l.description, quantity: l.quantity, price: l.unitPrice })) || null;
  if (!rows) {
    const pr = await api.get(`/requisitions/${rfq.prId}`).catch(() => null);
    rows = pr?.lines?.map((l) => ({ id: l.id, description: l.description, quantity: l.quantity, price: '' })) || null;
  }

  const manualRow = (r = {}) => html`<tr class="line"><td><input aria-label="Requisition line ID" name="lineId" required pattern="[0-9a-fA-F\\-]{36}" placeholder="Requisition line ID (GUID)" value="${r.id || ''}"></td>
    <td class="w-num"><input aria-label="Unit price" name="price" type="number" min="0.01" step="any" required value="${r.price ?? ''}"></td></tr>`;

  const form = !open ? html`<p class="muted">${rfq.status === 'cancelled' ? 'This RFQ was cancelled.' : 'The bidding deadline has passed; quotes can no longer be changed.'}</p>` : html`
    <form data-submit="quote" id="quote-form">
      ${rows ? html`<div class="table-wrap"><table class="lines"><thead><tr><th>Item</th><th class="num">Qty</th><th class="num">Your unit price (${rfq.currency})</th></tr></thead><tbody>
        ${rows.map((r) => html`<tr class="line"><td>${r.description}<input type="hidden" name="lineId" value="${r.id}"></td><td class="num">${num(r.quantity)}</td>
          <td class="w-num"><input aria-label="Unit price for ${r.description}" name="price" type="number" min="0.01" step="any" required value="${r.price}"></td></tr>`)}</tbody></table></div>`
        : html`<div class="alert alert-warn">The API does not expose requisition lines to vendors, so enter the requisition line IDs provided by procurement together with your unit prices.</div>
          <div class="table-wrap"><table class="lines"><thead><tr><th>Line ID</th><th class="num">Unit price</th></tr></thead><tbody id="manual">${manualRow()}</tbody></table></div>
          <p><button type="button" class="btn btn-sm" data-act="add-row">+ Add line</button></p>`}
      <div class="form-grid" style="margin-top:.9rem">
        ${field({ label: 'Delivery (days)', name: 'deliveryDays', type: 'number', min: 0, max: 3650, required: true, value: mine?.deliveryDays ?? 14 })}
        ${field({ label: 'Warranty (months)', name: 'warrantyMonths', type: 'number', min: 0, max: 600, required: true, value: mine?.warrantyMonths ?? 12 })}
        ${field({ label: 'Tax rate %', name: 'taxRatePct', type: 'number', min: 0, max: 100, step: 'any', required: true, value: mine?.taxRatePct ?? 13 })}
        ${field({ label: 'Notes', name: 'notes', type: 'textarea', rows: 2, wide: true, value: mine?.notes })}</div>
      <div class="form-actions"><button class="btn btn-primary" type="submit">${mine ? 'Resubmit sealed quote' : 'Submit sealed quote'}</button></div></form>`;

  render(root, html`${pageHeader(html`${rfq.number} ${badge(rfq.status)}`, { back: { href: '/rfqs', label: 'RFQs' }, subtitle: `Quote before ${dt(rfq.deadline)}` })}
    ${card('Your quote', mine ? html`${kv([['Status', badge(mine.status)], ['Submitted', dt(mine.submittedAt)], ['Subtotal', money(mine.subtotal, rfq.currency)], ['Tax', money(mine.taxAmount)], ['Total', money(mine.total, rfq.currency)],
      ['Delivery', `${mine.deliveryDays} days`], ['Warranty', `${mine.warrantyMonths} months`]])}
      ${rfq.status === 'awarded' ? html`<div class="alert alert-${mine.status === 'awarded' ? 'info' : 'warn'}">${mine.status === 'awarded' ? 'Congratulations — this RFQ was awarded to you. A purchase order will follow.' : `This RFQ was ${label(mine.status)}.`}</div>` : ''}`
      : html`<p class="muted">You have not submitted a quote yet. Quotes are sealed: nobody on the buying side can see prices before the deadline, and you can resubmit until then.</p>`)}
    ${open || !mine ? card(open ? (mine ? 'Resubmit quote' : 'Submit quote') : 'Quote', form) : ''}`);

  bind(root, {
    click: { 'add-row': () => { root.querySelector('#manual').insertAdjacentHTML('beforeend', manualRow().s); } },
    submit: {
      quote: (f) => run(f, async () => {
        const ids = [...f.querySelectorAll('[name=lineId]')].map((i) => i.value.trim());
        const prices = [...f.querySelectorAll('[name=price]')].map((i) => parseFloat(i.value));
        await api.post(`/rfqs/${rfq.id}/quotes`, {
          lines: ids.map((prLineId, i) => ({ prLineId, unitPrice: prices[i] })),
          deliveryDays: parseInt(f.deliveryDays.value, 10), warrantyMonths: parseInt(f.warrantyMonths.value, 10),
          taxRatePct: parseFloat(f.taxRatePct.value), notes: f.notes.value.trim() || null,
        });
        toast('Sealed quote submitted.', 'success');
        reload();
      }),
    },
  });
}
