import { api, openBlob } from '../lib/api.js';
import { html, render } from '../lib/html.js';
import { hasRole, isMe } from '../lib/session.js';
import { badge, money, num, day, dt, pct } from '../lib/fmt.js';
import { userNames } from '../lib/lookups.js';
import { decide, decisionButtons } from '../lib/approval.js';
import { bind, field, pageHeader, card, kv, table, toast, askText, dialog, jsonView, empty } from '../lib/ui.js';

export default async function poDetail({ root, params, setTitle, reload }) {
  const id = params.id;
  const vendor = hasRole('vendor_user');
  const proc = hasRole('procurement_officer');
  const [po, versions, receipts, orders, names, inbox] = await Promise.all([
    api.get(`/purchase-orders/${id}`), api.get(`/purchase-orders/${id}/versions`), api.get(`/purchase-orders/${id}/receipts`),
    api.get(`/purchase-orders/${id}/change-orders`), userNames(), vendor ? [] : api.get('/approvals/inbox').catch(() => []),
  ]);
  setTitle(po.number);
  const open = ['issued', 'acknowledged', 'partially_received'].includes(po.status);
  const co = po.pendingChangeOrder;
  const myCoSteps = co ? inbox.filter((s) => s.subjectId === co.id) : [];
  const openLines = po.lines.filter((l) => l.openBalance > 0);

  const actions = html`
    ${vendor && po.needsAcknowledgement ? html`<button type="button" class="btn btn-primary" data-act="ack">${po.acknowledgedVersion > 0 ? `Re-acknowledge v${po.currentVersion}` : 'Acknowledge PO'}</button>` : ''}
    <button type="button" class="btn" data-act="pdf">PDF</button><button type="button" class="btn" data-act="print">Print view</button>
    ${proc && open && !co ? html`<button type="button" class="btn" data-act="change-order">Change order</button>` : ''}
    ${hasRole('requester', 'procurement_officer') && ['acknowledged', 'partially_received'].includes(po.status) ? html`<button type="button" class="btn btn-primary" data-act="grn">Record goods receipt</button>` : ''}
    ${(vendor || proc) && ['acknowledged', 'partially_received', 'fully_received', 'closed'].includes(po.status) ? html`<a class="btn" href="#/invoices/new?poId=${po.id}">New invoice</a>` : ''}
    <a class="btn" href="#/invoices?poId=${po.id}">Invoices</a>
    ${proc && ['partially_received', 'acknowledged'].includes(po.status) && openLines.length ? html`<button type="button" class="btn" data-act="backorder">Cancel backorder</button>` : ''}
    ${proc && ['partially_received', 'fully_received'].includes(po.status) ? html`<button type="button" class="btn" data-act="close">Close PO</button>` : ''}
    ${proc && ['issued', 'acknowledged'].includes(po.status) ? html`<button type="button" class="btn btn-danger" data-act="cancel">Cancel PO</button>` : ''}`;

  const sum = (k) => po.lines.reduce((a, l) => a + l[k], 0);
  render(root, html`${pageHeader(html`${po.number} ${badge(po.status)}`, { back: { href: '/purchase-orders', label: 'Purchase orders' }, actions,
    subtitle: html`Version ${po.currentVersion} · acknowledged v${po.acknowledgedVersion || '—'}` })}
    ${po.needsAcknowledgement ? html`<div class="alert alert-warn" role="status">${vendor ? 'This PO version needs your acknowledgement.' : `Waiting for the vendor to ${po.acknowledgedVersion ? 're-' : ''}acknowledge version ${po.currentVersion}.`}</div>` : ''}
    ${co ? card(`Pending change order ${co.number}`, html`${kv([['From → to version', `v${co.fromVersion} → v${co.toVersion}`], ['Reason', co.reason], ['Subtotal (NPR)', `${money(co.oldSubtotalBase)} → ${money(co.newSubtotalBase)}`],
      ['Delta (NPR)', money(co.deltaBase)], ['Approval', co.requiresApproval ? 'Required (see approval inbox)' : 'Not required'], ['Requested', dt(co.createdAt)]])}
      ${table([{ h: 'Line', cell: (l) => po.lines.find((x) => x.id === l.poLineId)?.lineNo ?? '?' }, { h: 'New qty', num: true, cell: (l) => num(l.quantity) }, { h: 'New unit price', num: true, cell: (l) => money(l.unitPrice) }], co.lines)}
      ${myCoSteps.map((s) => html`<h3>Your decision</h3>${decisionButtons(s)}`)}
      ${!myCoSteps.length && hasRole('dept_approver', 'finance_approver', 'procurement_officer', 'it_reviewer', 'admin') && co.requiresApproval ? html`<p><a href="#/approvals">Open approval inbox</a></p>` : ''}
      ${proc && isMe(co.requestedBy) ? html`<button type="button" class="btn btn-sm btn-danger" data-act="co-cancel" data-id="${co.id}">Cancel change order</button>` : ''}`) : ''}
    ${card('Summary', kv([
      ['Vendor', vendor ? po.vendorName : html`<a href="#/vendors/${po.vendorId}">${po.vendorName}</a>`], ['Requisition', vendor ? po.prNumber : html`<a href="#/requisitions/${po.prId}">${po.prNumber}</a>`],
      ['Currency', po.currency], ['FX rate', num(po.fxRate, 6)],
      ['Subtotal', money(po.subtotal, po.currency)], ['Tax', money(po.taxTotal, po.currency)], ['Total', money(po.total, po.currency)],
      ['Subtotal (NPR)', money(po.subtotalBase)], ['Committed (NPR)', money(po.committedBase)],
      ['Payment terms', po.paymentTerms], ['Delivery date', day(po.deliveryDate)], ['Warranty', `${po.warrantyMonths} months`],
      ['Issued', dt(po.issuedAt)], ['Acknowledged', dt(po.acknowledgedAt)], ['Record version', po.version],
    ]))}
    ${card('Lines', html`<div class="table-wrap"><table><thead><tr><th>#</th><th>Item</th><th>UoM</th><th class="num">Ordered</th><th class="num">Unit price</th><th class="num">Tax %</th><th class="num">Line total</th>
      <th class="num">Received</th><th class="num">Rejected</th><th class="num">Cancelled</th><th class="num">Invoiced</th><th class="num">Open balance</th></tr></thead><tbody>
      ${po.lines.map((l) => html`<tr><td>${l.lineNo}</td><td class="wrap"><strong>${l.sku}</strong> ${l.description}</td><td>${l.uom}</td><td class="num">${num(l.quantity)}</td><td class="num">${money(l.unitPrice)}</td><td class="num">${pct(l.taxRatePct)}</td><td class="num">${money(l.lineTotal)}</td>
        <td class="num">${num(l.receivedQty)}</td><td class="num">${num(l.rejectedQty)}</td><td class="num">${num(l.cancelledQty)}</td><td class="num">${num(l.invoicedQty)}</td><td class="num"><strong>${num(l.openBalance)}</strong></td></tr>`)}</tbody>
      <tfoot><tr><td colspan="3">Totals</td><td class="num">${num(sum('quantity'))}</td><td></td><td></td><td class="num">${money(sum('lineTotal'))}</td><td class="num">${num(sum('receivedQty'))}</td><td class="num">${num(sum('rejectedQty'))}</td><td class="num">${num(sum('cancelledQty'))}</td><td class="num">${num(sum('invoicedQty'))}</td><td class="num">${num(sum('openBalance'))}</td></tr></tfoot></table></div>`)}
    ${card('Goods receipts', receipts.length ? receipts.map((r) => html`<div class="card" style="margin-bottom:.6rem"><strong>${r.number}</strong> · ${dt(r.receivedAt)} · by ${names.get(r.receivedBy) || '—'}
      ${r.deliveryNote ? html`<div class="muted">Delivery note: ${r.deliveryNote}</div>` : ''}${r.notes ? html`<div class="muted">${r.notes}</div>` : ''}
      ${table([{ h: 'Line', cell: (l) => `${l.lineNo} · ${l.description}` }, { h: 'Accepted', num: true, cell: (l) => num(l.quantityAccepted) }, { h: 'Rejected', num: true, cell: (l) => num(l.quantityRejected) }, { h: 'Reason', cell: (l) => l.rejectReason || '' }], r.lines)}</div>`) : empty('No goods received yet.'))}
    ${card('Change orders', table([
      { h: 'Number', cell: (c) => c.number }, { h: 'Versions', cell: (c) => `v${c.fromVersion} → v${c.toVersion}` }, { h: 'Reason', cell: (c) => c.reason, cls: 'wrap' },
      { h: 'Delta (NPR)', num: true, cell: (c) => money(c.deltaBase) }, { h: 'Status', cell: (c) => badge(c.status) }, { h: 'Requested', cell: (c) => dt(c.createdAt) },
    ], orders, { empty: 'No change orders.' }))}
    ${card('Versions', versions.length ? versions.map((v) => html`<details><summary><strong>Version ${v.versionNo}</strong> · ${dt(v.createdAt)} · ${v.reason} · ${names.get(v.changedBy) || ''}</summary>${jsonView(v.snapshotJson, 'Snapshot')}</details>`) : empty('No versions.'))}`);

  const reloadAll = () => { window.dispatchEvent(new Event('podesk:notifications')); reload(); };

  bind(root, {
    click: {
      ack: async () => { await api.post(`/purchase-orders/${id}/acknowledge`); toast('PO acknowledged.', 'success'); reload(); },
      pdf: async () => { openBlob((await api.blob(`/purchase-orders/${id}/pdf`)).blob); },
      print: async () => { const { blob } = await api.blob(`/purchase-orders/${id}/print`); openBlob(new Blob([blob], { type: 'text/html' }), { print: true }); },
      decide: async (el) => {
        const step = myCoSteps.find((s) => s.id === el.dataset.step);
        if (await decide(step, el.dataset.action)) reloadAll();
      },
      'co-cancel': async (el) => { await api.post(`/purchase-orders/change-orders/${el.dataset.id}/cancel`); toast('Change order cancelled.', 'success'); reload(); },
      cancel: async () => {
        const reason = await askText({ title: `Cancel ${po.number}`, label: 'Reason (required)', required: true, minLength: 3, submit: 'Cancel PO', danger: true, message: 'The committed budget is released and the vendor is notified.' });
        if (reason === undefined) return;
        await api.post(`/purchase-orders/${id}/cancel`, { comment: reason });
        toast('PO cancelled.', 'success');
        reload();
      },
      close: async () => {
        const reason = await askText({ title: `Close ${po.number}`, label: 'Comment (optional)', submit: 'Close PO', message: 'Open balances are released. Invoice exceptions must be resolved first.' });
        if (reason === undefined) return;
        await api.post(`/purchase-orders/${id}/close`, { comment: reason || null });
        toast('PO closed.', 'success');
        reload();
      },
      'change-order': async () => {
        const ok = await dialog({
          title: `Change order for ${po.number}`, submit: 'Request change', wide: true,
          body: html`<p>Edit quantities or prices. Changes above the tolerance need approval and a new vendor acknowledgement.</p>
            <div class="table-wrap"><table class="lines"><thead><tr><th>#</th><th>Item</th><th class="num">Received+cancelled</th><th class="num">Quantity</th><th class="num">Unit price</th></tr></thead><tbody>
            ${po.lines.map((l) => html`<tr data-line="${l.id}"><td>${l.lineNo}</td><td>${l.description}</td><td class="num">${num(l.receivedQty + l.cancelledQty)}</td>
              <td class="w-num"><input aria-label="Quantity line ${l.lineNo}" name="qty" type="number" min="0" step="any" required value="${l.quantity}"></td>
              <td class="w-num"><input aria-label="Unit price line ${l.lineNo}" name="price" type="number" min="0.01" step="any" required value="${l.unitPrice}"></td></tr>`)}</tbody></table></div>
            ${field({ label: 'Reason (min 5 characters)', name: 'reason', type: 'textarea', required: true, minlength: 5, rows: 2 })}`,
          onSubmit: (f) => api.post(`/purchase-orders/${id}/change-orders`, {
            reason: f.reason.value.trim(),
            lines: [...f.querySelectorAll('tr[data-line]')].map((tr) => ({ poLineId: tr.dataset.line, quantity: parseFloat(tr.querySelector('[name=qty]').value), unitPrice: parseFloat(tr.querySelector('[name=price]').value) })),
          }),
        });
        if (ok) { toast('Change order requested.', 'success'); reloadAll(); }
      },
      grn: async () => {
        if (!openLines.length) { toast('Nothing is left to receive on this PO.', 'info'); return; }
        const ok = await dialog({
          title: `Goods receipt for ${po.number}`, submit: 'Record receipt', wide: true,
          body: html`<p>Record what arrived. Partial shipments are fine — enter 0 or leave blank for lines not delivered.</p>
            <div class="table-wrap"><table class="lines"><thead><tr><th>#</th><th>Item</th><th class="num">Open</th><th class="num">Accepted</th><th class="num">Rejected</th><th>Reject reason</th></tr></thead><tbody>
            ${openLines.map((l) => html`<tr data-line="${l.id}"><td>${l.lineNo}</td><td>${l.description}</td><td class="num">${num(l.openBalance)}</td>
              <td class="w-num"><input aria-label="Accepted quantity line ${l.lineNo}" name="acc" type="number" min="0" step="any" value="0"></td>
              <td class="w-num"><input aria-label="Rejected quantity line ${l.lineNo}" name="rej" type="number" min="0" step="any" value="0"></td>
              <td><input aria-label="Reject reason line ${l.lineNo}" name="why" placeholder="Required if rejected"></td></tr>`)}</tbody></table></div>
            <div class="form-grid">${field({ label: 'Delivery note no.', name: 'deliveryNote' })}${field({ label: 'Notes', name: 'notes' })}</div>`,
          onSubmit: (f) => {
            const lines = [...f.querySelectorAll('tr[data-line]')].map((tr) => ({
              poLineId: tr.dataset.line, quantityAccepted: parseFloat(tr.querySelector('[name=acc]').value) || 0,
              quantityRejected: parseFloat(tr.querySelector('[name=rej]').value) || 0, rejectReason: tr.querySelector('[name=why]').value.trim() || null,
            })).filter((l) => l.quantityAccepted > 0 || l.quantityRejected > 0);
            if (!lines.length) throw new Error('Enter an accepted or rejected quantity for at least one line.');
            if (lines.some((l) => l.quantityRejected > 0 && !l.rejectReason)) throw new Error('A reason is required for rejected quantities.');
            return api.post(`/purchase-orders/${id}/receipts`, { lines, deliveryNote: f.deliveryNote.value.trim() || null, notes: f.notes.value.trim() || null });
          },
        });
        if (ok) { toast('Goods receipt recorded.', 'success'); reloadAll(); }
      },
      backorder: async () => {
        const ok = await dialog({
          title: 'Cancel backorder', submit: 'Cancel backorder', danger: true,
          body: html`<p>Stops waiting for the remaining quantity of a line and releases its budget.</p>
            ${field({ label: 'Line', name: 'poLineId', type: 'select', required: true, options: openLines.map((l) => ({ value: l.id, label: `#${l.lineNo} ${l.description} (open ${num(l.openBalance)})` })) })}
            ${field({ label: 'Quantity', name: 'quantity', type: 'number', min: '0.001', step: 'any', help: 'Leave blank to cancel the whole open balance' })}
            ${field({ label: 'Reason (min 5 characters)', name: 'reason', type: 'textarea', required: true, minlength: 5, rows: 2 })}`,
          onSubmit: (f) => api.post(`/purchase-orders/${id}/cancel-backorder`, { poLineId: f.poLineId.value, quantity: f.quantity.value ? parseFloat(f.quantity.value) : null, reason: f.reason.value.trim() }),
        });
        if (ok) { toast('Backorder cancelled.', 'success'); reload(); }
      },
    },
  });
}
