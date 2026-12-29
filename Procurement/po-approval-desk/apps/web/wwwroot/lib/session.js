const TOKEN = 'podesk.token';
const USER = 'podesk.user';
const EXP = 'podesk.exp';

export const ROLE_LABELS = {
  requester: 'Requester', dept_approver: 'Department approver', finance_approver: 'Finance approver',
  procurement_officer: 'Procurement officer', vendor_user: 'Vendor', auditor: 'Auditor',
  it_reviewer: 'IT reviewer', admin: 'Administrator',
};

export const session = {
  get token() { return sessionStorage.getItem(TOKEN); },
  get user() {
    try { return JSON.parse(sessionStorage.getItem(USER) || 'null'); } catch { return null; }
  },
  get valid() {
    const exp = sessionStorage.getItem(EXP);
    return !!this.token && !!this.user && (!exp || new Date(exp) > new Date());
  },
  set(login) {
    sessionStorage.setItem(TOKEN, login.token);
    sessionStorage.setItem(USER, JSON.stringify(login.user));
    const exp = String(login.expiresAt);
    sessionStorage.setItem(EXP, /Z|[+-]\d\d:\d\d$/.test(exp) ? exp : `${exp}Z`);
  },
  clear() {
    sessionStorage.removeItem(TOKEN);
    sessionStorage.removeItem(USER);
    sessionStorage.removeItem(EXP);
  },
};

export const roles = () => session.user?.roles ?? [];
export const hasRole = (...r) => roles().some((x) => r.includes(x));
export const isMe = (id) => !!id && session.user?.id === id;

export const CREATORS = ['requester', 'dept_approver', 'procurement_officer', 'finance_approver', 'it_reviewer'];
export const APPROVERS = ['dept_approver', 'finance_approver', 'procurement_officer', 'it_reviewer', 'admin'];

// roles: visible only to these roles (omit = everyone); not: hidden when every role of the user is listed
export const NAV = [
  { path: '/', label: 'Dashboard', icon: '▦' },
  { path: '/requisitions', label: 'Requisitions', icon: '✎', not: ['vendor_user'] },
  { path: '/approvals', label: 'Approval inbox', icon: '✔', roles: APPROVERS },
  { path: '/vendors', label: 'Vendors', icon: '⌂' },
  { path: '/rfqs', label: 'RFQs', icon: '⚖', roles: ['procurement_officer', 'vendor_user', 'finance_approver', 'auditor', 'admin'] },
  { path: '/purchase-orders', label: 'Purchase orders', icon: '▤' },
  { path: '/invoices', label: 'Invoices', icon: '₨', roles: ['vendor_user', 'procurement_officer', 'finance_approver', 'auditor', 'admin'] },
  { path: '/admin', label: 'Finance & admin', icon: '⚙', roles: ['admin', 'finance_approver', 'auditor', 'procurement_officer', 'dept_approver', 'it_reviewer'] },
  { path: '/audit', label: 'Audit log', icon: '☰', roles: ['auditor', 'admin', 'finance_approver'] },
  { path: '/outbox', label: 'Outbox monitor', icon: '✉', roles: ['admin', 'auditor'] },
  { path: '/state-machines', label: 'State machines', icon: '⇄' },
];

export function navFor() {
  return NAV.filter((n) => (!n.roles || hasRole(...n.roles)) && (!n.not || !roles().every((r) => n.not.includes(r))));
}
