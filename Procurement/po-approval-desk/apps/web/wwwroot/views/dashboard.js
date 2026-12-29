import { api } from '../lib/api.js';
import { html, render } from '../lib/html.js';
import { hasRole, CREATORS, APPROVERS } from '../lib/session.js';
import { badge, dt } from '../lib/fmt.js';
import { bind, card, pageHeader, empty } from '../lib/ui.js';

const STATUS_ORDER = ['draft', 'submitted', 'changes_requested', 'approved', 'rejected', 'cancelled', 'po_issued', 'partially_received', 'closed'];

export default async function dashboard({ root, user, setTitle }) {
  setTitle('Dashboard');
  const [dash, notes] = await Promise.all([api.get('/dashboard'), api.get('/notifications')]);
  const byStatus = dash.requisitionsByStatus || {};
  const total = Object.values(byStatus).reduce((a, b) => a + b, 0);
  const showPr = !hasRole('vendor_user');

  const draw = () => {
    const unread = notes.filter((n) => !n.isRead);
    render(root, html`
      ${pageHeader(`Welcome, ${user.displayName}`, { subtitle: 'Your work at a glance.', actions: html`
        ${hasRole(...CREATORS) ? html`<a class="btn btn-primary" href="#/requisitions/new">New requisition</a>` : ''}
        ${hasRole('procurement_officer') ? html`<a class="btn" href="#/purchase-orders/new">Issue PO</a><a class="btn" href="#/rfqs/new">New RFQ</a>` : ''}
        ${hasRole('vendor_user') ? html`<a class="btn" href="#/rfqs">Open RFQs</a><a class="btn" href="#/invoices/new">New invoice</a>` : ''}` })}
      <div class="stat-grid">
        ${hasRole(...APPROVERS) ? html`<a class="stat ${dash.approvalInbox ? 'hot' : ''}" href="#/approvals"><b>${dash.approvalInbox}</b><span>Awaiting my approval</span></a>` : ''}
        ${showPr ? html`<a class="stat" href="#/requisitions"><b>${total}</b><span>Visible requisitions</span></a>` : ''}
        ${hasRole('procurement_officer', 'finance_approver', 'auditor', 'admin') ? html`<a class="stat ${dash.invoiceExceptions ? 'hot' : ''}" href="#/invoices/queue"><b>${dash.invoiceExceptions}</b><span>Invoice exceptions</span></a>` : ''}
        ${hasRole('admin', 'auditor') ? html`<a class="stat" href="#/outbox"><b>${dash.pendingOutbox}</b><span>Pending outbox messages</span></a>` : ''}
        <a class="stat" href="#/"><b>${unread.length}</b><span>Unread notifications</span></a>
      </div>
      <div class="grid-2">
        ${showPr ? card('Requisitions by status', Object.keys(byStatus).length
          ? html`<div class="table-wrap"><table><tbody>${[...STATUS_ORDER, ...Object.keys(byStatus).filter((s) => !STATUS_ORDER.includes(s))].filter((s) => byStatus[s]).map((s) => html`
              <tr><td>${badge(s)}</td><td class="num"><a href="#/requisitions?status=${s}">${byStatus[s]}</a></td></tr>`)}</tbody></table></div>`
          : empty('No requisitions yet.')) : ''}
        ${card('Notifications', notes.length ? html`<ul class="note-list">${notes.slice(0, 12).map((n) => html`
          <li class="${n.isRead ? '' : 'unread'}"><a href="#${n.link || '/'}" data-act="note" data-id="${n.id}"><strong>${n.title}</strong><span>${n.body}</span><small>${dt(n.createdAt)}</small></a></li>`)}</ul>`
          : empty('You have no notifications.'), {
          actions: unread.length ? html`<button type="button" class="btn btn-sm" data-act="read-all">Mark all read</button>` : '' })}
      </div>`);
  };
  draw();

  bind(root, {
    click: {
      note: async (el) => {
        const n = notes.find((x) => x.id === el.dataset.id);
        if (n && !n.isRead) { n.isRead = true; api.post(`/notifications/${n.id}/read`).then(() => window.dispatchEvent(new Event('podesk:notifications'))).catch(() => {}); }
      },
      'read-all': async () => {
        await api.post('/notifications/read-all');
        notes.forEach((n) => { n.isRead = true; });
        draw();
        window.dispatchEvent(new Event('podesk:notifications'));
      },
    },
  });
}
