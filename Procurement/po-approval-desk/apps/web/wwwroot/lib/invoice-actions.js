import { api } from './api.js';
import { html } from './html.js';
import { askText, dialog, field, toast } from './ui.js';

export const rematch = async (id) => {
  const inv = await api.post(`/invoices/${id}/rematch`);
  toast(inv.status === 'matched' ? 'Invoice now matches the PO and receipts.' : `Re-matched: invoice is ${inv.status.replace(/_/g, ' ')}.`, inv.status === 'matched' ? 'success' : 'info');
  return inv;
};

export async function resolveInvoice(id, resolution) {
  const override = resolution === 'override';
  const ok = await dialog({
    title: override ? 'Override discrepancies' : 'Reject invoice', submit: override ? 'Override and accept' : 'Reject invoice', danger: !override,
    body: html`<p>${override ? 'Accept the invoice despite the discrepancies. The override is audited and finance cannot then also mark it ready to pay.' : 'The vendor will need to submit a corrected invoice.'}</p>
      ${field({ label: 'Reason (required, min 5 characters)', name: 'reason', type: 'textarea', required: true, minlength: 5, rows: 3 })}`,
    onSubmit: (f) => api.post(`/invoices/${id}/resolve`, { resolution, reason: f.reason.value.trim() }),
  });
  if (ok) toast(override ? 'Invoice overridden.' : 'Invoice rejected.', 'success');
  return ok;
}

export async function markReady(id) {
  const inv = await api.post(`/invoices/${id}/ready-to-pay`);
  toast('Invoice marked ready to pay.', 'success');
  return inv;
}

export async function releasePayment(inv) {
  const ref = await askText({
    title: `Release payment for ${inv.number}`, label: 'Payment reference (required)', type: 'text', required: true, submit: 'Release payment',
    message: 'Four-eyes control: payment must be released by someone other than the person who prepared it.',
  });
  if (ref === undefined) return false;
  await api.post(`/invoices/${inv.id}/release-payment`, { paymentReference: ref });
  toast('Payment released.', 'success');
  return true;
}
