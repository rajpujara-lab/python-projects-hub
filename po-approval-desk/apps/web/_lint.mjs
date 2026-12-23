import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
globalThis.window = { PODESK_API: 'http://x', dispatchEvent() {}, addEventListener() {}, location: {} };
globalThis.sessionStorage = { getItem() { return null; }, setItem() {}, removeItem() {} };
globalThis.crypto ??= {};
const root = process.argv[2];
const files = [];
(function walk(d) { for (const f of fs.readdirSync(d, { withFileTypes: true })) { const p = path.join(d, f.name); if (f.isDirectory()) walk(p); else if (p.endsWith('.js') && !p.endsWith('app.js')) files.push(p); } })(root);
let bad = 0;
for (const f of files) {
  try { await import(pathToFileURL(f).href); } catch (e) { bad++; console.log('FAIL', path.relative(root, f), e.message); }
  const src = fs.readFileSync(f, 'utf8');
  for (const m of src.matchAll(/^import \{([^}]+)\} from/gm)) {
    for (const name of m[1].split(',').map((s) => s.trim().split(' as ').pop()).filter(Boolean)) {
      const uses = src.split(new RegExp(`\\b${name}\\b`)).length - 1;
      if (uses < 2) console.log('UNUSED', path.relative(root, f), name);
    }
  }
}
console.log(files.length, 'files checked,', bad, 'failed');