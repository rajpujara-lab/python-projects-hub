import { api } from '../lib/api.js';
import { html, render } from '../lib/html.js';
import { hasRole } from '../lib/session.js';
import { badge, money, num, day, roleName, dateInputToIso, isoToDateInput } from '../lib/fmt.js';
import { meta, costCenters, departments, invalidate } from '../lib/lookups.js';
import { bind, field, card, table, toast, dialog, confirmBox, formObj, run } from '../lib/ui.js';

const canEdit = () => hasRole('admin', 'finance_approver');

// ---------- budgets ----------
export async function budgets({ host, reload }) {
  const [list, ccs] = await Promise.all([api.get('/budgets'), costCenters()]);
  const barPct = (v, b) => Math.max(0, Math.min(100, b.allocated ? (v / b.allocated) * 100 : 0));
  render(host, html`${card('Budgets', html`
    <div class="legend"><span><i style="background:#5b7fe0"></i>Committed (POs)</span><span><i style="background:#f2b84b"></i>Reserved (approved PRs)</span><span><i style="background:#5cc48a"></i>Available</span></div>
    ${table([
      { h: 'Cost center', cell: (b) => html`<strong>${b.costCenterCode}</strong>` }, { h: 'Budget', cell: (b) => b.name },
      { h: 'Period', cell: (b) => `${day(b.startDate)} – ${day(b.endDate)}` },
      { h: 'Allocated', num: true, cell: (b) => money(b.allocated) }, { h: 'Reserved', num: true, cell: (b) => money(b.reserved) },
      { h: 'Committed', num: true, cell: (b) => money(b.committed) }, { h: 'Available', num: true, cell: (b) => html`<strong class="${b.available < 0 ? 'text-bad' : ''}">${money(b.available)}</strong>` },
      { h: 'Utilisation', cell: (b) => html`<div class="bar${b.available < 0 ? ' over' : ''}" role="img" aria-label="${num(100 - barPct(b.available, b), 1)}% used">
        <i class="b-committed" style="width:${barPct(b.committed, b)}%"></i><i class="b-reserved" style="width:${barPct(b.reserved, b)}%"></i><i class="b-avail" style="width:${barPct(Math.max(b.available, 0), b)}%"></i></div>` },
    ], list, { empty: 'No budgets defined.' })}`, { actions: canEdit() ? html`<button type="button" class="btn btn-sm btn-primary" data-act="add">Add budget</button>` : '' })}`);
  const yr = new Date().getFullYear();
  bind(host, {
    click: {
      add: async () => {
        const ok = await dialog({
          title: 'Add budget', body: html`<div class="form-grid">
            ${field({ label: 'Cost center', name: 'costCenterId', type: 'select', required: true, options: ccs.map((c) => ({ value: c.id, label: `${c.code} — ${c.name}` })) })}
            ${field({ label: 'Name', name: 'name', required: true, maxlength: 80, value: `FY${yr}` })}
            ${field({ label: 'Start date', name: 'startDate', type: 'date', required: true, value: `${yr}-01-01` })}
            ${field({ label: 'End date', name: 'endDate', type: 'date', required: true, value: `${yr}-12-31` })}
            ${field({ label: 'Allocated (NPR)', name: 'allocated', type: 'number', min: '0.01', step: 'any', required: true })}</div>`,
          onSubmit: (f) => { const x = formObj(f); return api.post('/budgets', { ...x, name: x.name.trim(), startDate: dateInputToIso(x.startDate), endDate: `${x.endDate}T23:59:59Z`, allocated: parseFloat(x.allocated) }); },
        });
        if (ok) { toast('Budget added.', 'success'); reload(); }
      },
    },
  });
}

// ---------- approval rules ----------
const RULE_ROLES = ['dept_approver', 'finance_approver', 'procurement_officer', 'it_reviewer'];

export async function rules({ host, reload }) {
  const [m, depts] = await Promise.all([meta(), departments()]);
  let list = [];
  let loadError = null;
  try { list = await api.get('/approval-rules'); } catch (e) { loadError = e; }
  const edit = canEdit();
  const dname = new Map(depts.map((d) => [d.id, d.name]));
  render(host, html`${card('Approval rules', html`<p class="muted">Rules decide which approvals a requisition needs. Steps with the same stage run in parallel; stages run in order.</p>
    ${loadError ? html`<div class="alert alert-bad" role="alert"><strong>The rule list could not be loaded.</strong> ${loadError.display || loadError.message}</div>` : ''}
    ${loadError ? '' : table([
      { h: 'Stage', cell: (r) => r.stage }, { h: 'Name', cell: (r) => r.name, cls: 'wrap' }, { h: 'Approver role', cell: (r) => roleName(r.approverRole) },
      { h: 'Amount range (NPR)', cell: (r) => `${money(r.minAmount)} – ${r.maxAmount == null ? '∞' : money(r.maxAmount)}` },
      { h: 'Scope', cell: (r) => [r.departmentId && (dname.get(r.departmentId) || 'dept'), r.category].filter(Boolean).join(' · ') || 'All' },
      { h: 'SLA', num: true, cell: (r) => `${r.slaHours} h` }, { h: 'Active', cell: (r) => badge(r.isActive ? 'active' : 'cancelled') },
      ...(edit ? [{ h: '', cell: (r) => html`<div class="btn-row"><button type="button" class="btn btn-sm" data-act="edit" data-id="${r.id}">Edit</button><button type="button" class="btn btn-sm btn-danger" data-act="del" data-id="${r.id}">Delete</button></div>` }] : []),
    ], list, { empty: 'No approval rules defined.' })}`, { actions: edit ? html`<button type="button" class="btn btn-sm btn-primary" data-act="add">Add rule</button>` : '' })}`);

  const form = (r = {}) => html`<div class="form-grid">
    ${field({ label: 'Name', name: 'name', required: true, maxlength: 120, value: r.name, wide: true })}
    ${field({ label: 'Approver role', name: 'approverRole', type: 'select', required: true, value: r.approverRole, options: RULE_ROLES.map((x) => ({ value: x, label: roleName(x) })) })}
    ${field({ label: 'Stage', name: 'stage', type: 'number', min: 1, max: 20, required: true, value: r.stage ?? 1 })}
    ${field({ label: 'Min amount (NPR)', name: 'minAmount', type: 'number', min: 0, step: 'any', required: true, value: r.minAmount ?? 0 })}
    ${field({ label: 'Max amount (NPR)', name: 'maxAmount', type: 'number', min: 0, step: 'any', value: r.maxAmount ?? '', help: 'Blank = no upper limit' })}
    ${field({ label: 'Department', name: 'departmentId', type: 'select', value: r.departmentId || '', options: [{ value: '', label: 'Any department' }, ...depts.map((d) => ({ value: d.id, label: d.name }))] })}
    ${field({ label: 'Category', name: 'category', type: 'select', value: r.category || '', options: [{ value: '', label: 'Any category' }, ...m.categories] })}
    ${field({ label: 'SLA (hours)', name: 'slaHours', type: 'number', min: 1, max: 720, required: true, value: r.slaHours ?? 24 })}
    ${field({ label: 'Active', name: 'isActive', type: 'checkbox', value: r.isActive ?? true })}</div>`;
  const body = (f) => {
    const x = formObj(f);
    return { name: x.name.trim(), approverRole: x.approverRole, stage: parseInt(x.stage, 10), minAmount: parseFloat(x.minAmount), maxAmount: x.maxAmount === '' ? null : parseFloat(x.maxAmount),
      departmentId: x.departmentId || null, category: x.category || null, slaHours: parseInt(x.slaHours, 10), isActive: f.isActive.checked };
  };

  bind(host, {
    click: {
      add: async () => {
        if (await dialog({ title: 'Add approval rule', wide: true, body: form(), onSubmit: (f) => api.post('/approval-rules', body(f)) })) { toast('Rule added.', 'success'); reload(); }
      },
      edit: async (el) => {
        const r = list.find((x) => x.id === el.dataset.id);
        if (await dialog({ title: 'Edit approval rule', wide: true, body: form(r), onSubmit: (f) => api.put(`/approval-rules/${r.id}`, body(f)) })) { toast('Rule updated.', 'success'); reload(); }
      },
      del: async (el) => {
        const r = list.find((x) => x.id === el.dataset.id);
        if (!await confirmBox('Delete rule', `Delete "${r.name}"? Existing approval steps are not affected.`, 'Delete', true)) return;
        await api.del(`/approval-rules/${r.id}`);
        toast('Rule deleted.', 'success');
        reload();
      },
    },
  });
}

// ---------- settings ----------
export async function settings({ host }) {
  const list = await api.get('/settings');
  const edit = canEdit();
  render(host, card('System settings', html`<p class="muted">Matching tolerances, VAT and workflow thresholds.${edit ? '' : ' Only finance approvers and administrators can change them.'}</p>
    ${table([
      { h: 'Setting', cell: (s) => html`<code>${s.key}</code>` }, { h: 'Description', cell: (s) => s.description || '', cls: 'wrap' },
      { h: 'Value', cell: (s) => html`<form class="inline-form" data-submit="save" data-key="${s.key}"><input aria-label="${s.key}" name="value" value="${s.value}" required style="max-width:140px"${edit ? '' : html` readonly`}>
        ${edit ? html`<button class="btn btn-sm" type="submit">Save</button>` : ''}</form>` },
    ], list)}`));
  bind(host, {
    submit: {
      save: (f) => run(f, async () => {
        await api.put(`/settings/${f.dataset.key}`, { value: f.value.value.trim() });
        invalidate();
        toast(`${f.dataset.key} saved.`, 'success');
      }),
    },
  });
}

// ---------- FX ----------
export async function fx({ host, reload }) {
  const [list, m] = await Promise.all([api.get('/fx-rates'), meta()]);
  const edit = canEdit();
  render(host, html`${card('FX rates to NPR', html`<p class="muted">Requisitions lock the latest rate effective at submission time. Base currency: ${m.baseCurrency}.</p>
    ${table([{ h: 'Currency', cell: (r) => r.currency }, { h: 'Rate to NPR', num: true, cell: (r) => num(r.rateToBase, 6) }, { h: 'Effective', cell: (r) => day(r.effectiveDate) }], list, { empty: 'No FX rates.' })}`)}
    ${edit ? card('Add / update a rate', html`<form class="inline-form" data-submit="save">
      ${field({ label: 'Currency', name: 'currency', type: 'select', required: true, options: m.currencies.filter((c) => c !== m.baseCurrency) })}
      ${field({ label: 'Rate to NPR', name: 'rateToBase', type: 'number', min: '0.000001', step: 'any', required: true })}
      ${field({ label: 'Effective date', name: 'effectiveDate', type: 'date', required: true, value: isoToDateInput(new Date()) })}
      <button class="btn btn-primary" type="submit">Save rate</button></form>`) : ''}`);
  bind(host, {
    submit: {
      save: (f) => run(f, async () => {
        await api.post('/fx-rates', { currency: f.currency.value, rateToBase: parseFloat(f.rateToBase.value), effectiveDate: dateInputToIso(f.effectiveDate.value) });
        toast('FX rate saved.', 'success');
        reload();
      }),
    },
  });
}
