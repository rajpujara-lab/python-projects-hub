import { html, render } from '../lib/html.js';
import { meta } from '../lib/lookups.js';
import { badge, label } from '../lib/fmt.js';
import { pageHeader, card } from '../lib/ui.js';

export default async function stateMachines({ root, setTitle }) {
  setTitle('State machines');
  const m = await meta();
  render(root, html`${pageHeader('State machines', { subtitle: 'Every status change on the server goes through these tables; anything else is rejected with an invalid_state_transition error.' })}
    <div class="sm-grid">${Object.entries(m.stateMachines).map(([name, map]) => card(label(name), html`<div class="table-wrap"><table class="sm"><thead><tr><th>From</th><th>Allowed next states</th></tr></thead><tbody>
      ${Object.entries(map).map(([from, to]) => html`<tr><td>${badge(from)}</td><td>${to.length ? to.map((t) => html`<span class="arrow" aria-hidden="true">→</span>${badge(t)} `) : html`<span class="terminal">terminal state</span>`}</td></tr>`)}</tbody></table></div>`))}</div>`);
}
