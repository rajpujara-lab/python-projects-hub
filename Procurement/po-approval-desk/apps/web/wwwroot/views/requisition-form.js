import { api } from '../lib/api.js';
import { html, render, raw } from '../lib/html.js';
import { isMe } from '../lib/session.js';
import { money, dateInputToIso, isoToDateInput } from '../lib/fmt.js';
import { meta, costCenters } from '../lib/lookups.js';
import { bind, field, pageHeader, card, toast, toastError, run } from '../lib/ui.js';

export default async function requisitionForm({ root, params, user, go, setTitle }) {
  const editing = !!params.id;
  setTitle(editing ? 'Edit requisition' : 'New requisition');
  const [m, ccAll, catalog, pr] = await Promise.all([
    meta(), costCenters(), api.get('/catalog').catch(() => []), editing ? api.get(`/requisitions/${params.id}`) : null,
  ]);
  if (pr && (!['draft', 'changes_requested'].includes(pr.status) || !isMe(pr.requesterId))) {
    render(root, card('Cannot edit', html`<p>Only the requester can edit a requisition in <em>draft</em> or <em>changes requested</em> status.</p><a href="#/requisitions/${pr.id}">Back to ${pr.number}</a>`));
    return;
  }
  const ccs = user.departmentId ? ccAll.filter((c) => c.departmentId === user.departmentId) : ccAll;
  const items = new Map(catalog.map((c) => [c.id, c]));
  const catOpts = [{ value: '', label: '— free text —' }, ...catalog.map((c) => ({ value: c.id, label: `${c.sku} · ${c.name} · ${c.vendorName} · ${money(c.unitPrice, c.currency)}` }))];

  const line = (l = {}) => html`<tr class="line">
    <td class="w-sel"><select aria-label="Catalog item" data-change="pick">${catOpts.map((o) => html`<option value="${o.value}"${o.value === (l.catalogItemId || '') ? raw(' selected') : ''}>${o.label}</option>`)}</select></td>
    <td class="w-desc"><input aria-label="Description" name="description" required maxlength="300" value="${l.description || ''}"></td>
    <td><select aria-label="Item type" name="itemType"><option value="goods"${l.itemType !== 'service' ? raw(' selected') : ''}>Goods</option><option value="service"${l.itemType === 'service' ? raw(' selected') : ''}>Service</option></select></td>
    <td class="w-num"><input aria-label="Quantity" name="quantity" type="number" min="0.001" step="any" required value="${l.quantity ?? 1}" data-input="recalc"></td>
    <td class="w-num"><input aria-label="Unit of measure" name="uom" value="${l.uom || 'ea'}" maxlength="20"></td>
    <td class="w-num"><input aria-label="Estimated unit price" name="price" type="number" min="0" step="any" required value="${l.estimatedUnitPrice ?? ''}" data-input="recalc"></td>
    <td class="num" data-total>0.00</td>
    <td><button type="button" class="btn btn-sm" data-act="remove-line" aria-label="Remove line">✕</button></td></tr>`;

  const v = pr || {};
  render(root, html`${pageHeader(editing ? `Edit ${pr.number}` : 'New requisition', { back: { href: editing ? `/requisitions/${pr.id}` : '/requisitions', label: editing ? pr.number : 'Requisitions' } })}
    <form data-submit="save" id="pr-form">
      ${card('Details', html`<div class="form-grid">
        ${field({ label: 'Title', name: 'title', required: true, maxlength: 200, value: v.title, wide: true })}
        ${field({ label: 'Cost center', name: 'costCenterId', type: 'select', required: true, value: v.costCenterId, options: ccs.length ? ccs.map((c) => ({ value: c.id, label: `${c.code} — ${c.name}` })) : [{ value: '', label: 'No cost centers available' }] })}
        ${field({ label: 'Category', name: 'category', type: 'select', required: true, value: v.category, options: m.categories })}
        ${field({ label: 'Currency', name: 'currency', type: 'select', required: true, value: v.currency || m.baseCurrency, options: m.currencies, 'data-change': 'currency' })}
        ${field({ label: 'Needed by', name: 'neededBy', type: 'date', value: isoToDateInput(v.neededBy) })}
        ${field({ label: 'Justification', name: 'justification', type: 'textarea', required: true, minlength: 10, maxlength: 2000, rows: 3, value: v.justification, wide: true, help: 'At least 10 characters.' })}
      </div>`)}
      ${card('Lines', html`${catalog.length ? '' : html`<p class="muted">The catalog is empty; enter lines manually.</p>`}
        <div class="table-wrap"><table class="lines"><thead><tr><th>Catalog item</th><th>Description</th><th>Type</th><th class="num">Qty</th><th>UoM</th><th class="num">Unit price</th><th class="num">Total</th><th><span class="sr-only">Remove</span></th></tr></thead>
        <tbody id="lines">${(pr?.lines?.length ? pr.lines : [{}]).map(line)}</tbody>
        <tfoot><tr><td colspan="6" class="num">Estimated total</td><td class="num" id="grand">0.00</td><td></td></tr></tfoot></table></div>
        <p><button type="button" class="btn btn-sm" data-act="add-line">+ Add line</button></p>`)}
      <div class="form-actions">
        <button class="btn btn-primary" type="submit" data-after="view">Save${editing ? ' changes' : ' draft'}</button>
        <button class="btn" type="submit" data-after="submit">Save &amp; submit for approval</button>
        <a class="btn" href="#${editing ? `/requisitions/${pr.id}` : '/requisitions'}">Cancel</a>
      </div></form>`);

  const form = root.querySelector('#pr-form');
  const tbody = root.querySelector('#lines');
  let after = 'view';
  form.addEventListener('click', (e) => { const b = e.target.closest('button[type=submit]'); if (b) after = b.dataset.after; });

  const cur = () => form.elements.currency.value;
  function recalc() {
    let grand = 0;
    tbody.querySelectorAll('tr.line').forEach((tr) => {
      const t = (parseFloat(tr.querySelector('[name=quantity]').value) || 0) * (parseFloat(tr.querySelector('[name=price]').value) || 0);
      tr.querySelector('[data-total]').textContent = money(t);
      grand += t;
    });
    root.querySelector('#grand').textContent = money(grand, cur());
  }
  recalc();

  bind(root, {
    click: {
      'add-line': () => { tbody.insertAdjacentHTML('beforeend', line().s); recalc(); tbody.lastElementChild.querySelector('input').focus(); },
      'remove-line': (el) => {
        if (tbody.children.length === 1) { toast('A requisition needs at least one line.', 'error'); return; }
        el.closest('tr').remove();
        recalc();
      },
    },
    change: {
      currency: () => recalc(),
      pick: (el) => {
        const tr = el.closest('tr');
        const it = items.get(el.value);
        if (!it) return;
        tr.querySelector('[name=description]').value = it.name;
        tr.querySelector('[name=itemType]').value = it.itemType;
        tr.querySelector('[name=uom]').value = it.uom;
        if (it.currency === cur()) tr.querySelector('[name=price]').value = it.unitPrice;
        else {
          tr.querySelector('[name=price]').value = '';
          toast(`Catalog price is in ${it.currency}; enter the unit price in ${cur()} (or switch the requisition currency).`, 'info');
        }
        recalc();
      },
    },
    input: { recalc },
    submit: {
      save: (f) => run(f, async () => {
        const fd = new FormData(f);
        const lines = [...tbody.querySelectorAll('tr.line')].map((tr) => {
          const q = (n) => tr.querySelector(`[name=${n}]`).value;
          return {
            catalogItemId: tr.querySelector('select[data-change=pick]').value || null,
            description: q('description').trim(), itemType: q('itemType'), quantity: parseFloat(q('quantity')),
            uom: q('uom').trim() || 'ea', estimatedUnitPrice: parseFloat(q('price')),
          };
        });
        const body = {
          title: fd.get('title').trim(), costCenterId: fd.get('costCenterId'), category: fd.get('category'),
          justification: fd.get('justification').trim(), currency: fd.get('currency'),
          neededBy: dateInputToIso(fd.get('neededBy')), lines,
        };
        let saved;
        if (editing) saved = await api.put(`/requisitions/${pr.id}`, { ...body, expectedVersion: pr.version });
        else saved = await api.post('/requisitions', body);
        toast(`${saved.number} saved.`, 'success');
        if (after === 'submit') {
          try {
            await api.post(`/requisitions/${saved.id}/submit`);
            toast(`${saved.number} submitted for approval.`, 'success');
          } catch (e) { toastError(e); }
        }
        go(`/requisitions/${saved.id}`);
      }),
    },
  });
}
