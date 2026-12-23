import { html, raw, esc, attrs } from './html.js';
import { ApiError } from './api.js';
import { badge, dt, roleName, money, dueInfo } from './fmt.js';

// ---------- toasts ----------
export function toast(message, kind = 'info', ms = 6000) {
  const host = document.getElementById('toasts');
  const t = document.createElement('div');
  t.className = `toast toast-${kind}`;
  t.setAttribute('role', kind === 'error' ? 'alert' : 'status');
  const text = document.createElement('span');
  text.textContent = message;
  const close = document.createElement('button');
  close.type = 'button';
  close.className = 'toast-close';
  close.setAttribute('aria-label', 'Dismiss');
  close.textContent = '×';
  close.onclick = () => t.remove();
  t.append(text, close);
  host.append(t);
  if (ms) setTimeout(() => t.remove(), kind === 'error' ? Math.max(ms, 9000) : ms);
}

export const errMsg = (e) => (e instanceof ApiError ? e.display : e?.message || String(e));
export const toastError = (e) => toast(errMsg(e), 'error');

// ---------- dialogs ----------
// onSubmit(form) may throw; the error is shown inside the dialog and the dialog stays open.
export function dialog({ title, body, submit = 'Save', danger = false, wide = false, onSubmit }) {
  return new Promise((resolve) => {
    const dlg = document.createElement('dialog');
    dlg.className = `modal${wide ? ' modal-wide' : ''}`;
    dlg.setAttribute('aria-labelledby', 'dlg-title');
    dlg.innerHTML = html`
      <form class="modal-form">
        <header class="modal-head"><h2 id="dlg-title">${title}</h2>
          <button type="button" class="icon-btn" data-close aria-label="Close">×</button></header>
        <div class="modal-body">${body}<p class="form-error" role="alert" hidden></p></div>
        <footer class="modal-foot">
          <button type="button" class="btn" data-close>Cancel</button>
          <button type="submit" class="btn ${danger ? 'btn-danger' : 'btn-primary'}">${submit}</button>
        </footer>
      </form>`.s;
    document.body.append(dlg);
    const form = dlg.querySelector('form');
    const errBox = dlg.querySelector('.form-error');
    let result;
    dlg.addEventListener('click', (e) => { if (e.target.closest('[data-close]')) dlg.close(); });
    dlg.addEventListener('close', () => { dlg.remove(); resolve(result); });
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = form.querySelector('[type=submit]');
      btn.disabled = true;
      errBox.hidden = true;
      try {
        result = (await onSubmit?.(form)) ?? true;
        dlg.close();
      } catch (err) {
        errBox.textContent = errMsg(err);
        errBox.hidden = false;
      } finally {
        btn.disabled = false;
      }
    });
    dlg.showModal();
    dlg.querySelector('input:not([type=hidden]),select,textarea')?.focus();
  });
}

// Prompt for a comment/reason. Resolves to the text, or undefined when cancelled.
export function askText({ title, label: lbl = 'Comment', required = false, submit = 'Confirm', danger = false, message, minLength, value = '', type = 'textarea' }) {
  return dialog({
    title, submit, danger,
    body: html`${message ? html`<p>${message}</p>` : ''}${field({ label: lbl, name: 'text', type, required, minlength: minLength, value, rows: 3 })}`,
    onSubmit: (form) => new FormData(form).get('text')?.toString().trim() ?? '',
  }).then((r) => (r === true ? '' : r));
}

export const confirmBox = (title, message, submit = 'Confirm', danger = false) =>
  dialog({ title, body: html`<p>${message}</p>`, submit, danger, onSubmit: () => true });

// ---------- event binding ----------
// bind(root, {click:{name: fn}, submit:{...}, change:{...}, input:{...}}) using data-act / data-submit / data-change / data-input.
export function bind(root, spec) {
  const ATTR = { click: 'data-act', submit: 'data-submit', change: 'data-change', input: 'data-input' };
  for (const [type, handlers] of Object.entries(spec)) {
    root.addEventListener(type, (ev) => {
      const el = ev.target.closest?.(`[${ATTR[type]}]`);
      if (!el || !root.contains(el)) return;
      const fn = handlers[el.getAttribute(ATTR[type])];
      if (!fn) return;
      if (type === 'click' || type === 'submit') {
        const navLink = type === 'click' && el.tagName === 'A' && (el.getAttribute('href') || '').startsWith('#/');
        if (!navLink) ev.preventDefault();
      }
      if (type === 'click' && el.disabled) return;
      if (type === 'input' || type === 'change') { Promise.resolve(fn(el, ev)).catch(toastError); return; }
      run(el, () => fn(el, ev));
    });
  }
}

export async function run(el, fn) {
  const buttons = el.tagName === 'FORM' ? [...el.querySelectorAll('button[type=submit],button:not([type])')] : [el];
  buttons.forEach((b) => { b.disabled = true; });
  try {
    return await fn();
  } catch (e) {
    toastError(e);
  } finally {
    buttons.forEach((b) => { b.disabled = false; });
  }
}

// ---------- form fields ----------
let uid = 0;
// options: [{value,label}] or [value]; type: text|number|date|textarea|select|checkbox...
export function field({ label: lbl, name, type = 'text', value = '', options, help, required, wide, ...rest }) {
  const id = `f${++uid}`;
  const base = { id, name, required: required || undefined, ...rest };
  let control;
  if (type === 'select') {
    control = html`<select${attrs(base)}>${(options || []).map((o) => {
      const opt = typeof o === 'object' ? o : { value: o, label: o };
      return html`<option value="${opt.value}"${String(opt.value) === String(value) ? raw(' selected') : ''}>${opt.label}</option>`;
    })}</select>`;
  } else if (type === 'textarea') {
    control = html`<textarea${attrs(base)}>${value ?? ''}</textarea>`;
  } else if (type === 'checkbox') {
    control = html`<input type="checkbox"${attrs({ ...base, checked: value ? true : undefined })}>`;
    return html`<div class="field field-check${wide ? ' field-wide' : ''}">${control}<label for="${id}">${lbl}</label>${help ? html`<small>${help}</small>` : ''}</div>`;
  } else {
    control = html`<input type="${type}"${attrs({ ...base, value })}>`;
  }
  return html`<div class="field${wide ? ' field-wide' : ''}"><label for="${id}">${lbl}${required ? html`<span class="req" aria-hidden="true"> *</span>` : ''}</label>${control}${help ? html`<small>${help}</small>` : ''}</div>`;
}

export const opts = (list, { blank, valueKey = 'id', labelFn } = {}) => [
  ...(blank !== undefined ? [{ value: '', label: blank }] : []),
  ...list.map((x) => (typeof x === 'object' ? { value: x[valueKey], label: labelFn ? labelFn(x) : x.name } : { value: x, label: x })),
];

export const formObj = (form) => Object.fromEntries(new FormData(form).entries());

// ---------- layout fragments ----------
export function pageHeader(title, { subtitle, actions, back } = {}) {
  return html`<div class="page-head">
    <div>${back ? html`<a class="back" href="#${back.href}">← ${back.label}</a>` : ''}<h1>${title}</h1>${subtitle ? html`<p class="muted">${subtitle}</p>` : ''}</div>
    <div class="actions">${actions ?? ''}</div></div>`;
}

export const card = (title, body, { actions, cls = '' } = {}) =>
  html`<section class="card ${cls}">${title || actions ? html`<div class="card-head"><h2>${title}</h2><div class="actions">${actions ?? ''}</div></div>` : ''}${body}</section>`;

export const empty = (msg) => html`<p class="empty">${msg}</p>`;
export const loading = () => html`<p class="loading" role="status">Loading…</p>`;
export const kv = (pairs) => html`<dl class="kv">${pairs.map(([k, v]) => html`<div><dt>${k}</dt><dd>${v ?? '—'}</dd></div>`)}</dl>`;

// cols: [{h, cell:(row)=>Safe|string, cls, num}]
export function table(cols, rows, { empty: emptyMsg = 'Nothing to show.', rowAttrs, caption, detail } = {}) {
  if (!rows.length) return empty(emptyMsg);
  return html`<div class="table-wrap"><table>${caption ? html`<caption class="sr-only">${caption}</caption>` : ''}<thead><tr>${cols.map((c) => html`<th scope="col" class="${c.num ? 'num' : ''}">${c.h}</th>`)}</tr></thead>
    <tbody>${rows.map((r) => html`<tr${rowAttrs ? attrs(rowAttrs(r)) : ''}>${cols.map((c) => html`<td class="${c.num ? 'num' : ''} ${c.cls || ''}">${c.cell(r)}</td>`)}</tr>${detail?.(r) ? html`<tr class="detail-row"><td colspan="${cols.length}">${detail(r)}</td></tr>` : ''}`)}</tbody></table></div>`;
}

export function tabs(items, current, hrefFor) {
  return html`<nav class="tabs" aria-label="Sections">${items.map((t) =>
    html`<a href="${hrefFor(t.id)}" class="${t.id === current ? 'active' : ''}"${t.id === current ? raw(' aria-current="page"') : ''}>${t.label}</a>`)}</nav>`;
}

export function pager({ total, offset, size }) {
  const page = Math.floor(offset / size) + 1;
  const pages = Math.max(1, Math.ceil(total / size));
  return html`<div class="pager"><button type="button" class="btn btn-sm" data-act="prev"${page <= 1 ? raw(' disabled') : ''}>← Previous</button>
    <span>Page ${page} of ${pages} · ${total.toLocaleString()} records</span>
    <button type="button" class="btn btn-sm" data-act="next"${page >= pages ? raw(' disabled') : ''}>Next →</button></div>`;
}

// ---------- JSON viewer ----------
function parseMaybe(s) {
  if (s == null || s === '') return undefined;
  try { return JSON.parse(s); } catch { return s; }
}

function tree(v, depth = 0) {
  if (v === null) return '<span class="j-null">null</span>';
  if (typeof v === 'string') return `<span class="j-str">"${esc(v)}"</span>`;
  if (typeof v === 'number') return `<span class="j-num">${v}</span>`;
  if (typeof v === 'boolean') return `<span class="j-bool">${v}</span>`;
  const isArr = Array.isArray(v);
  const entries = isArr ? v.map((x, i) => [i, x]) : Object.entries(v);
  if (!entries.length) return isArr ? '[]' : '{}';
  const inner = entries.map(([k, x]) => `<li><span class="j-key">${esc(k)}</span>: ${tree(x, depth + 1)}</li>`).join('');
  return `<details${depth < 1 ? ' open' : ''}><summary>${isArr ? `Array(${entries.length})` : `{${entries.length}}`}</summary><ul>${inner}</ul></details>`;
}

export function jsonView(text, title) {
  const v = parseMaybe(text);
  if (v === undefined) return html`<div class="json"><h4>${title}</h4><p class="muted">—</p></div>`;
  return html`<div class="json"><h4>${title}</h4><div class="json-tree">${raw(tree(v))}</div></div>`;
}

// Approval timeline grouped by round and stage (steps of one stage run in parallel).
export function timeline(steps, currentRound) {
  if (!steps.length) return empty('No approval steps yet. They are created when the requisition is submitted.');
  const rounds = [...new Set(steps.map((s) => s.round))].sort((a, b) => b - a);
  return html`${rounds.map((r) => {
    const inRound = steps.filter((s) => s.round === r);
    const stages = [...new Set(inRound.map((s) => s.stage))].sort((a, b) => a - b);
    return html`<div class="round"><h3>Round ${r}${r === currentRound ? html` <span class="badge badge-info">current</span>` : html` <span class="badge badge-neutral">superseded</span>`}</h3>
      <ol class="stages">${stages.map((st) => html`<li class="stage"><div class="stage-no">Stage ${st}</div>
        <div class="stage-steps">${inRound.filter((s) => s.stage === st).map((s) => html`<div class="step step-${s.status}">
          <div class="step-top">          <strong>${roleName(s.approverRole)}</strong>${badge(s.status)}</div>
                    ${s.decidedByName ? html`<div>${s.status.replace(/_/g, ' ')} by ${s.decidedByName}${s.onBehalfOf ? ' (delegate)' : ''} · ${dt(s.decidedAt)}</div>` : ''}
          ${s.comment ? html`<blockquote>${s.comment}</blockquote>` : ''}
          ${s.status === 'pending' || s.status === 'waiting' ? html`<div>${dueInfo(s.dueAt, s.status === 'pending')}</div>` : ''}
          ${s.escalationLevel > 0 ? html`<div class="text-warn">⚠ Escalated (level ${s.escalationLevel})${s.escalatedToRole ? html` to ${roleName(s.escalatedToRole)}` : ''}</div>` : ''}
          <div class="muted">${money(s.amountBase)} NPR</div></div>`)}</div></li>`)}</ol></div>`;
  })}`;
}
