import { api } from '../lib/api.js';
import { html, render } from '../lib/html.js';
import { hasRole, CREATORS } from '../lib/session.js';
import { badge, money, day, dt, label } from '../lib/fmt.js';
import { bind, field, pageHeader, card, table } from '../lib/ui.js';

export const PR_STATUSES = ['draft', 'submitted', 'changes_requested', 'approved', 'rejected', 'cancelled', 'po_issued', 'partially_received', 'closed'];

export default async function requisitions({ root, query, setTitle }) {
  setTitle('Requisitions');
  const f = { status: query.status || '', mine: query.mine === '1', q: '' };
  let rows = [];

  async function load() {
    rows = await api.get('/requisitions', { status: f.status, mine: f.mine ? 'true' : undefined, limit: 500 });
    drawTable();
  }

  const list = document.createElement('div');
  render(root, html`${pageHeader('Requisitions', {
    subtitle: 'Purchase requisitions you can see.',
    actions: hasRole(...CREATORS) ? html`<a class="btn btn-primary" href="#/requisitions/new">New requisition</a>` : '',
  })}
    <form class="toolbar" data-submit="noop">
      ${field({ label: 'Status', name: 'status', type: 'select', value: f.status, 'data-change': 'filter', options: [{ value: '', label: 'All statuses' }, ...PR_STATUSES.map((s) => ({ value: s, label: label(s) }))] })}
      ${field({ label: 'Search', name: 'q', type: 'search', placeholder: 'Number, title, requester…', 'data-input': 'search' })}
      ${field({ label: 'Only my requisitions', name: 'mine', type: 'checkbox', value: f.mine, 'data-change': 'filter' })}
    </form><div id="list"></div>`);
  root.querySelector('#list').replaceWith(list);

  function drawTable() {
    const q = f.q.toLowerCase();
    const shown = rows.filter((r) => !q || [r.number, r.title, r.requesterName, r.costCenterCode, r.category].some((x) => String(x).toLowerCase().includes(q)));
    render(list, card('', table([
      { h: 'Number', cell: (r) => html`<a href="#/requisitions/${r.id}"><strong>${r.number}</strong></a>` },
      { h: 'Title', cell: (r) => r.title, cls: 'wrap' },
      { h: 'Requester', cell: (r) => r.requesterName },
      { h: 'Cost center', cell: (r) => r.costCenterCode },
      { h: 'Category', cell: (r) => r.category },
      { h: 'Total', num: true, cell: (r) => money(r.totalAmount, r.currency) },
      { h: 'Needed by', cell: (r) => day(r.neededBy) },
      { h: 'Status', cell: (r) => badge(r.status) },
      { h: 'Created', cell: (r) => dt(r.createdAt) },
    ], shown, { empty: 'No requisitions match the filters.', caption: 'Requisitions' })));
  }

  bind(root, {
    change: {
      filter: (el) => {
        if (el.name === 'status') f.status = el.value; else f.mine = el.checked;
        return load();
      },
    },
    input: { search: (el) => { f.q = el.value; drawTable(); } },
    submit: { noop: () => {} },
  });
  await load();
}
