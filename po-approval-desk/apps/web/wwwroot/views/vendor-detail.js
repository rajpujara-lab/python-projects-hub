import { api } from '../lib/api.js';
import { html, render } from '../lib/html.js';
import { hasRole, session } from '../lib/session.js';
import { badge, money, day, dt, dateInputToIso, isoToDateInput } from '../lib/fmt.js';
import { meta, invalidate } from '../lib/lookups.js';
import { bankChangeTable, reviewBankChange } from '../lib/bank.js';
import { bind, field, pageHeader, card, kv, table, toast, askText, formObj, dialog } from '../lib/ui.js';
import { vendorFormFields } from './vendors.js';

export default async function vendorDetail({ root, params, setTitle, reload }) {
  const id = params.id;
  const [v, m] = await Promise.all([api.get(`/vendors/${id}`), meta()]);
  setTitle(v.name);
  const canBank = hasRole('finance_approver', 'procurement_officer', 'auditor', 'admin') || session.user.vendorId === id;
  const [bank, catalog] = await Promise.all([canBank ? api.get(`/vendors/${id}/bank-changes`).catch(() => []) : [], api.get(`/vendors/${id}/catalog`)]);
  const proc = hasRole('procurement_officer');
  const fin = hasRole('finance_approver');
  const requestBank = proc || (hasRole('vendor_user') && session.user.vendorId === id);

  const statusBtns = html`
    ${v.status === 'pending' && fin ? html`<button class="btn btn-primary" type="button" data-act="status" data-to="approve">Approve vendor</button>` : ''}
    ${v.status === 'approved' && (fin || proc) ? html`<button class="btn btn-danger" type="button" data-act="status" data-to="suspend">Suspend</button>` : ''}
    ${v.status === 'suspended' && (fin || proc) ? html`<button class="btn btn-primary" type="button" data-act="status" data-to="reinstate">Reinstate</button>` : ''}
    ${proc ? html`<button class="btn" type="button" data-act="edit">Edit profile</button>` : ''}`;

  render(root, html`${pageHeader(html`${v.name} ${badge(v.status)}`, { back: { href: '/vendors', label: 'Vendors' }, subtitle: v.code, actions: statusBtns })}
    ${v.status === 'pending' ? html`<div class="alert alert-info">Onboarding must be approved by a finance approver who did not register this vendor.</div>` : ''}
    ${card('Profile', kv([
      ['Email', v.email], ['Phone', v.phone], ['Address', v.address], ['PAN', v.panNumber], ['VAT', v.vatNumber],
      ['Registered', dt(v.createdAt)], ['Version', v.version],
    ]))}
    ${card('Bank details', html`${kv([['Bank', v.bankName], ['Account name', v.bankAccountName], ['Account number', v.bankAccountNumber]])}
      ${v.bankAccountNumber.startsWith('****') ? html`<p class="muted">The account number is masked for your role.</p>` : ''}`,
      { actions: requestBank && v.status !== 'pending' ? html`<button type="button" class="btn btn-sm" data-act="bank-request">Request bank change</button>` : '' })}
    ${canBank ? card('Bank-change requests', bankChangeTable(bank)) : ''}
    ${card('Catalog (contract prices)', table([
      { h: 'SKU', cell: (c) => c.sku }, { h: 'Item', cell: (c) => c.name, cls: 'wrap' }, { h: 'Category', cell: (c) => c.category },
      { h: 'Type', cell: (c) => c.itemType }, { h: 'UoM', cell: (c) => c.uom }, { h: 'Price', num: true, cell: (c) => money(c.unitPrice, c.currency) },
      { h: 'Valid', cell: (c) => `${day(c.validFrom)} – ${c.validTo ? day(c.validTo) : 'open'}` }, { h: 'Active', cell: (c) => badge(c.isActive ? 'active' : 'cancelled') },
    ], catalog, { empty: 'No catalog items.' }), { actions: proc ? html`<button type="button" class="btn btn-sm" data-act="catalog-add">Add item</button>` : '' })}`);

  bind(root, {
    click: {
      status: async (el) => {
        const to = el.dataset.to;
        const comment = await askText({ title: `${to[0].toUpperCase()}${to.slice(1)} ${v.name}`, label: 'Comment (optional)', submit: 'Confirm', danger: to === 'suspend' });
        if (comment === undefined) return;
        await api.post(`/vendors/${id}/${to}`, { comment: comment || null });
        invalidate('vendors');
        toast('Vendor updated.', 'success');
        reload();
      },
      edit: async () => {
        const ok = await dialog({
          title: 'Edit vendor profile', submit: 'Save', body: vendorFormFields(v),
          onSubmit: async (f) => {
            const x = formObj(f);
            await api.put(`/vendors/${id}`, { name: x.name.trim(), email: x.email.trim(), address: x.address.trim() || null, phone: x.phone.trim() || null });
          },
        });
        if (ok) { invalidate('vendors'); toast('Profile saved.', 'success'); reload(); }
      },
      'bank-request': async () => {
        const ok = await dialog({
          title: 'Request bank detail change', submit: 'Submit request',
          body: html`<p>A request needs approval by two different finance/procurement approvers.</p>
            ${field({ label: 'Bank name', name: 'bankName', required: true })}${field({ label: 'Account name', name: 'bankAccountName', required: true })}
            ${field({ label: 'Account number', name: 'bankAccountNumber', required: true, minlength: 6, maxlength: 40 })}
            ${field({ label: 'Reason', name: 'reason', type: 'textarea', required: true, rows: 2 })}`,
          onSubmit: (f) => api.post(`/vendors/${id}/bank-changes`, formObj(f)),
        });
        if (ok) { toast('Bank-change request submitted.', 'success'); reload(); }
      },
      'bank-review': async (el) => { if (await reviewBankChange(el.dataset.id, el.dataset.approve === '1')) reload(); },
      'catalog-add': async () => {
        const ok = await dialog({
          title: 'Add catalog item', submit: 'Add item', wide: true,
          body: html`<div class="form-grid">
            ${field({ label: 'SKU', name: 'sku', required: true, maxlength: 60 })}${field({ label: 'Name', name: 'name', required: true, maxlength: 200 })}
            ${field({ label: 'Category', name: 'category', type: 'select', options: m.categories })}
            ${field({ label: 'Item type', name: 'itemType', type: 'select', options: [{ value: 'goods', label: 'Goods' }, { value: 'service', label: 'Service' }] })}
            ${field({ label: 'Unit of measure', name: 'uom', required: true, value: 'ea' })}
            ${field({ label: 'Unit price', name: 'unitPrice', type: 'number', min: '0.01', step: 'any', required: true })}
            ${field({ label: 'Currency', name: 'currency', type: 'select', options: m.currencies, value: m.baseCurrency })}
            ${field({ label: 'Valid from', name: 'validFrom', type: 'date', required: true, value: isoToDateInput(new Date()) })}
            ${field({ label: 'Valid to', name: 'validTo', type: 'date', help: 'Leave blank for open-ended' })}</div>`,
          onSubmit: (f) => {
            const x = formObj(f);
            return api.post(`/vendors/${id}/catalog`, { ...x, sku: x.sku.trim(), name: x.name.trim(), unitPrice: parseFloat(x.unitPrice), validFrom: dateInputToIso(x.validFrom), validTo: dateInputToIso(x.validTo) });
          },
        });
        if (ok) { toast('Catalog item added.', 'success'); reload(); }
      },
    },
  });
}
