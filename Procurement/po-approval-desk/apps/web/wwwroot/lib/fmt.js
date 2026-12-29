import { html, raw } from './html.js';
import { ROLE_LABELS } from './session.js';

const hasTz = (s) => /(Z|[+-]\d\d:?\d\d)$/.test(s);

// The API serialises UTC instants; values without an offset are treated as UTC.
export function toDate(v) {
  if (!v) return null;
  if (v instanceof Date) return v;
  const s = String(v);
  const d = new Date(s.includes('T') && !hasTz(s) ? `${s}Z` : s);
  return Number.isNaN(d.getTime()) ? null : d;
}

export const dt = (v) => {
  const d = toDate(v);
  return d ? d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '—';
};

// Date-only fields are stored as midnight UTC and shown without timezone shift.
export const day = (v) => {
  const d = toDate(v);
  return d ? d.toLocaleDateString(undefined, { dateStyle: 'medium', timeZone: 'UTC' }) : '—';
};

export const num = (n, max = 3) => (n == null || n === '' ? '—' : Number(n).toLocaleString(undefined, { maximumFractionDigits: max }));
export const money = (n, cur = '') => {
  if (n == null || n === '') return '—';
  const s = Number(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return cur ? `${s} ${cur}` : s;
};
export const pct = (n) => (n == null ? '—' : `${num(n, 2)}%`);

// <input type=datetime-local> value for a Date (local time)
export function toLocalInput(d) {
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}
export const localInputToIso = (v) => (v ? new Date(v).toISOString() : null);
// date-only input -> midnight UTC so the calendar day never shifts
export const dateInputToIso = (v) => (v ? `${v}T00:00:00Z` : null);
export const isoToDateInput = (v) => {
  const d = toDate(v);
  return d ? d.toISOString().slice(0, 10) : '';
};

export const label = (s) => {
  const t = String(s ?? '').replace(/_/g, ' ');
  return t.charAt(0).toUpperCase() + t.slice(1);
};

export const roleName = (r) => ROLE_LABELS[r] || label(r);

export const fileSize = (n) => (n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(2)} MB`);

const TONES = {
  ok: ['approved', 'matched', 'paid', 'acknowledged', 'awarded', 'fully_received', 'applied', 'sent', 'ready_to_pay', 'active'],
  warn: ['submitted', 'pending', 'changes_requested', 'partially_received', 'waiting', 'open', 'pending_approval'],
  bad: ['rejected', 'exception', 'cancelled', 'dead_letter', 'suspended', 'lost', 'withdrawn'],
  info: ['draft', 'issued', 'po_issued', 'in_app', 'email'],
};

export function badge(status) {
  const s = String(status ?? '');
  const tone = Object.keys(TONES).find((t) => TONES[t].includes(s)) || 'neutral';
  return html`<span class="badge badge-${tone}">${label(s)}</span>`;
}

export const shortId = (id) => (id ? String(id).slice(0, 8) : '—');

export function dueInfo(dueAt, pending = true) {
  const d = toDate(dueAt);
  if (!d) return raw('');
  const late = pending && d < new Date();
  return html`<span class="${late ? 'text-bad' : 'muted'}">${late ? 'Overdue · ' : 'Due '}${dt(d)}</span>`;
}
