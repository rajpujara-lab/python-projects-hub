import { api } from '../lib/api.js';
import { html, render } from '../lib/html.js';
import { hasRole } from '../lib/session.js';
import { badge, label } from '../lib/fmt.js';
import { invalidate } from '../lib/lookups.js';
import { bind, field, pageHeader, card, table, toast, run, formObj } from '../lib/ui.js';

export const vendorFormFields = (v = {}) => html`
  ${field({ label: 'Legal name', name: 'name', required: true, maxlength: 160, value: v.name })}
  ${field({ label: 'Email', name: 'email', type: 'email', required: true, value: v.email })}
  ${field({ label: 'Phone', name: 'phone', value: v.phone, type: 'tel' })}
  ${field({ label: 'Address', name: 'address', value: v.address })}`;

export default async function vendors({ root, path, go, setTitle }) {
  if (path === '/vendors/new') return newVendor({ root, go, setTitle });
  setTitle('Vendors');
  const list = await api.get('/vendors');
  if (hasRole('vendor_user') && list.length === 1) { go(`/vendors/${list[0].id}`); return; }
  render(root, html`${pageHeader('Vendors', {
    subtitle: 'Registered suppliers and their approval status.',
    actions: html`${hasRole('finance_approver', 'procurement_officer', 'auditor', 'admin') ? html`<a class="btn" href="#/vendors/bank-changes">Bank-change queue</a>` : ''}
      ${hasRole('procurement_officer') ? html`<a class="btn btn-primary" href="#/vendors/new">Register vendor</a>` : ''}` })}
    <div class="toolbar">${field({ label: 'Filter', name: 'q', type: 'search', placeholder: 'Name, code, PAN…', 'data-input': 'q' })}
      ${field({ label: 'Status', name: 'status', type: 'select', 'data-change': 'status', options: [{ value: '', label: 'All' }, ...['pending', 'approved', 'suspended'].map((o) => ({ value: o, label: label(o) }))] })}</div>
    <div id="list"></div>`);
  const state = { q: '', status: '' };
  const draw = () => {
    const q = state.q.toLowerCase();
    const rows = list.filter((v) => (!state.status || v.status === state.status) && (!q || [v.name, v.code, v.panNumber, v.email].some((x) => String(x ?? '').toLowerCase().includes(q))));
    render(root.querySelector('#list'), card('', table([
      { h: 'Code', cell: (v) => v.code }, { h: 'Name', cell: (v) => html`<a href="#/vendors/${v.id}"><strong>${v.name}</strong></a>` },
      { h: 'PAN', cell: (v) => v.panNumber }, { h: 'VAT', cell: (v) => v.vatNumber || '—' }, { h: 'Email', cell: (v) => v.email },
      { h: 'Status', cell: (v) => badge(v.status) },
    ], rows, { empty: 'No vendors found.' })));
  };
  draw();
  bind(root, { input: { q: (el) => { state.q = el.value; draw(); } }, change: { status: (el) => { state.status = el.value; draw(); } } });
}

function newVendor({ root, go, setTitle }) {
  setTitle('Register vendor');
  const nine = { pattern: '\\d{9}', inputmode: 'numeric', maxlength: 9, title: 'Exactly 9 digits' };
  render(root, html`${pageHeader('Register vendor', { back: { href: '/vendors', label: 'Vendors' }, subtitle: 'A finance approver (other than you) must approve the vendor before it can be used.' })}
    <form data-submit="create">${card('Company', html`<div class="form-grid">
      ${vendorFormFields()}
      ${field({ label: 'PAN number', name: 'panNumber', required: true, help: '9 digits', ...nine })}
      ${field({ label: 'VAT number', name: 'vatNumber', help: 'Optional, 9 digits', ...nine })}</div>`)}
      ${card('Bank details', html`<div class="form-grid">
        ${field({ label: 'Bank name', name: 'bankName', required: true })}
        ${field({ label: 'Account name', name: 'bankAccountName', required: true })}
        ${field({ label: 'Account number', name: 'bankAccountNumber', required: true, minlength: 6, maxlength: 40 })}</div>`)}
      <div class="form-actions"><button class="btn btn-primary" type="submit">Register vendor</button><a class="btn" href="#/vendors">Cancel</a></div></form>`);
  bind(root, {
    submit: {
      create: (f) => run(f, async () => {
        const v = formObj(f);
        const body = Object.fromEntries(Object.entries(v).map(([k, x]) => [k, String(x).trim() || null]));
        const created = await api.post('/vendors', body);
        invalidate('vendors');
        toast(`Vendor ${created.name} registered (pending approval).`, 'success');
        go(`/vendors/${created.id}`);
      }),
    },
  });
}
