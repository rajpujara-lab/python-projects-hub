"""Transaction engine: every money movement is an atomic, versioned account update + immutable
transaction row + balanced GL journal.

Concurrency: each unit of work runs in `db.tx` (exclusive writer lock) and the balance update is
additionally guarded by an optimistic `version` check, so the same code is safe on engines with
row-level locking (`SELECT ... FOR UPDATE`).
"""
import uuid

from . import compliance, db, events, fx, ledger
from .accounts import get_account
from .compliance import audit
from .errors import CBSError

CASH, DEPOSITS, BILLS_PAYABLE = "1000", "2000", "2300"
DEPOSIT_GL = ledger.DEPOSIT_GL
MAX_AMOUNT = 1_000_000_000_00


def new_ref():
    return uuid.uuid4().hex[:12].upper()


def parse_amount(amount):
    try:
        minor = db.to_minor(amount)
    except Exception:
        raise CBSError("Invalid amount")
    if minor <= 0:
        raise CBSError("Amount must be positive")
    if minor > MAX_AMOUNT:
        raise CBSError("Amount too large")
    return minor


def require_operable(account, allow_term=False):
    if account["status"] != "ACTIVE":
        raise CBSError(f"Account {account['number']} is {account['status']}", 403)
    if account["type"] in ("FIXED_DEPOSIT", "RECURRING_DEPOSIT") and not allow_term:
        raise CBSError("Operation not allowed on term deposit accounts", 400)


def post_entry(conn, account_id, txn_type, amount, channel, ref, narrative="", credit=True):
    """Move money on one account and record the transaction row (inside the caller's tx)."""
    acct = conn.execute("SELECT balance, version, currency, customer_id, number FROM accounts WHERE id = ?",
                        (account_id,)).fetchone()
    new_balance = acct["balance"] + amount if credit else acct["balance"] - amount
    if new_balance < 0:
        raise CBSError("Insufficient funds", 422)
    cur = conn.execute("UPDATE accounts SET balance = ?, version = version + 1 WHERE id = ? AND version = ?",
                       (new_balance, account_id, acct["version"]))
    if cur.rowcount != 1:
        raise CBSError("Concurrent modification, please retry", 409)
    base = fx.to_base(conn, acct["currency"], amount)
    conn.execute(
        """INSERT INTO transactions (ref, account_id, type, direction, amount, currency, base_amount,
                                     balance_after, channel, narrative, business_date)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (ref, account_id, txn_type, "CR" if credit else "DR", amount, acct["currency"], base, new_balance,
         channel, narrative, db.business_date(conn).isoformat()))
    events.publish(conn, "transaction.posted", {
        "ref": ref, "account": acct["number"], "type": txn_type, "direction": "CR" if credit else "DR",
        "amount": db.to_major(amount), "currency": acct["currency"], "balance": db.to_major(new_balance)},
        customer_id=acct["customer_id"])
    compliance.monitor(conn, account_id, ref, txn_type, base)
    return new_balance


def _result(ref, balance):
    return {"ref": ref, "balance": db.to_major(balance)}


def deposit(conn, number, amount, channel="BRANCH", narrative="Cash deposit"):
    minor = parse_amount(amount)
    with db.tx(conn):
        account = get_account(conn, number)
        require_operable(account)
        ref = new_ref()
        balance = post_entry(conn, account["id"], "DEPOSIT", minor, channel, ref, narrative, credit=True)
        ledger.post(conn, ref, [(CASH, minor, 0), (DEPOSITS, 0, minor)], narrative, account["currency"])
        audit(conn, channel, "DEPOSIT", f"ref={ref} account={number} amount={minor}")
    return _result(ref, balance)


def withdraw(conn, number, amount, channel="BRANCH", narrative="Cash withdrawal"):
    minor = parse_amount(amount)
    with db.tx(conn):
        account = get_account(conn, number)
        require_operable(account)
        compliance.check_limits(conn, account, channel, fx.to_base(conn, account["currency"], minor))
        ref = new_ref()
        balance = post_entry(conn, account["id"], "WITHDRAWAL", minor, channel, ref, narrative, credit=False)
        ledger.post(conn, ref, [(DEPOSITS, minor, 0), (CASH, 0, minor)], narrative, account["currency"])
        audit(conn, channel, "WITHDRAWAL", f"ref={ref} account={number} amount={minor}")
    return _result(ref, balance)


def transfer(conn, from_number, to_number, amount, channel="BRANCH", narrative="Fund transfer"):
    minor = parse_amount(amount)
    if from_number == to_number:
        raise CBSError("Cannot transfer to the same account")
    with db.tx(conn):
        source = get_account(conn, from_number)
        target = get_account(conn, to_number)
        require_operable(source)
        require_operable(target)
        if source["currency"] != target["currency"]:
            raise CBSError("Currency mismatch; use the FX conversion API for cross-currency movements")
        compliance.check_limits(conn, source, channel, fx.to_base(conn, source["currency"], minor))
        ref = new_ref()
        balance = post_entry(conn, source["id"], "TRANSFER_OUT", minor, channel, ref,
                             f"{narrative} to {to_number}", credit=False)
        post_entry(conn, target["id"], "TRANSFER_IN", minor, channel, ref,
                   f"{narrative} from {from_number}", credit=True)
        ledger.post(conn, ref, [(DEPOSITS, minor, 0), (DEPOSITS, 0, minor)], narrative, source["currency"])
        audit(conn, channel, "TRANSFER", f"ref={ref} {from_number}->{to_number} amount={minor}")
    return _result(ref, balance)


def pay_bill(conn, number, amount, biller_code, biller_ref, channel="WEB", narrative=None):
    minor = parse_amount(amount)
    if not biller_code or not biller_ref:
        raise CBSError("biller_code and biller_ref are required")
    with db.tx(conn):
        account = get_account(conn, number)
        require_operable(account)
        compliance.check_limits(conn, account, channel, fx.to_base(conn, account["currency"], minor))
        ref = new_ref()
        balance = post_entry(conn, account["id"], "BILL_PAYMENT", minor, channel, ref,
                             narrative or f"Bill {biller_code}/{biller_ref}", credit=False)
        ledger.post(conn, ref, [(DEPOSITS, minor, 0), (BILLS_PAYABLE, 0, minor)], "Bill payment",
                    account["currency"])
        audit(conn, channel, "BILL_PAYMENT", f"ref={ref} account={number} biller={biller_code} amount={minor}")
    return _result(ref, balance)
