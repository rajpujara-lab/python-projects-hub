import { api, saveBlob } from '../lib/api.js';
import { html, render } from '../lib/html.js';
import { isMe, hasRole } from '../lib/session.js';
import { badge, money, num, day, dt, fileSize } from '../lib/fmt.js';
import { decide, decisionButtons } from '../lib/approval.js';
import { bind, pageHeader, card, kv, table, timeline, toast, askText, run } from '../lib/ui.js';

const MAX_BYTES = 2 * 1024 * 1024;

export default async function requisitionDetail({ root, params, setTitle, reload }) {
  const id = params.id;
  const pr = await api.get(`/requisitions/${id}`);
  setTitle(pr.number);
  const owner = isMe(pr.requesterId);
  const editable = ['draft', 'changes_requested'].includes(pr.status);
  const [inbox, pos] = await Promise.all([
    api.get('/approvals/inbox').catch(() => []),
    ['po_issued', 'partially_received', 'closed'].includes(pr.status) && !hasRole('vendor_user') ? api.get('/purchase-orders').catch(() => []) : [],
  ]);
  const mySteps = inbox.filter((s) => s.subjectId === pr.id);
  const po = pos.find((p) => p.prId === pr.id);

  const actions = html`
    ${owner && editable ? html`<a class="btn" href="#/requisitions/${pr.id}/edit">Edit</a><button type="button" class="btn btn-primary" data-act="submit">${pr.status === 'draft' ? 'Submit for approval' : 'Resubmit'}</button>` : ''}
    ${owner && ['draft', 'submitted', 'changes_requested', 'approved'].includes(pr.status) ? html`<button type="button" class="btn btn-danger" data-act="cancel">Cancel requisition</button>` : ''}
    ${hasRole('procurement_officer') && pr.status === 'approved' ? html`<a class="btn" href="#/rfqs/new?prId=${pr.id}">Create RFQ</a><a class="btn btn-primary" href="#/purchase-orders/new?prId=${pr.id}">Issue PO</a>` : ''}
    ${po ? html`<a class="btn btn-primary" href="#/purchase-orders/${po.id}">Open ${po.number}</a>` : ''}`;

  render(root, html`${pageHeader(html`${pr.number} ${badge(pr.status)}`, { subtitle: pr.title, back: { href: '/requisitions', label: 'Requisitions' }, actions })}
    ${pr.status === 'changes_requested' && owner ? html`<div class="alert alert-info">Approvers requested changes. Review the comments below, edit the requisition and resubmit.</div>` : ''}
    ${mySteps.length ? card('Awaiting your decision', html`${mySteps.map((s) => html`<p>${s.approverRole.replace(/_/g, ' ')} · stage ${s.stage}</p>${decisionButtons(s)}`)}`) : ''}
    ${card('Details', html`${kv([
      ['Requester', pr.requesterName], ['Cost center', pr.costCenterCode], ['Category', pr.category],
      ['Total', money(pr.totalAmount, pr.currency)],
      ['Total (NPR)', pr.totalBase == null ? '—' : money(pr.totalBase, 'NPR')],
      ['FX rate locked', pr.fxRate == null ? '—' : num(pr.fxRate, 6)],
      ['Needed by', day(pr.neededBy)], ['Created', dt(pr.createdAt)], ['Submitted', dt(pr.submittedAt)],
      ['Approval round', pr.approvalRound || '—'], ['Version', pr.version],
    ])}
      <h3>Justification</h3><p>${pr.justification}</p>`)}
    ${card('Lines', table([
      { h: '#', cell: (l) => l.lineNo }, { h: 'Description', cell: (l) => l.description, cls: 'wrap' },
      { h: 'Type', cell: (l) => l.itemType }, { h: 'Qty', num: true, cell: (l) => num(l.quantity) }, { h: 'UoM', cell: (l) => l.uom },
      { h: 'Unit price', num: true, cell: (l) => money(l.estimatedUnitPrice) }, { h: 'Line total', num: true, cell: (l) => money(l.lineTotal) },
    ], pr.lines))}
    ${card('Attachments', html`${table([
      { h: 'File', cell: (a) => a.fileName }, { h: 'Type', cell: (a) => a.contentType },
      { h: 'Size', num: true, cell: (a) => fileSize(a.sizeBytes) }, { h: 'Uploaded', cell: (a) => dt(a.uploadedAt) },
      { h: '', cell: (a) => html`<button type="button" class="btn btn-sm" data-act="download" data-id="${a.id}" data-name="${a.fileName}">Download</button>` },
    ], pr.attachments, { empty: 'No attachments.' })}
      ${owner && editable ? html`<form class="inline-form" data-submit="upload" style="margin-top:.75rem"><div class="field"><label for="att">Add attachment (max 2 MB)</label><input id="att" type="file" name="file" required></div><button class="btn" type="submit">Upload</button></form>` : ''}`)}
    ${card('Approval timeline', timeline(pr.approvals, pr.approvalRound))}`);

  bind(root, {
    click: {
      submit: async () => { await api.post(`/requisitions/${id}/submit`); toast('Submitted for approval.', 'success'); reload(); },
      cancel: async () => {
        const reason = await askText({ title: `Cancel ${pr.number}`, label: 'Reason (optional)', submit: 'Cancel requisition', danger: true, message: 'Reserved budget is released and pending approvals are cancelled.' });
        if (reason === undefined) return;
        await api.post(`/requisitions/${id}/cancel`, { comment: reason || null });
        toast('Requisition cancelled.', 'success');
        reload();
      },
      download: async (el) => {
        const { blob } = await api.blob(`/requisitions/${id}/attachments/${el.dataset.id}`);
        saveBlob(blob, el.dataset.name);
      },
      decide: async (el) => {
        const step = mySteps.find((s) => s.id === el.dataset.step);
        if (await decide(step, el.dataset.action)) reload();
      },
    },
    submit: {
      upload: (f) => run(f, async () => {
        const file = f.file.files[0];
        if (!file) return;
        if (file.size > MAX_BYTES) { toast('The file is larger than the 2 MB limit.', 'error'); return; }
        await api.upload(`/requisitions/${id}/attachments`, file);
        toast('Attachment uploaded.', 'success');
        reload();
      }),
    },
  });
}
