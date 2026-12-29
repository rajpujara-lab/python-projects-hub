import { api } from './lib/api.js';
import { html, render } from './lib/html.js';
import { session, navFor, hasRole, roles, ROLE_LABELS, NAV } from './lib/session.js';
import { toast, bind, loading } from './lib/ui.js';
import { dt } from './lib/fmt.js';
import { invalidate } from './lib/lookups.js';

const view = (file, roles) => ({ load: () => import(`./views/${file}.js`), roles });
const BUYERS = ['procurement_officer'];

// Order matters: static segments before :params.
const ROUTES = [
  ['/login', view('login'), { anon: true }],
  ['/', view('dashboard')],
  ['/requisitions', view('requisitions')],
  ['/requisitions/new', view('requisition-form')],
  ['/requisitions/:id', view('requisition-detail')],
  ['/requisitions/:id/edit', view('requisition-form')],
  ['/approvals', view('approvals')],
  ['/vendors', view('vendors')],
  ['/vendors/new', view('vendors', BUYERS)],
  ['/vendors/bank-changes', view('bank-queue', ['finance_approver', 'procurement_officer', 'auditor', 'admin'])],
  ['/vendors/:id', view('vendor-detail')],
  ['/rfqs', view('rfqs')],
  ['/rfqs/new', view('rfqs', BUYERS)],
  ['/rfqs/:id', view('rfq-detail')],
  ['/purchase-orders', view('purchase-orders')],
  ['/purchase-orders/new', view('purchase-orders', BUYERS)],
  ['/purchase-orders/:id', view('po-detail')],
  ['/invoices', view('invoices')],
  ['/invoices/queue', view('invoices', ['procurement_officer', 'finance_approver', 'auditor', 'admin'])],
  ['/invoices/new', view('invoice-form', ['vendor_user', 'procurement_officer'])],
  ['/invoices/:id', view('invoice-detail')],
  ['/admin', view('admin')],
  ['/audit', view('audit', ['auditor', 'admin', 'finance_approver'])],
  ['/outbox', view('audit', ['admin', 'auditor'])],
  ['/state-machines', view('state-machines')],
].map(([pattern, v, opt]) => ({
  pattern, ...v, ...opt,
  re: new RegExp(`^${pattern.replace(/:(\w+)/g, '(?<$1>[^/]+)')}$`),
}));

const $ = (s) => document.querySelector(s);
const main = $('#main');
let navSeq = 0;

export const go = (path) => { location.hash = `#${path}`; };

function parseHash() {
  const h = location.hash.replace(/^#/, '') || '/';
  const [path, qs] = h.split('?');
  return { path: path.length > 1 ? path.replace(/\/$/, '') : path, query: Object.fromEntries(new URLSearchParams(qs || '')) };
}

function match(path) {
  for (const r of ROUTES) {
    const m = r.re.exec(path);
    if (m) return { route: r, params: m.groups || {} };
  }
  return null;
}

function renderShell() {
  const user = session.user;
  document.body.classList.toggle('anon', !session.valid);
  if (!session.valid) return;
  const { path } = parseHash();
  $('#nav').innerHTML = html`<ul>${navFor().map((n) => {
    const active = n.path === '/' ? path === '/' : path === n.path || path.startsWith(`${n.path}/`);
    return html`<li><a href="#${n.path}" class="${active ? 'active' : ''}"${active ? html`${' '}aria-current="page"` : ''}><span class="ico" aria-hidden="true">${n.icon}</span>${n.label}</a></li>`;
  })}</ul>`.s;
  $('#userbox').innerHTML = html`<div class="who"><strong>${user.displayName}</strong><small>${roles().map((r) => ROLE_LABELS[r] || r).join(', ')}</small></div>
    <button type="button" class="btn btn-sm" data-act="logout">Sign out</button>`.s;
}

async function route() {
  const seq = ++navSeq;
  const { path, query } = parseHash();
  const found = match(path);

  if (!session.valid) {
    if (path !== '/login') { sessionStorage.setItem('podesk.next', location.hash); go('/login'); return; }
  } else if (path === '/login') { go('/'); return; }

  renderShell();
  document.body.classList.remove('nav-open');
  $('#menu').setAttribute('aria-expanded', 'false');
  const root = document.createElement('div');
  root.className = 'view';
  main.replaceChildren(root);

  if (!found) {
    render(root, html`<section class="card"><h1>Page not found</h1><p>No page matches <code>${path}</code>. <a href="#/">Back to dashboard</a></p></section>`);
    return;
  }
  const { route: r, params } = found;
  const section = NAV.find((n) => n.path !== '/' && n.path === `/${path.split('/')[1]}`);
  const hiddenByNav = section && !navFor().includes(section);
  if ((r.roles && !hasRole(...r.roles)) || hiddenByNav) {
    render(root, html`<section class="card"><h1>Not available</h1><p>Your role does not have access to this page. <a href="#/">Back to dashboard</a></p></section>`);
    return;
  }
  render(root, loading());
  document.title = 'PO Approval Desk';
  try {
    const mod = await r.load();
    if (seq !== navSeq) return;
    root.replaceChildren();
    const ctx = {
      root, params, query, path, user: session.user, go,
      reload: () => route(),
      setTitle: (t) => { document.title = `${t} · PO Approval Desk`; },
    };
    await mod.default(ctx);
    if (seq !== navSeq) return;
    if (!session.valid) return;
    main.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  } catch (e) {
    if (seq !== navSeq) return;
    render(root, html`<section class="card"><h1>Something went wrong</h1><p class="form-error">${e.display || e.message}</p>
      <p><button type="button" class="btn" id="retry">Retry</button> <a href="#/">Dashboard</a></p></section>`);
    root.querySelector('#retry').onclick = () => route();
    console.error(e);
  }
}

// ---------- notifications bell ----------
const bellState = { items: [], open: false, timer: null };

async function loadBell() {
  if (!session.valid) return;
  try { bellState.items = await api.get('/notifications'); } catch { return; }
  renderBell();
}

function renderBell() {
  const unread = bellState.items.filter((n) => !n.isRead);
  const host = $('#bell');
  host.innerHTML = html`<button type="button" class="icon-btn" data-act="bell" aria-haspopup="true" aria-expanded="${String(bellState.open)}" aria-label="Notifications, ${unread.length} unread">🔔${unread.length ? html`<span class="count">${unread.length > 99 ? '99+' : unread.length}</span>` : ''}</button>
    ${bellState.open ? html`<div class="bell-panel" role="region" aria-label="Notifications">
      <div class="bell-head"><strong>Notifications</strong>${unread.length ? html`<button type="button" class="link" data-act="read-all">Mark all read</button>` : ''}</div>
      ${bellState.items.length ? html`<ul>${bellState.items.slice(0, 20).map((n) => html`<li class="${n.isRead ? '' : 'unread'}">
        <a href="#${n.link || '/'}" data-act="open-note" data-id="${n.id}"><strong>${n.title}</strong><span>${n.body}</span><small>${dt(n.createdAt)}</small></a></li>`)}</ul>` : html`<p class="empty">No notifications.</p>`}</div>` : ''}`.s;
}

export async function markRead(id) {
  await api.post(`/notifications/${id}/read`);
  const n = bellState.items.find((x) => x.id === id);
  if (n) n.isRead = true;
}

bind($('#bell'), {
  click: {
    bell: () => { bellState.open = !bellState.open; renderBell(); },
    'read-all': async () => {
      await api.post('/notifications/read-all');
      bellState.items.forEach((n) => { n.isRead = true; });
      renderBell();
    },
    'open-note': async (el) => {
      bellState.open = false;
      await markRead(el.dataset.id).catch(() => {});
      renderBell();
    },
  },
});
document.addEventListener('click', (e) => {
  if (bellState.open && !e.target.closest('#bell')) { bellState.open = false; renderBell(); }
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && bellState.open) { bellState.open = false; renderBell(); $('#bell button')?.focus(); }
});
window.addEventListener('podesk:notifications', loadBell);

// ---------- global wiring ----------
bind($('#userbox'), {
  click: { logout: () => { signOut(); } },
});
$('#menu').addEventListener('click', () => {
  const open = document.body.classList.toggle('nav-open');
  $('#menu').setAttribute('aria-expanded', String(open));
});
$('#nav').addEventListener('click', (e) => { if (e.target.closest('a')) document.body.classList.remove('nav-open'); });

export function signOut(message) {
  session.clear();
  invalidate();
  clearInterval(bellState.timer);
  bellState.items = [];
  bellState.open = false;
  renderShell();
  if (message) toast(message, 'info');
  go('/login');
}

window.addEventListener('podesk:unauthorized', () => signOut('Your session has expired. Please sign in again.'));
window.addEventListener('podesk:signed-in', () => {
  loadBell();
  clearInterval(bellState.timer);
  bellState.timer = setInterval(loadBell, 60_000);
});
window.addEventListener('hashchange', route);

if (session.valid) window.dispatchEvent(new Event('podesk:signed-in'));
route();
