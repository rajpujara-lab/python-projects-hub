import { api } from '../lib/api.js';
import { html, render } from '../lib/html.js';
import { badge, dt, shortId, label } from '../lib/fmt.js';
import { bind, field, pageHeader, card, table, pager, jsonView } from '../lib/ui.js';

const ENTITY_TYPES = ['PurchaseRequisition', 'PurchaseOrder', 'Rfq', 'Invoice', 'Vendor', 'Budget', 'ApprovalStep', 'ChangeOrder', 'GoodsReceipt', 'VendorBankChange', 'ApprovalRule', 'AppUser', 'Delegation', 'FxRate', 'CatalogItem'];
const ACTIONS = ['pr.', 'po.', 'rfq.', 'invoice.', 'vendor.', 'approval.', 'budget.', 'grn.', 'user.', 'setting.', 'fx.', 'delegation.'];
const SIZE = 25;

export default async function audit(ctx) {
  if (ctx.path === '/outbox') return outbox(ctx);
  const { root, setTitle } = ctx;
  setTitle('Audit log');
  const f = { entityType: '', entityId: '', action: '', actor: '', from: '', to: '', offset: 0 };
  let data = { items: [], total: 0 };
  const open = new Set();

  render(root, html`${pageHeader('Audit log', { subtitle: 'Immutable record of who changed what, with before / after values.' })}
    <form class="card toolbar" data-submit="filter">
      ${field({ label: 'Entity type', name: 'entityType', 'list': 'et', placeholder: 'e.g. PurchaseOrder' })}<datalist id="et">${ENTITY_TYPES.map((t) => html`<option value="${t}"></option>`)}</datalist>
      ${field({ label: 'Entity ID', name: 'entityId', placeholder: 'GUID', pattern: '[0-9a-fA-F\\-]{36}', title: 'A full GUID' })}
      ${field({ label: 'Action (prefix)', name: 'action', 'list': 'ac', placeholder: 'e.g. po.' })}<datalist id="ac">${ACTIONS.map((t) => html`<option value="${t}"></option>`)}</datalist>
      ${field({ label: 'Actor (email contains)', name: 'actor' })}
      ${field({ label: 'From', name: 'from', type: 'datetime-local' })}${field({ label: 'To', name: 'to', type: 'datetime-local' })}
      <button class="btn btn-primary" type="submit">Apply</button><button class="btn" type="reset" data-act="reset">Reset</button></form>
    <div id="list"></div>`);

  const draw = () => {
    const isOpen = (a) => open.has(String(a.id));
    render(root.querySelector('#list'), card('', html`${table([
      { h: 'When', cls: 'nowrap', cell: (a) => dt(a.timestamp) }, { h: 'Actor', cell: (a) => a.actorEmail },
      { h: 'Action', cell: (a) => html`<code>${a.action}</code>` },
      { h: 'Entity', cell: (a) => html`${a.entityType}<div class="muted" title="${a.entityId}">${shortId(a.entityId)}</div>` },
      { h: 'Reason', cell: (a) => a.reason || '', cls: 'wrap' },
      { h: '', cell: (a) => html`<button type="button" class="btn btn-sm" data-act="toggle" data-id="${a.id}" aria-expanded="${String(isOpen(a))}">${isOpen(a) ? 'Hide' : 'Details'}</button>` },
    ], data.items, {
      empty: 'No audit entries match the filters.',
      detail: (a) => isOpen(a) && html`<p class="muted">Entry #${a.id} · request ${a.requestId} · IP ${a.ipAddress || '—'} · ${a.entityType} ${a.entityId || ''}</p>
        <div class="json-cols">${jsonView(a.beforeJson, 'Before')}${jsonView(a.afterJson, 'After')}${jsonView(a.diffJson, 'Diff')}</div>`,
    })}${pager({ total: data.total, offset: f.offset, size: SIZE })}`));
  };
  async function load() {
    const q = {
      entityType: f.entityType.trim(), entityId: f.entityId.trim(), action: f.action.trim(), actor: f.actor.trim(),
      from: f.from ? new Date(f.from).toISOString() : undefined, to: f.to ? new Date(f.to).toISOString() : undefined,
      limit: SIZE, offset: f.offset,
    };
    data = await api.get('/audit', q);
    draw();
  }

  bind(root, {
    submit: {
      filter: (form) => { Object.assign(f, Object.fromEntries(new FormData(form)), { offset: 0 }); open.clear(); return load(); },
    },
    click: {
      reset: () => { Object.assign(f, { entityType: '', entityId: '', action: '', actor: '', from: '', to: '', offset: 0 }); open.clear(); setTimeout(load); },
      toggle: (el) => { const id = el.dataset.id; if (open.has(id)) open.delete(id); else open.add(id); draw(); },
      prev: () => { f.offset = Math.max(0, f.offset - SIZE); open.clear(); return load(); },
      next: () => { f.offset += SIZE; open.clear(); return load(); },
    },
  });
  await load();
}

async function outbox({ root, setTitle }) {
  setTitle('Outbox monitor');
  let status = '';
  render(root, html`${pageHeader('Outbox monitor', { subtitle: 'Notification messages queued for delivery by the background worker (in-app and e-mail).' })}
    <div class="toolbar">${field({ label: 'Status', name: 'status', type: 'select', 'data-change': 'status', options: [{ value: '', label: 'All' }, { value: 'pending', label: 'Pending' }, { value: 'sent', label: 'Sent' }, { value: 'dead_letter', label: 'Dead letter' }] })}</div>
    <div id="list"></div>`);
  async function load() {
    const rows = await api.get('/outbox', { status });
    const counts = rows.reduce((a, r) => ({ ...a, [r.status]: (a[r.status] || 0) + 1 }), {});
    render(root.querySelector('#list'), html`<div class="stat-grid">${['pending', 'sent', 'dead_letter'].map((s) => html`<div class="stat ${s === 'dead_letter' && counts[s] ? 'hot' : ''}"><b>${counts[s] || 0}</b><span>${label(s)} (shown)</span></div>`)}</div>
      ${card('', table([
        { h: 'Created', cell: (r) => dt(r.createdAt) }, { h: 'Channel', cell: (r) => badge(r.channel) }, { h: 'Topic', cell: (r) => r.topic },
        { h: 'Subject', cell: (r) => r.subject, cls: 'wrap' }, { h: 'Status', cell: (r) => badge(r.status) }, { h: 'Attempts', num: true, cell: (r) => r.attempts },
        { h: 'Processed', cell: (r) => dt(r.processedAt) }, { h: 'Last error', cell: (r) => r.lastError || '', cls: 'wrap' },
      ], rows, { empty: 'The outbox is empty.' }))}`);
  }
  bind(root, { change: { status: (el) => { status = el.value; return load(); } } });
  await load();
}
