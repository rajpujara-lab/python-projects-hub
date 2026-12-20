"""Maker-checker (four-eyes) workflow.

A maker submits an action; a different user holding the CHECKER role approves or rejects it.
Approval executes the action atomically in the checker's transaction.
"""
import json

from . import db, events
from .compliance import audit
from .errors import CBSError

HIGH_VALUE_BASE = 500_000_00  # transfers at/above this (base-currency minor units) need approval


def needs_approval(conn, currency, minor) -> bool:
    from . import fx
    return fx.to_base(conn, currency, minor) >= HIGH_VALUE_BASE


def _handlers():
    from . import clearing, loans, products, transactions
    return {
        "TRANSFER": (lambda c, p, r: transactions.transfer(
            c, p["from_account"], p["to_account"], p["amount"], p["channel"], p["narrative"]), None),
        "CLEARING_OUT": (lambda c, p, r: clearing.outward_payment(
            c, p["account_number"], p["amount"], p["beneficiary_bank"], p["beneficiary_account"], p["channel"]), None),
        "LOAN_APPROVAL": (lambda c, p, r: loans.disburse(c, p["loan_id"], r["maker_channel"]),
                          lambda c, p, r: loans.mark_rejected(c, p["loan_id"])),
        "RATE_CHANGE": (lambda c, p, r: products.set_rate(c, p["code"], p["rate"], p["effective_from"],
                                                          r["maker"], r["id"]), None),
    }


def _view(row):
    out = dict(row)
    out["payload"] = json.loads(out["payload"])
    out["result"] = json.loads(out["result"]) if out["result"] else None
    return out


def submit(conn, action, payload, maker, channel="BRANCH"):
    if action not in _handlers():
        raise CBSError(f"Unknown approval action {action}", 500)
    with db.tx(conn):
        cur = conn.execute("INSERT INTO approvals (action, payload, maker, maker_channel) VALUES (?, ?, ?, ?)",
                           (action, json.dumps(payload), maker, channel))
        audit(conn, channel, "APPROVAL_REQUESTED", f"approval={cur.lastrowid} action={action}")
        events.publish(conn, "approval.requested", {"approval_id": cur.lastrowid, "action": action, "maker": maker})
    return get(conn, cur.lastrowid)


def get(conn, approval_id):
    row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
    if row is None:
        raise CBSError("Approval not found", 404)
    return _view(row)


def list_approvals(conn, status=None):
    sql, args = "SELECT * FROM approvals", ()
    if status:
        sql, args = sql + " WHERE status = ?", (status.upper(),)
    return [_view(r) for r in conn.execute(sql + " ORDER BY id DESC LIMIT 200", args).fetchall()]


def decide(conn, approval_id, checker, approve, comment="", channel="BRANCH"):
    with db.tx(conn):
        row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
        if row is None:
            raise CBSError("Approval not found", 404)
        if row["status"] != "PENDING":
            raise CBSError(f"Approval already {row['status']}", 409)
        if row["maker"] == checker:
            raise CBSError("Maker cannot approve their own request", 403)
        payload = json.loads(row["payload"])
        execute, on_reject = _handlers()[row["action"]]
        result = None
        if approve:
            try:
                with db.tx(conn):
                    result = execute(conn, payload, row)
                status = "APPROVED"
            except CBSError as exc:  # business rule failed at execution time (e.g. insufficient funds)
                status, result = "FAILED", {"error": exc.message}
                if on_reject:
                    on_reject(conn, payload, row)
        else:
            status = "REJECTED"
            if on_reject:
                on_reject(conn, payload, row)
        conn.execute("UPDATE approvals SET status = ?, checker = ?, comment = ?, result = ?, "
                     "decided_at = CURRENT_TIMESTAMP WHERE id = ?",
                     (status, checker, comment, json.dumps(result, default=str) if result is not None else None,
                      approval_id))
        audit(conn, channel, f"APPROVAL_{status}", f"approval={approval_id} action={row['action']} maker={row['maker']}")
        events.publish(conn, "approval.decided", {"approval_id": approval_id, "action": row["action"],
                                                  "status": status, "maker": row["maker"], "checker": checker})
    return get(conn, approval_id)
