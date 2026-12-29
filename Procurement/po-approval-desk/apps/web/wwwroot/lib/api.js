import { session } from './session.js';

export const API_BASE = (window.PODESK_API || 'http://localhost:5200').replace(/\/$/, '');
const ROOT = `${API_BASE}/api/v1`;

export class ApiError extends Error {
  constructor(status, problem, fallback) {
    const code = problem?.code;
    super(problem?.detail || problem?.title || fallback || `Request failed (${status})`);
    this.status = status;
    this.code = code;
    this.problem = problem;
    this.errors = problem?.errors;
  }

  // Human-readable message including field validation errors and recovery hints.
  get display() {
    let msg = this.message;
    if (this.errors && typeof this.errors === 'object') {
      const lines = Object.entries(this.errors).map(([k, v]) => `${k}: ${[].concat(v).join(' ')}`);
      if (lines.length) msg = `${msg} — ${lines.join('; ')}`;
    }
    if (this.status === 409 && ['concurrent_update', 'stale_version', 'version_conflict'].includes(this.code)) {
      msg += ' Please reload the page to get the latest version and try again.';
    } else if (this.status === 409 && /version|stale|modified/i.test(this.message)) {
      msg += ' The record may have changed — reload and retry.';
    }
    return msg;
  }
}

// One Idempotency-Key per logical action (method + path + body). The key is reused if the same action is
// retried (double click, network failure) and dropped as soon as the server gave a definitive answer.
const pendingKeys = new Map();

function idempotencyKey(sig) {
  if (!pendingKeys.has(sig)) pendingKeys.set(sig, crypto.randomUUID());
  return pendingKeys.get(sig);
}

async function parseProblem(res) {
  const text = await res.text();
  try { return JSON.parse(text); } catch { return text ? { detail: text.slice(0, 300) } : null; }
}

async function request(method, path, { query, body, form, accept } = {}) {
  const url = new URL(`${ROOT}${path}`);
  if (query) {
    for (const [k, v] of Object.entries(query)) {
      if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, v);
    }
  }
  const headers = {};
  if (session.token) headers.Authorization = `Bearer ${session.token}`;
  if (accept) headers.Accept = accept;
  let payload;
  if (form) payload = form;
  else if (body !== undefined) { payload = JSON.stringify(body); headers['Content-Type'] = 'application/json'; }

  let sig;
  if (method === 'POST' && session.token) {
    const bodySig = form ? [...form.entries()].map(([k, v]) => `${k}=${v instanceof File ? `${v.name}:${v.size}:${v.lastModified}` : v}`).join('&') : payload ?? '';
    sig = `${path}|${bodySig}`;
    headers['Idempotency-Key'] = idempotencyKey(sig);
  }

  let res;
  try {
    res = await fetch(url, { method, headers, body: payload });
  } catch {
    throw new ApiError(0, null, `Cannot reach the API at ${API_BASE}. Check that it is running (the request can be retried safely).`);
  }
  if (sig && res.status < 500 && !(res.status === 409 && res.headers.get('Retry-After'))) pendingKeys.delete(sig);
  if (res.status === 401 && session.token) {
    session.clear();
    window.dispatchEvent(new Event('podesk:unauthorized'));
  }
  if (!res.ok) throw new ApiError(res.status, await parseProblem(res));
  return res;
}

async function json(method, path, opts) {
  const res = await request(method, path, opts);
  if (res.status === 204) return null;
  const text = await res.text();
  return text ? JSON.parse(text) : null;
}

export const api = {
  get: (path, query) => json('GET', path, { query }),
  post: (path, body) => json('POST', path, { body: body ?? {} }),
  put: (path, body) => json('PUT', path, { body }),
  del: (path) => json('DELETE', path),
  upload: (path, file) => {
    const form = new FormData();
    form.append('file', file);
    return json('POST', path, { form });
  },
  async blob(path) {
    const res = await request('GET', path);
    return { blob: await res.blob(), type: res.headers.get('Content-Type') || '' };
  },
  async login(email, password) {
    const res = await fetch(`${ROOT}/auth/login`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email, password }),
    }).catch(() => { throw new ApiError(0, null, `Cannot reach the API at ${API_BASE}.`); });
    if (!res.ok) throw new ApiError(res.status, await parseProblem(res));
    return res.json();
  },
};

export function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export function openBlob(blob, { print = false } = {}) {
  const url = URL.createObjectURL(blob);
  const w = window.open(url, '_blank');
  if (!w) { URL.revokeObjectURL(url); throw new Error('The browser blocked the pop-up. Allow pop-ups for this site and try again.'); }
  if (print) w.addEventListener('load', () => { try { w.print(); } catch { /* user can print manually */ } });
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
