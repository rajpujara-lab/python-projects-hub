"""Standing instructions and scheduled payments, with a retry queue for insufficient funds.

Each occurrence of an instruction is one row in `si_executions` (unique per instruction + due date),
so processing is idempotent. A failed attempt for insufficient funds is re-queued for the next day
until `max_retries` is exhausted, after which it is marked FAILED and the customer is notified.
"""
from datetime import date, timedelta

from . import db, events, loans, transactions
from .accounts import get_account, get_account_by_id
from .compliance import audit
from .dates import add_months
from .errors import CBSError

KINDS = ("TRANSFER", "BILL_PAYMENT", "LOAN_REPAYMENT")
FREQUENCIES = ("ONCE", "DAILY", "WEEKLY", "MONTHLY")
RETRY_INTERVAL_DAYS = 1


def _occurrence(start: date, frequency: str, n: int) -> date:
    if frequency == "DAILY":
        return start + timedelta(days=n)
    if frequency == "WEEKLY":
        return start + timedelta(days=7 * n)
    if frequency == "MONTHLY":
        return add_months(start, n)
    return start


def create(conn, customer_id, source_account, kind, frequency, amount=None, start_date=None, end_date=None,
           target_account=None, biller_code=None, biller_ref=None, loan_id=None, max_retries=3, channel="WEB"):
    if kind not in KINDS or frequency not in FREQUENCIES:
        raise CBSError(f"kind must be one of {KINDS} and frequency one of {FREQUENCIES}")
    if not isinstance(max_retries, int) or not 0 <= max_retries <= 10:
        raise CBSError("max_retries must be between 0 and 10")
    try:
        start = date.fromisoformat(start_date) if start_date else None
        end = date.fromisoformat(end_date) if end_date else None
    except ValueError:
        raise CBSError("Dates must be YYYY-MM-DD")
    with db.tx(conn):
        today = db.business_date(conn)
        start = start or today
        if start < today:
            raise CBSError("start_date cannot be in the past")
        if end and end < start:
            raise CBSError("end_date cannot precede start_date")
        source = get_account(conn, source_account)
        if source["customer_id"] != customer_id:
            raise CBSError("Source account does not belong to the customer", 403)
        minor = 0
        if kind == "LOAN_REPAYMENT":
            loan = loans.get_loan(conn, loan_id or 0)
            if loan["customer_id"] != customer_id or loan["status"] != "DISBURSED":
                raise CBSError("Loan not found or not active for this customer", 404)
        else:
            minor = transactions.parse_amount(amount)
            if kind == "TRANSFER":
                get_account(conn, target_account or "")
            elif not biller_code or not biller_ref:
                raise CBSError("biller_code and biller_ref are required")
        cur = conn.execute(
            """INSERT INTO standing_instructions (customer_id, source_account_id, kind, frequency, amount,
                   target_account, biller_code, biller_ref, loan_id, start_date, end_date, next_run_date, max_retries)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (customer_id, source["id"], kind, frequency, minor, target_account, biller_code, biller_ref, loan_id,
             start.isoformat(), end.isoformat() if end else None, start.isoformat(), max_retries))
        audit(conn, channel, "SI_CREATED", f"si={cur.lastrowid} kind={kind} freq={frequency}")
    return get(conn, cur.lastrowid)


def get(conn, si_id):
    row = conn.execute("SELECT * FROM standing_instructions WHERE id = ?", (si_id,)).fetchone()
    if row is None:
        raise CBSError("Standing instruction not found", 404)
    return dict(row)


def executions(conn, si_id):
    get(conn, si_id)
    return [dict(r) for r in conn.execute("SELECT * FROM si_executions WHERE si_id = ? ORDER BY id", (si_id,))]


def cancel(conn, si_id, channel="WEB"):
    with db.tx(conn):
        si = get(conn, si_id)
        if si["status"] != "ACTIVE":
            raise CBSError(f"Instruction is {si['status']}", 409)
        conn.execute("UPDATE standing_instructions SET status = 'CANCELLED', next_run_date = NULL WHERE id = ?", (si_id,))
        conn.execute("UPDATE si_executions SET status = 'CANCELLED' WHERE si_id = ? AND status = 'PENDING'", (si_id,))
        audit(conn, channel, "SI_CANCELLED", f"si={si_id}")
    return get(conn, si_id)


def _enqueue_due(conn, as_of):
    n = 0
    for si in conn.execute("SELECT * FROM standing_instructions WHERE status = 'ACTIVE' AND next_run_date <= ?",
                           (as_of.isoformat(),)).fetchall():
        start = date.fromisoformat(si["start_date"])
        end = date.fromisoformat(si["end_date"]) if si["end_date"] else None
        due = date.fromisoformat(si["next_run_date"])
        occurrences = si["occurrences"]
        while due <= as_of:  # catch up on every missed occurrence
            cur = conn.execute("INSERT OR IGNORE INTO si_executions (si_id, due_date, scheduled_for) VALUES (?, ?, ?)",
                               (si["id"], due.isoformat(), as_of.isoformat()))
            n += cur.rowcount
            occurrences += 1
            if si["frequency"] == "ONCE":
                due = None
                break
            due = _occurrence(start, si["frequency"], occurrences)
            if end and due > end:
                due = None
                break
        status = "ACTIVE" if due else "COMPLETED"
        conn.execute("UPDATE standing_instructions SET occurrences = ?, next_run_date = ?, status = ? WHERE id = ?",
                     (occurrences, due.isoformat() if due else None, status, si["id"]))
    return n


class _SkipItem(Exception):
    """Queued item no longer applicable (not a failure)."""


def _run_one(conn, si):
    source = get_account_by_id(conn, si["source_account_id"])
    if si["kind"] == "TRANSFER":
        return transactions.transfer(conn, source["number"], si["target_account"], db.to_major(si["amount"]),
                                     "SYSTEM", f"Standing instruction {si['id']}")["ref"]
    if si["kind"] == "BILL_PAYMENT":
        return transactions.pay_bill(conn, source["number"], db.to_major(si["amount"]), si["biller_code"],
                                     si["biller_ref"], "SYSTEM")["ref"]
    return loans.repay_next_installment(conn, si["loan_id"], "SYSTEM")["ref"]


def process_due(conn, as_of):
    """Enqueue due occurrences, then attempt every queued item that is scheduled for today or earlier."""
    summary = {"enqueued": 0, "succeeded": 0, "retried": 0, "failed": 0}
    with db.tx(conn):
        summary["enqueued"] = _enqueue_due(conn, as_of)
    queue = conn.execute(
        "SELECT e.id, e.si_id, e.attempt, e.due_date FROM si_executions e WHERE e.status = 'PENDING' "
        "AND e.scheduled_for <= ? ORDER BY e.id", (as_of.isoformat(),)).fetchall()
    for item in queue:
        si = get(conn, item["si_id"])
        status, ref, message = "SUCCESS", None, None
        try:
            with db.tx(conn):
                if si["kind"] == "LOAN_REPAYMENT" and loans.get_loan(conn, si["loan_id"])["status"] != "DISBURSED":
                    raise _SkipItem
                ref = _run_one(conn, si)
        except _SkipItem:
            status, message = "CANCELLED", "Loan no longer active"
        except CBSError as exc:
            message = exc.message
            if exc.status == 422 and item["attempt"] < si["max_retries"]:
                status = "PENDING"  # insufficient funds: retry later
            else:
                status = "FAILED"
        with db.tx(conn):
            attempt = item["attempt"] + (status != "SUCCESS" and status != "CANCELLED")
            retry_on = (as_of + timedelta(days=RETRY_INTERVAL_DAYS)).isoformat()
            conn.execute("UPDATE si_executions SET status = ?, attempt = ?, ref = ?, message = ?, "
                         "scheduled_for = CASE WHEN ? = 'PENDING' THEN ? ELSE scheduled_for END WHERE id = ?",
                         (status, attempt, ref, message, status, retry_on, item["id"]))
            if status == "SUCCESS":
                summary["succeeded"] += 1
            elif status == "PENDING":
                summary["retried"] += 1
            elif status == "FAILED":
                summary["failed"] += 1
                events.publish(conn, "standing_instruction.failed", {"si_id": si["id"], "message": message,
                                                                      "due_date": item["due_date"]},
                               customer_id=si["customer_id"])
    return summary
