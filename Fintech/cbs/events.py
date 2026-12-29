"""Transactional outbox + notification dispatch (email / SMS / webhook).

`publish` writes the event in the same DB transaction as the business change, so an event exists
if and only if the change committed. `dispatch` expands events into notifications and delivers
them with retries; delivery happens outside any DB transaction.
"""
import hashlib
import hmac
import json
import logging
import secrets
import urllib.request
from urllib.parse import urlparse

from . import db
from .errors import CBSError

log = logging.getLogger("cbs.events")
MAX_ATTEMPTS = 5

# event type -> (subject, body) sent to the customer on SMS (+ email when an address is on file)
CUSTOMER_TEMPLATES = {
    "transaction.posted": ("Transaction alert",
                           "{type} {amount} {currency} on account {account}. Balance: {balance} {currency}."),
    "statement.ready": ("Your statement is ready",
                        "Statement for account {account} ({period_start} to {period_end}) is available."),
    "loan.disbursed": ("Loan disbursed", "Your loan {loan_id} of {amount} {currency} has been disbursed."),
    "loan.late_fee": ("Late payment fee",
                      "Instalment {installment_no} of loan {loan_id} is overdue; late fee {fee} {currency} applied."),
    "standing_instruction.failed": ("Standing instruction failed",
                                    "Standing instruction {si_id} failed after retries: {message}"),
    "deposit.matured": ("Deposit matured", "Deposit {account} matured. {payout} {currency} credited."),
}


class _Safe(dict):
    def __missing__(self, key):
        return "?"


def publish(conn, event_type, payload, customer_id=None):
    conn.execute("INSERT INTO events (event_type, customer_id, payload) VALUES (?, ?, ?)",
                 (event_type, customer_id, json.dumps(payload, default=str)))


def add_webhook(conn, url, event_types="*", secret=None):
    parsed = urlparse(url or "")
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise CBSError("Webhook url must be http(s)")
    secret = secret or secrets.token_hex(16)
    with db.tx(conn):
        cur = conn.execute("INSERT INTO webhook_subscriptions (url, secret, event_types) VALUES (?, ?, ?)",
                           (url, secret, event_types or "*"))
    return {"id": cur.lastrowid, "url": url, "event_types": event_types or "*", "secret": secret}


def _expand(conn, batch):
    with db.tx(conn):
        events = conn.execute("SELECT * FROM events WHERE processed = 0 ORDER BY id LIMIT ?", (batch,)).fetchall()
        hooks = conn.execute("SELECT * FROM webhook_subscriptions WHERE active = 1").fetchall()
        for ev in events:
            payload = json.loads(ev["payload"])
            template = CUSTOMER_TEMPLATES.get(ev["event_type"])
            if template and ev["customer_id"]:
                cust = conn.execute("SELECT phone, email FROM customers WHERE id = ?",
                                    (ev["customer_id"],)).fetchone()
                subject, body = template[0], template[1].format_map(_Safe(payload))
                targets = [("SMS", cust["phone"])] + ([("EMAIL", cust["email"])] if cust["email"] else [])
                for channel, recipient in targets:
                    conn.execute("INSERT INTO notifications (event_id, channel, recipient, subject, body) "
                                 "VALUES (?, ?, ?, ?, ?)", (ev["id"], channel, recipient, subject, body))
            for hook in hooks:
                types = hook["event_types"].split(",")
                if "*" in types or ev["event_type"] in types:
                    body = json.dumps({"id": ev["id"], "type": ev["event_type"],
                                       "created_at": ev["created_at"], "data": payload})
                    conn.execute("INSERT INTO notifications (event_id, channel, recipient, webhook_id, subject, body) "
                                 "VALUES (?, 'WEBHOOK', ?, ?, ?, ?)",
                                 (ev["id"], hook["url"], hook["id"], ev["event_type"], body))
            conn.execute("UPDATE events SET processed = 1 WHERE id = ?", (ev["id"],))
    return len(events)


def _log_sender(conn, n):
    log.info("[%s] to=%s subject=%s body=%s", n["channel"], n["recipient"], n["subject"], n["body"])


def _webhook_sender(conn, n):
    hook = conn.execute("SELECT secret FROM webhook_subscriptions WHERE id = ?", (n["webhook_id"],)).fetchone()
    body = n["body"].encode()
    signature = hmac.new(hook["secret"].encode(), body, hashlib.sha256).hexdigest()
    req = urllib.request.Request(n["recipient"], data=body, method="POST", headers={
        "Content-Type": "application/json", "X-CBS-Signature": signature, "X-CBS-Event": n["subject"] or ""})
    with urllib.request.urlopen(req, timeout=5):
        pass  # urllib raises for non-2xx


DEFAULT_SENDERS = {"EMAIL": _log_sender, "SMS": _log_sender, "WEBHOOK": _webhook_sender}


def dispatch(conn, senders=None, batch=200):
    """Expand new events into notifications and deliver pending ones. Safe to run concurrently."""
    senders = {**DEFAULT_SENDERS, **(senders or {})}
    expanded = _expand(conn, batch)
    pending = conn.execute("SELECT * FROM notifications WHERE status = 'PENDING' ORDER BY id LIMIT ?",
                           (batch,)).fetchall()
    sent = failed = 0
    for n in pending:
        try:
            senders[n["channel"]](conn, n)
            error = None
        except Exception as exc:  # delivery errors must never break the pipeline
            error = str(exc)[:200] or exc.__class__.__name__
        with db.tx(conn):
            if error is None:
                conn.execute("UPDATE notifications SET status = 'SENT', attempts = attempts + 1, "
                             "sent_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'PENDING'", (n["id"],))
                sent += 1
            else:
                status = "FAILED" if n["attempts"] + 1 >= MAX_ATTEMPTS else "PENDING"
                conn.execute("UPDATE notifications SET status = ?, attempts = attempts + 1, last_error = ? "
                             "WHERE id = ?", (status, error, n["id"]))
                failed += status == "FAILED"
    return {"events_expanded": expanded, "sent": sent, "failed": failed}


def list_notifications(conn, limit=100):
    rows = conn.execute("SELECT id, event_id, channel, recipient, subject, status, attempts, last_error "
                        "FROM notifications ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]
