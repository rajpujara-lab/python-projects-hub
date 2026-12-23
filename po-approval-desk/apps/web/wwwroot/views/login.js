import { api } from '../lib/api.js';
import { html, render } from '../lib/html.js';
import { session } from '../lib/session.js';
import { bind, field, run, toastError, formObj } from '../lib/ui.js';

const DEMO = [
  ['ram.requester', 'Requester · Engineering'], ['sita.requester', 'Requester · Operations'],
  ['hari.dept', 'Dept approver · ENG'], ['gita.dept', 'Dept approver · OPS'],
  ['fiona.finance', 'Finance approver'], ['faisal.finance', 'Finance approver'],
  ['pooja.procurement', 'Procurement officer'], ['prakash.procurement', 'Procurement officer'],
  ['ishan.it', 'IT reviewer'], ['anil.auditor', 'Auditor'], ['admin', 'Administrator'],
  ['himal.vendor', 'Vendor · Himal Office'], ['everest.vendor', 'Vendor · Everest IT'], ['annapurna.vendor', 'Vendor · Annapurna'],
];

export default async function login({ root, go, setTitle }) {
  setTitle('Sign in');
  render(root, html`<div class="login-wrap">
    <section class="card"><h1>Sign in</h1>
      <p class="muted">PO Approval Desk — procure-to-pay workflow.</p>
      <form data-submit="login" class="form-grid" style="grid-template-columns:1fr">
        ${field({ label: 'Email', name: 'email', type: 'email', required: true, autocomplete: 'username', value: '' })}
        ${field({ label: 'Password', name: 'password', type: 'password', required: true, autocomplete: 'current-password' })}
        <p class="form-error" role="alert" hidden></p>
        <button class="btn btn-primary" type="submit">Sign in</button>
      </form></section>
    <section class="card"><h2>Demo accounts</h2>
      <p class="muted">Password for all demo users: <code>Passw0rd!</code>. Click an account to sign in instantly.</p>
      <div class="demo-grid">${DEMO.map(([u, d]) => html`<button type="button" class="demo-btn" data-act="demo" data-user="${u}@podesk.local"><strong>${u}</strong><small>${d}</small></button>`)}</div>
    </section></div>`);

  const err = root.querySelector('.form-error');

  async function signIn(email, password) {
    err.hidden = true;
    const res = await api.login(email, password).catch((e) => { err.textContent = e.display || e.message; err.hidden = false; throw e; });
    session.set(res);
    window.dispatchEvent(new Event('podesk:signed-in'));
    const next = sessionStorage.getItem('podesk.next');
    sessionStorage.removeItem('podesk.next');
    location.hash = next && !next.startsWith('#/login') ? next : '#/';
  }

  bind(root, {
    submit: {
      login: (f) => run(f, async () => {
        const v = formObj(f);
        await signIn(v.email.trim().toLowerCase(), v.password).catch(() => {});
      }),
    },
    click: {
      demo: (el) => run(el, () => signIn(el.dataset.user, 'Passw0rd!').catch(toastError)),
    },
  });
}