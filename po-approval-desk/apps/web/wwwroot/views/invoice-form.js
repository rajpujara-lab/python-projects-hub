import { api } from '../lib/api.js';
import { html, render, raw } from '../lib/html.js';
import { money, num, dateInputToIso, isoToDateInput } from '../lib/fmt.js';
import { meta } from '../lib/lookups.js';
import { bind, field, pageHeader, card, toast, run } from '../lib/ui.js';

export default async function invoiceForm({ root, query, go, setTitle }) {
  setTitle('New invoice');
  const [pos, m] = await Promise.all([api.get('/purchase-orders'), meta()]);
  const billable = pos.filter((p) => ['acknowledged', 'partially_received', 'fully_received', 'closed'].includes(p.status));
  const byId = new Map(billable.map((p) => [p.id, p]));
  const today = isoToDateInput(new Date());

  render(root, html`${pageHeader('New invoice', { back: { href: '/invoices', label: 'Invoices' }, subtitle: 'Invoice against a purchase order. Quantities are matched against goods received (three-way match).' })}
    <form data-submit="create" id="inv-form">${card('Invoice', html`<div class="form-grid">
      ${field({ label: 'Purchase order', name: 'poId', type: 'select', required: true, value: query.poId, 'data-change': 'po', wide: true,
        options: [{ value: '', label: billable.length ? 'Select…' : 'No purchase orders available for invoicing' }, ...billable.map((p) => ({ value: p.id, label: `${p.number} — ${p.vendorName} (${money(p.total, p.currency)}) · ${p.status.replace(/_/g, ' ')}` }))] })}
      ${field({ label: 'Vendor invoice number', name: 'vendorInvoiceNo', required: true, maxlength: 60 })}
      ${field({ label: 'Invoice date', name: 'invoiceDate', type: 'date', required: true, value: today })}
      ${field({ label: 'Due date', name: 'dueDate', type: 'date' })}
      ${field({ label: 'Currency', name: 'currency', type: 'select', required: true, options: m.currencies, value: m.baseCurrency })}
      ${field({ label: 'Declared total (optional)', name: 'declaredTotal', type: 'number', min: '0', step: 'any', help: 'The total printed on the invoice; a mismatch is flagged.' })}</div>`)}
      ${card('Lines', html`<div id="lines"><p class="muted">Select a purchase order to load its lines.</p></div>`)}
      <div class="form-actions"><button class="btn btn-primary" type="submit">Submit invoice</button><a class="btn" href="#/invoices">Cancel</a></div></form>`);

  const form = root.querySelector('#inv-form');
  const linesEl = root.querySelector('#lines');

  function recalc() {
    let sub = 0; let tax = 0;
    linesEl.querySelectorAll('tr[data-line]').forEach((tr) => {
      const on = tr.querySelector('[name=use]').checked;
      const net = (parseFloat(tr.querySelector('[name=qty]').value) || 0) * (parseFloat(tr.querySelector('[name=price]').value) || 0);
      const t = net * ((parseFloat(tr.querySelector('[name=tax]').value) || 0) / 100);
      tr.querySelector('[data-total]').textContent = money(net + t);
      if (on) { sub += net; tax += t; }
    });
    const el = linesEl.querySelector('#totals');
    if (el) el.textContent = `Subtotal ${money(sub)} · Tax ${money(tax)} · Total ${money(sub + tax)}`;
  }

  function drawLines() {
    const po = byId.get(form.poId.value);
    if (!po) { render(linesEl, html`<p class="muted">Select a purchase order to load its lines.</p>`); return; }
    form.currency.value = po.currency;
    render(linesEl, html`<div class="table-wrap"><table class="lines"><thead><tr><th>Include</th><th>Item</th><th class="num">Received</th><th class="num">Invoiced</th><th class="num">Quantity</th><th class="num">Unit price</th><th class="num">Tax %</th><th class="num">Line total</th></tr></thead><tbody>
      ${po.lines.map((l) => {
        const q = Math.max(0, l.receivedQty - l.invoicedQty);
        return html`<tr data-line="${l.id}"><td><input type="checkbox" name="use" aria-label="Include line ${l.lineNo}" data-input="recalc"${q > 0 ? raw(' checked') : ''}></td><td>${l.lineNo} · ${l.description}</td>
          <td class="num">${num(l.receivedQty)}</td><td class="num">${num(l.invoicedQty)}</td>
          <td class="w-num"><input name="qty" aria-label="Quantity line ${l.lineNo}" type="number" min="0.001" step="any" value="${q || l.quantity}" data-input="recalc"></td>
          <td class="w-num"><input name="price" aria-label="Unit price line ${l.lineNo}" type="number" min="0.01" step="any" value="${l.unitPrice}" data-input="recalc"></td>
          <td class="w-num"><input name="tax" aria-label="Tax percent line ${l.lineNo}" type="number" min="0" max="100" step="any" value="${l.taxRatePct}" data-input="recalc"></td>
          <td class="num" data-total>0.00</td></tr>`;
      })}</tbody></table></div><p id="totals" class="num" style="margin-top:.6rem"></p>`);
    recalc();
  }
  drawLines();

  bind(root, {
    change: { po: drawLines },
    input: { recalc },
    submit: {
      create: (f) => run(f, async () => {
        const lines = [...linesEl.querySelectorAll('tr[data-line]')].filter((tr) => tr.querySelector('[name=use]').checked).map((tr) => ({
          poLineId: tr.dataset.line, quantity: parseFloat(tr.querySelector('[name=qty]').value),
          unitPrice: parseFloat(tr.querySelector('[name=price]').value), taxRatePct: parseFloat(tr.querySelector('[name=tax]').value) || 0,
        }));
        if (!lines.length) { toast('Include at least one line.', 'error'); return; }
        const inv = await api.post('/invoices', {
          poId: f.poId.value, vendorInvoiceNo: f.vendorInvoiceNo.value.trim(), invoiceDate: dateInputToIso(f.invoiceDate.value),
          dueDate: dateInputToIso(f.dueDate.value), currency: f.currency.value, declaredTotal: f.declaredTotal.value ? parseFloat(f.declaredTotal.value) : null, lines,
        });
        toast(inv.status === 'matched' ? `${inv.number} submitted and matched.` : `${inv.number} submitted — status: ${inv.status.replace(/_/g, ' ')}.`, inv.status === 'exception' ? 'info' : 'success');
        go(`/invoices/${inv.id}`);
      }),
    },
  });
}
