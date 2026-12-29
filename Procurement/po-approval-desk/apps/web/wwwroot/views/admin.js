import { html, render } from '../lib/html.js';
import { hasRole } from '../lib/session.js';
import { pageHeader, tabs } from '../lib/ui.js';

const FIN = ['admin', 'finance_approver', 'auditor', 'procurement_officer', 'dept_approver'];
const APPROVERS = ['admin', 'dept_approver', 'finance_approver', 'procurement_officer', 'it_reviewer'];

const TABS = [
  { id: 'budgets', label: 'Budgets', roles: FIN, load: () => import('./admin-finance.js').then((m) => m.budgets) },
  { id: 'rules', label: 'Approval rules', load: () => import('./admin-finance.js').then((m) => m.rules) },
  { id: 'settings', label: 'Settings', load: () => import('./admin-finance.js').then((m) => m.settings) },
  { id: 'fx', label: 'FX rates', load: () => import('./admin-finance.js').then((m) => m.fx) },
  { id: 'org', label: 'Departments & cost centers', load: () => import('./admin-org.js').then((m) => m.org) },
  { id: 'delegations', label: 'Delegations', roles: APPROVERS, load: () => import('./admin-org.js').then((m) => m.delegations) },
  { id: 'users', label: 'Users', roles: ['admin'], load: () => import('./admin-org.js').then((m) => m.users) },
];

export default async function admin(ctx) {
  const { root, query, setTitle } = ctx;
  setTitle('Finance & admin');
  const visible = TABS.filter((t) => !t.roles || hasRole(...t.roles));
  const current = visible.find((t) => t.id === query.tab) || visible[0];
  render(root, html`${pageHeader('Finance & administration', { subtitle: 'Budgets, approval rules, tolerances, FX rates, organisation and users.' })}
    ${tabs(visible, current.id, (id) => `#/admin?tab=${id}`)}<div id="tab"></div>`);
  const host = root.querySelector('#tab');
  const fn = await current.load();
  await fn({ ...ctx, host });
}
