import { api } from '../lib/api.js';
import { html, render } from '../lib/html.js';
import { bind, pageHeader, card, empty } from '../lib/ui.js';
import { bankChangeTable, reviewBankChange } from '../lib/bank.js';

export default async function bankQueue({ root, setTitle, reload }) {
  setTitle('Bank-change queue');
  const vendors = await api.get('/vendors');
  const lists = await Promise.all(vendors.map((v) => api.get(`/vendors/${v.id}/bank-changes`).catch(() => [])));
  const all = lists.flat().sort((a, b) => (a.status === 'pending' ? 0 : 1) - (b.status === 'pending' ? 0 : 1) || b.createdAt.localeCompare(a.createdAt));
  const pending = all.filter((c) => c.status === 'pending');
  render(root, html`${pageHeader('Bank-change queue', { back: { href: '/vendors', label: 'Vendors' }, subtitle: 'Vendor bank detail changes need two different approvers (four-eyes). The API has no cross-vendor list, so requests are gathered per vendor.' })}
    ${card(`Awaiting approval (${pending.length})`, pending.length ? bankChangeTable(pending, { showVendor: true }) : empty('No pending bank-change requests.'))}
    ${card('History', bankChangeTable(all.filter((c) => c.status !== 'pending'), { showVendor: true }))}`);
  bind(root, { click: { 'bank-review': async (el) => { if (await reviewBankChange(el.dataset.id, el.dataset.approve === '1')) reload(); } } });
}
