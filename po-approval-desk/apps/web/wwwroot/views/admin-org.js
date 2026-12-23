import { api } from '../lib/api.js';
import { html, render } from '../lib/html.js';
import { hasRole, isMe, ROLE_LABELS } from '../lib/session.js';
import { badge, dt, money, localInputToIso, toLocalInput } from '../lib/fmt.js';
import { meta, users as loadUsers, departments, costCenters, vendors as loadVendors, invalidate } from '../lib/lookups.js';
import { bind, field, card, table, toast, dialog, confirmBox, formObj, run } from '../lib/ui.js';

// ---------- departments & cost centers ----------
export async function org({ host, reload }) {
  const [depts, ccs] = await Promise.all([departments(), costCenters()]);
  const admin = hasRole('admin');
  const dname = new Map(depts.map((d) => [d.id, `${d.code} — ${d.name}`]));
  render(host, html`<div class="grid-2">
    ${card('Departments', table([{ h: 'Code', cell: (d) => d.code }, { h: 'Name', cell: (d) => d.name }], depts, { empty: 'No departments.' }),
      { actions: admin ? html`<button type="button" class="btn btn-sm btn-primary" data-act="add-dept">Add department</button>` : '' })}
    ${card('Cost centers', table([{ h: 'Code', cell: (c) => c.code }, { h: 'Name', cell: (c) => c.name }, { h: 'Department', cell: (c) => dname.get(c.departmentId) || '—' }], ccs, { empty: 'No cost centers.' }),
      { actions: admin ? html`<button type="button" class="btn btn-sm btn-primary" data-act="add-cc">Add cost center</button>` : '' })}</div>`);
  bind(host, {
    click: {
      'add-dept': async () => {
        const ok = await dialog({
          title: 'Add department', body: html`${field({ label: 'Code', name: 'code', required: true, maxlength: 20 })}${field({ label: 'Name', name: 'name', required: true, maxlength: 120 })}`,
          onSubmit: (f) => api.post('/departments', { code: f.code.value.trim().toUpperCase(), name: f.name.value.trim() }),
        });
        if (ok) { invalidate('dept'); toast('Department added.', 'success'); reload(); }
      },
      'add-cc': async () => {
        const ok = await dialog({
          title: 'Add cost center', body: html`${field({ label: 'Code', name: 'code', required: true, maxlength: 20 })}${field({ label: 'Name', name: 'name', required: true, maxlength: 120 })}
            ${field({ label: 'Department', name: 'departmentId', type: 'select', required: true, options: depts.map((d) => ({ value: d.id, label: `${d.code} — ${d.name}` })) })}`,
          onSubmit: (f) => api.post('/cost-centers', { code: f.code.value.trim().toUpperCase(), name: f.name.value.trim(), departmentId: f.departmentId.value }),
        });
        if (ok) { invalidate('cc'); toast('Cost center added.', 'success'); reload(); }
      },
    },
  });
}

// ---------- delegations ----------
export async function delegations({ host, reload }) {
  const [list, people] = await Promise.all([api.get('/delegations'), loadUsers()]);
  const now = new Date();
  const status = (d) => (d.revokedAt ? 'revoked' : new Date(`${d.endsAt}Z`) < now ? 'expired' : new Date(`${d.startsAt}Z`) > now ? 'pending' : 'active');
  const admin = hasRole('admin');
  const soon = new Date(Date.now() + 86400000);
  const delegates = people.filter((u) => u.isActive && !isMe(u.id) && !u.roles.includes('vendor_user'));

  render(host, html`${card('Delegations', html`<p class="muted">Delegate your approvals to a colleague while you are away. They decide on your behalf during the period; separation-of-duties rules still apply.</p>
    ${table([
      { h: 'From', cell: (d) => d.fromName }, { h: 'To', cell: (d) => d.toName }, { h: 'Starts', cell: (d) => dt(d.startsAt) }, { h: 'Ends', cell: (d) => dt(d.endsAt) },
      { h: 'Reason', cell: (d) => d.reason || '', cls: 'wrap' }, { h: 'Status', cell: (d) => badge(status(d)) },
      { h: '', cell: (d) => ((isMe(d.fromUserId) || admin) && !d.revokedAt && status(d) !== 'expired' ? html`<button type="button" class="btn btn-sm btn-danger" data-act="revoke" data-id="${d.id}">Revoke</button>` : '') },
    ], list, { empty: 'No delegations.' })}`)}
    ${card('Delegate my approvals', html`<form class="inline-form" data-submit="create">
      ${field({ label: 'Delegate to', name: 'toUserId', type: 'select', required: true, options: [{ value: '', label: 'Select…' }, ...delegates.map((u) => ({ value: u.id, label: `${u.displayName} (${u.roles.map((r) => ROLE_LABELS[r] || r).join(', ')})` }))] })}
      ${field({ label: 'From', name: 'startsAt', type: 'datetime-local', required: true, value: toLocalInput(now) })}
      ${field({ label: 'Until', name: 'endsAt', type: 'datetime-local', required: true, value: toLocalInput(soon) })}
      ${field({ label: 'Reason', name: 'reason' })}
      <button class="btn btn-primary" type="submit">Create delegation</button></form>`)}`);

  bind(host, {
    click: {
      revoke: async (el) => {
        if (!await confirmBox('Revoke delegation', 'The delegate will immediately lose access to your approvals.', 'Revoke', true)) return;
        await api.post(`/delegations/${el.dataset.id}/revoke`);
        toast('Delegation revoked.', 'success');
        reload();
      },
    },
    submit: {
      create: (f) => run(f, async () => {
        await api.post('/delegations', { toUserId: f.toUserId.value, startsAt: localInputToIso(f.startsAt.value), endsAt: localInputToIso(f.endsAt.value), reason: f.reason.value.trim() || null });
        toast('Delegation created.', 'success');
        reload();
      }),
    },
  });
}

// ---------- users (admin) ----------
export async function users({ host, reload }) {
  const [list, depts, m, vendorList] = await Promise.all([loadUsers(), departments(), meta(), loadVendors()]);
  const dname = new Map(depts.map((d) => [d.id, d.code]));
  const vname = new Map(vendorList.map((v) => [v.id, v.name]));
  const roleBoxes = (sel = []) => html`<fieldset class="field-wide"><legend>Roles</legend><div class="check-list">${m.roles.map((r) => html`<label><input type="checkbox" name="roles" value="${r}"${sel.includes(r) ? html` checked` : ''}> ${ROLE_LABELS[r] || r}</label>`)}</div></fieldset>`;
  const deptField = (v) => field({ label: 'Department', name: 'departmentId', type: 'select', value: v || '', options: [{ value: '', label: '— none —' }, ...depts.map((d) => ({ value: d.id, label: `${d.code} — ${d.name}` }))] });
  const roleVals = (f) => [...f.querySelectorAll('[name=roles]:checked')].map((c) => c.value);

  render(host, card('Users', table([
    { h: 'Name', cell: (u) => html`<strong>${u.displayName}</strong><div class="muted">${u.email}</div>` },
    { h: 'Roles', cell: (u) => html`${u.roles.map((r) => html`<span class="chip">${ROLE_LABELS[r] || r}</span>`)}`, cls: 'wrap' },
    { h: 'Department', cell: (u) => dname.get(u.departmentId) || '—' }, { h: 'Vendor', cell: (u) => vname.get(u.vendorId) || '—' },
    { h: 'Approval limit', num: true, cell: (u) => (u.approvalLimit == null ? '—' : money(u.approvalLimit)) }, { h: 'Active', cell: (u) => badge(u.isActive ? 'active' : 'suspended') },
    { h: '', cell: (u) => html`<button type="button" class="btn btn-sm" data-act="edit" data-id="${u.id}">Edit</button>` },
  ], list), { actions: html`<button type="button" class="btn btn-sm btn-primary" data-act="add">Add user</button>` }));

  bind(host, {
    click: {
      add: async () => {
        const ok = await dialog({
          title: 'Add user', wide: true, body: html`<div class="form-grid">
            ${field({ label: 'Email', name: 'email', type: 'email', required: true })}${field({ label: 'Display name', name: 'displayName', required: true, maxlength: 120 })}
            ${field({ label: 'Initial password', name: 'password', type: 'password', required: true, minlength: 8, autocomplete: 'new-password' })}
            ${deptField('')}
            ${field({ label: 'Vendor (for vendor users)', name: 'vendorId', type: 'select', options: [{ value: '', label: '— none —' }, ...vendorList.map((v) => ({ value: v.id, label: v.name }))] })}
            ${field({ label: 'Approval limit (NPR)', name: 'approvalLimit', type: 'number', min: 0, step: 'any' })}${roleBoxes()}</div>`,
          onSubmit: (f) => {
            const roles = roleVals(f);
            if (!roles.length) throw new Error('Select at least one role.');
            const x = formObj(f);
            return api.post('/users', { email: x.email.trim(), displayName: x.displayName.trim(), password: x.password, roles, departmentId: x.departmentId || null, vendorId: x.vendorId || null, approvalLimit: x.approvalLimit ? parseFloat(x.approvalLimit) : null });
          },
        });
        if (ok) { invalidate('users'); toast('User created.', 'success'); reload(); }
      },
      edit: async (el) => {
        const u = list.find((x) => x.id === el.dataset.id);
        const ok = await dialog({
          title: `Edit ${u.displayName}`, wide: true, body: html`<div class="form-grid">${deptField(u.departmentId)}
            ${field({ label: 'Approval limit (NPR)', name: 'approvalLimit', type: 'number', min: 0, step: 'any', value: u.approvalLimit ?? '' })}
            ${field({ label: 'Active', name: 'isActive', type: 'checkbox', value: u.isActive })}${roleBoxes(u.roles)}</div>`,
          onSubmit: (f) => {
            const roles = roleVals(f);
            if (!roles.length) throw new Error('Select at least one role.');
            return api.put(`/users/${u.id}`, { roles, departmentId: f.departmentId.value || null, approvalLimit: f.approvalLimit.value ? parseFloat(f.approvalLimit.value) : null, isActive: f.isActive.checked });
          },
        });
        if (ok) { invalidate('users'); toast('User updated.', 'success'); reload(); }
      },
    },
  });
}
