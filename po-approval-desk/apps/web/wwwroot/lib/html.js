// Tiny auto-escaping template helper. Every interpolated value is HTML-escaped unless it is itself
// the result of html`` (or raw() for trusted markup produced by this app).
class Safe {
  constructor(s) { this.s = s; }
  toString() { return this.s; }
}

const ENT = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

export const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ENT[c]);
export const raw = (s) => new Safe(String(s));
export const isSafe = (v) => v instanceof Safe;

function val(v) {
  if (v == null || v === false || v === true) return '';
  if (v instanceof Safe) return v.s;
  if (Array.isArray(v)) return v.map(val).join('');
  return esc(v);
}

export function html(strings, ...values) {
  let out = strings[0];
  for (let i = 0; i < values.length; i++) out += val(values[i]) + strings[i + 1];
  return new Safe(out);
}

export function render(el, safe) {
  el.innerHTML = safe instanceof Safe ? safe.s : esc(safe);
}

// Renders attributes from an object: {required:true, min:1, 'data-x':'y'}
export function attrs(obj = {}) {
  return raw(Object.entries(obj)
    .filter(([, v]) => v !== false && v != null)
    .map(([k, v]) => (v === true ? ` ${esc(k)}` : ` ${esc(k)}="${esc(v)}"`))
    .join(''));
}
