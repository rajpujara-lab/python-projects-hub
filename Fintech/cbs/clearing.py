"""Clearing & settlement hooks for interbank payments (stand-in for RTGS/NEFT/ACH connectors)."""
from . import compliance, db, fx, ledger
from .accounts import get_account, get_account_by_id
from .compliance import audit
from .errors import CBSError
from .transactions import CASH, DEPOSITS, new_ref, parse_amount, post_entry, require_operable

CLEARING = "1200"


def outward_payment(conn, number, amount, beneficiary_bank, beneficiary_account, channel="WEB"):
    """Debit the customer now and park the funds in clearing until the network settles."""
    minor = parse_amount(amount)
    if not beneficiary_bank or not beneficiary_account:
        raise CBSError("beneficiary_bank and beneficiary_account are required")
    with db.tx(conn):
        account = get_account(conn, number)
        require_operable(account)
        compliance.check_limits(conn, account, channel, fx.to_base(conn, account["currency"], minor))
        ref = new_ref()
        post_entry(conn, account["id"], "CLEARING_OUT", minor, channel, ref,
                   f"To {beneficiary_bank}/{beneficiary_account}", credit=False)
        ledger.post(conn, ref, [(DEPOSITS, minor, 0), (CLEARING, 0, minor)], "Outward clearing", account["currency"])
        conn.execute(
            """INSERT INTO clearing (ref, account_id, amount, beneficiary_bank, beneficiary_account)
               VALUES (?, ?, ?, ?, ?)""",
            (ref, account["id"], minor, beneficiary_bank, beneficiary_account),
        )
        audit(conn, channel, "CLEARING_INITIATED", f"ref={ref} account={number} amount={minor}")
    return {"ref": ref, "status": "PENDING", "amount": db.to_major(minor)}


def _pending(conn, ref):
    row = conn.execute("SELECT * FROM clearing WHERE ref = ?", (ref,)).fetchone()
    if row is None:
        raise CBSError("Clearing item not found", 404)
    if row["status"] != "PENDING":
        raise CBSError(f"Clearing item already {row['status']}", 409)
    return dict(row)


def settle(conn, ref, channel="SYSTEM"):
    """Network confirmed settlement: clear the clearing account against cash."""
    with db.tx(conn):
        item = _pending(conn, ref)
        ccy = get_account_by_id(conn, item["account_id"])["currency"]
        ledger.post(conn, ref, [(CLEARING, item["amount"], 0), (CASH, 0, item["amount"])], "Clearing settled", ccy)
        conn.execute("UPDATE clearing SET status = 'SETTLED' WHERE ref = ?", (ref,))
        audit(conn, channel, "CLEARING_SETTLED", f"ref={ref}")
    return {"ref": ref, "status": "SETTLED"}


def reject(conn, ref, channel="SYSTEM"):
    """Network rejected the payment: return the funds to the customer."""
    with db.tx(conn):
        item = _pending(conn, ref)
        ccy = get_account_by_id(conn, item["account_id"])["currency"]
        post_entry(conn, item["account_id"], "CLEARING_REVERSAL", item["amount"], channel, ref,
                   "Clearing rejected", credit=True)
        ledger.post(conn, ref, [(CLEARING, item["amount"], 0), (DEPOSITS, 0, item["amount"])],
                    "Clearing reversal", ccy)
        conn.execute("UPDATE clearing SET status = 'REJECTED' WHERE ref = ?", (ref,))
        audit(conn, channel, "CLEARING_REJECTED", f"ref={ref}")
    return {"ref": ref, "status": "REJECTED"}


def inward_credit(conn, number, amount, remitter_bank, channel="SYSTEM"):
    """Incoming payment from the clearing house credited to a customer account."""
    minor = parse_amount(amount)
    with db.tx(conn):
        account = get_account(conn, number)
        require_operable(account)
        ref = new_ref()
        balance = post_entry(conn, account["id"], "CLEARING_IN", minor, channel, ref,
                             f"From {remitter_bank}", credit=True)
        ledger.post(conn, ref, [(CLEARING, minor, 0), (DEPOSITS, 0, minor)], "Inward clearing", account["currency"])
        audit(conn, channel, "CLEARING_INWARD", f"ref={ref} account={number} amount={minor}")
    return {"ref": ref, "balance": db.to_major(balance)}
