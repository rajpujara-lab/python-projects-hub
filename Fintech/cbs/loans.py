"""Lending: application -> maker-checker approval -> disbursement, EMI schedule, daily interest
accrual, late fees after a grace period, repayments, collateral and guarantors."""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from . import approvals, db, events, ledger
from .accounts import get_account, get_account_by_id
from .compliance import audit
from .customers import get_customer, require_verified
from .dates import add_months
from .errors import CBSError
from .transactions import DEPOSITS, new_ref, parse_amount, post_entry, require_operable

LOANS_RECEIVABLE, ACCRUED_RECEIVABLE, INTEREST_INCOME, FEE_INCOME = "1100", "1110", "4000", "4100"
MAX_LOAN = 10_000_000_00
MAX_TERM_MONTHS = 360
PROCESSING_FEE_PCT = Decimal("1")      # percent of principal, charged at disbursement
UNSECURED_LIMIT = 500_000_00           # loans above this need collateral cover or a guarantor
LTV = Decimal("0.7")                   # lendable value of collateral
MIN_LATE_FEE = 5_00
COLLATERAL_TYPES = {"PROPERTY", "VEHICLE", "DEPOSIT_LIEN", "EQUIPMENT", "OTHER"}


def _round(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def build_schedule(principal, annual_rate, term_months, start=None):
    """Equal-instalment (EMI) amortisation. Amounts in minor units; last row absorbs rounding."""
    start = start or date.today()
    monthly = Decimal(str(annual_rate)) / 1200
    if monthly == 0:
        emi = Decimal(principal) / term_months
    else:
        factor = (1 + monthly) ** term_months
        emi = Decimal(principal) * monthly * factor / (factor - 1)
    emi = _round(emi)
    outstanding, rows = principal, []
    for n in range(1, term_months + 1):
        interest = _round(Decimal(outstanding) * monthly)
        principal_due = outstanding if n == term_months else emi - interest
        rows.append({
            "installment_no": n,
            "due_date": add_months(start, n).isoformat(),
            "principal_due": principal_due,
            "interest_due": interest,
        })
        outstanding -= principal_due
    return rows


def _check_security(principal, collaterals, guarantors):
    if principal <= UNSECURED_LIMIT:
        return
    coverage = sum(_round(Decimal(c["value"]) * LTV) for c in collaterals)
    if coverage < principal and not guarantors:
        raise CBSError("Loans above the unsecured limit need collateral covering the principal "
                       "(70% LTV) or at least one guarantor")


def apply_for_loan(conn, customer_id, account_number, amount, annual_rate, term_months, collaterals=None,
                   guarantors=None, grace_days=5, maker="system", channel="BRANCH"):
    """Create a loan application and a maker-checker approval request. Nothing is disbursed yet."""
    principal = parse_amount(amount)
    try:
        rate = Decimal(str(annual_rate))
    except Exception:
        raise CBSError("Invalid annual_rate")
    if not rate.is_finite() or not 0 <= rate <= 60:
        raise CBSError("annual_rate must be between 0 and 60")
    if not isinstance(term_months, int) or not 1 <= term_months <= MAX_TERM_MONTHS:
        raise CBSError(f"term_months must be an integer between 1 and {MAX_TERM_MONTHS}")
    if not isinstance(grace_days, int) or not 0 <= grace_days <= 30:
        raise CBSError("grace_days must be between 0 and 30")
    if principal > MAX_LOAN:
        raise CBSError("Amount exceeds maximum loan size")
    collaterals, guarantors = collaterals or [], guarantors or []
    if not isinstance(collaterals, list) or not isinstance(guarantors, list):
        raise CBSError("collaterals and guarantors must be lists")
    parsed = []
    for c in collaterals:
        ctype = str(c.get("type", "")).upper()
        if ctype not in COLLATERAL_TYPES:
            raise CBSError(f"collateral type must be one of {sorted(COLLATERAL_TYPES)}")
        parsed.append({"type": ctype, "description": c.get("description", ""), "value": parse_amount(c.get("value"))})
    with db.tx(conn):
        require_verified(get_customer(conn, customer_id))
        account = get_account(conn, account_number)
        if account["customer_id"] != customer_id:
            raise CBSError("Disbursement account does not belong to the customer", 403)
        if account["type"] in ("FIXED_DEPOSIT", "RECURRING_DEPOSIT"):
            raise CBSError("Cannot disburse to a term deposit account")
        require_operable(account)
        for g in guarantors:
            if g == customer_id:
                raise CBSError("A customer cannot guarantee their own loan")
            require_verified(get_customer(conn, g))
        _check_security(principal, parsed, guarantors)
        fee = _round(Decimal(principal) * PROCESSING_FEE_PCT / 100)
        cur = conn.execute(
            """INSERT INTO loans (customer_id, account_id, principal, annual_rate, term_months, processing_fee,
                                  grace_days, created_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (customer_id, account["id"], principal, str(rate), term_months, fee, grace_days, maker))
        loan_id = cur.lastrowid
        for c in parsed:
            conn.execute("INSERT INTO loan_collaterals (loan_id, type, description, value) VALUES (?, ?, ?, ?)",
                         (loan_id, c["type"], c["description"], c["value"]))
        for g in guarantors:
            conn.execute("INSERT OR IGNORE INTO loan_guarantors (loan_id, customer_id) VALUES (?, ?)", (loan_id, g))
        approval = approvals.submit(conn, "LOAN_APPROVAL", {"loan_id": loan_id}, maker, channel)
        audit(conn, channel, "LOAN_APPLIED", f"loan={loan_id} amount={principal}")
    loan = get_loan(conn, loan_id)
    loan["approval_id"] = approval["id"]
    return loan


def disburse(conn, loan_id, channel="BRANCH"):
    """Executed by an approved LOAN_APPROVAL: build the schedule, credit the account, book the fee."""
    with db.tx(conn):
        loan = get_loan(conn, loan_id)
        if loan["status"] != "APPLIED":
            raise CBSError(f"Loan is {loan['status']}, cannot disburse", 409)
        require_verified(get_customer(conn, loan["customer_id"]))
        account = get_account_by_id(conn, loan["account_id"])
        require_operable(account)
        today = db.business_date(conn)
        conn.execute("UPDATE loans SET status = 'DISBURSED', disbursed_on = ?, last_accrual_date = ? WHERE id = ?",
                     (today.isoformat(), today.isoformat(), loan_id))
        principal, fee, ccy = loan["principal"], loan["processing_fee"], account["currency"]
        for row in build_schedule(principal, loan["annual_rate"], loan["term_months"], today):
            conn.execute(
                """INSERT INTO loan_schedule (loan_id, installment_no, due_date, principal_due, interest_due)
                   VALUES (?, ?, ?, ?, ?)""",
                (loan_id, row["installment_no"], row["due_date"], row["principal_due"], row["interest_due"]))
        ref = new_ref()
        post_entry(conn, account["id"], "LOAN_DISBURSEMENT", principal, channel, ref, f"Loan {loan_id}", credit=True)
        ledger.post(conn, ref, [(LOANS_RECEIVABLE, principal, 0), (DEPOSITS, 0, principal)],
                    "Loan disbursement", ccy)
        if fee:
            fee_ref = new_ref()
            post_entry(conn, account["id"], "FEE", fee, channel, fee_ref, f"Loan {loan_id} processing fee",
                       credit=False)
            ledger.post(conn, fee_ref, [(DEPOSITS, fee, 0), (FEE_INCOME, 0, fee)], "Loan processing fee", ccy)
        audit(conn, channel, "LOAN_DISBURSED", f"loan={loan_id} ref={ref} amount={principal}")
        events.publish(conn, "loan.disbursed", {"loan_id": loan_id, "amount": db.to_major(principal),
                                                "currency": ccy}, customer_id=loan["customer_id"])
    return get_loan(conn, loan_id)


def mark_rejected(conn, loan_id):
    conn.execute("UPDATE loans SET status = 'REJECTED' WHERE id = ? AND status = 'APPLIED'", (loan_id,))


def get_loan(conn, loan_id):
    row = conn.execute("SELECT * FROM loans WHERE id = ?", (loan_id,)).fetchone()
    if row is None:
        raise CBSError("Loan not found", 404)
    loan = dict(row)
    loan["outstanding_principal"] = conn.execute(
        "SELECT COALESCE(SUM(principal_due), 0) FROM loan_schedule WHERE loan_id = ? AND paid = 0", (loan_id,)
    ).fetchone()[0] if loan["status"] == "DISBURSED" else 0
    oldest = conn.execute("SELECT MIN(due_date) FROM loan_schedule WHERE loan_id = ? AND paid = 0 AND due_date < ?",
                          (loan_id, db.business_date(conn).isoformat())).fetchone()[0]
    loan["days_past_due"] = (db.business_date(conn) - date.fromisoformat(oldest)).days if oldest else 0
    loan["collaterals"] = [dict(r) for r in conn.execute(
        "SELECT id, type, description, value, lien_status FROM loan_collaterals WHERE loan_id = ?", (loan_id,))]
    loan["guarantors"] = [dict(r) for r in conn.execute(
        "SELECT customer_id, status FROM loan_guarantors WHERE loan_id = ?", (loan_id,))]
    return loan


def get_schedule(conn, loan_id):
    get_loan(conn, loan_id)
    rows = conn.execute(
        "SELECT * FROM loan_schedule WHERE loan_id = ? ORDER BY installment_no", (loan_id,)
    ).fetchall()
    return [dict(r) for r in rows]


def accrue_interest(conn, as_of):
    """Daily accrual on outstanding principal (actual/365): Dr accrued receivable, Cr interest income."""
    count = 0
    with db.tx(conn):
        for loan in conn.execute("SELECT * FROM loans WHERE status = 'DISBURSED' AND last_accrual_date < ?",
                                 (as_of.isoformat(),)).fetchall():
            days = (as_of - date.fromisoformat(loan["last_accrual_date"])).days
            outstanding = conn.execute("SELECT COALESCE(SUM(principal_due), 0) FROM loan_schedule "
                                       "WHERE loan_id = ? AND paid = 0", (loan["id"],)).fetchone()[0]
            interest = _round(Decimal(outstanding) * Decimal(loan["annual_rate"]) * days / 36500)
            if interest > 0:
                ccy = get_account_by_id(conn, loan["account_id"])["currency"]
                ledger.post(conn, f"ACCR-{loan['id']}-{as_of.isoformat()}",
                            [(ACCRUED_RECEIVABLE, interest, 0), (INTEREST_INCOME, 0, interest)],
                            "Loan interest accrual", ccy)
                count += 1
            conn.execute("UPDATE loans SET accrued_interest = accrued_interest + ?, last_accrual_date = ? "
                         "WHERE id = ?", (interest, as_of.isoformat(), loan["id"]))
    return count


def assess_late_fees(conn, as_of):
    """Charge a one-off late fee on instalments still unpaid after due date + grace period."""
    count = 0
    with db.tx(conn):
        rows = conn.execute(
            """SELECT s.*, l.grace_days, l.late_fee_pct, l.customer_id, l.account_id FROM loan_schedule s
               JOIN loans l ON l.id = s.loan_id
               WHERE l.status = 'DISBURSED' AND s.paid = 0 AND s.late_fee_assessed = 0
               AND date(s.due_date, '+' || l.grace_days || ' days') < ?""", (as_of.isoformat(),)).fetchall()
        for s in rows:
            fee = max(MIN_LATE_FEE, _round(Decimal(s["principal_due"] + s["interest_due"])
                                           * Decimal(s["late_fee_pct"]) / 100))
            ccy = get_account_by_id(conn, s["account_id"])["currency"]
            ledger.post(conn, f"LATE-{s['loan_id']}-{s['installment_no']}",
                        [(ACCRUED_RECEIVABLE, fee, 0), (FEE_INCOME, 0, fee)], "Late payment fee", ccy)
            conn.execute("UPDATE loan_schedule SET fee_due = ?, late_fee_assessed = 1 WHERE id = ?", (fee, s["id"]))
            events.publish(conn, "loan.late_fee", {"loan_id": s["loan_id"], "installment_no": s["installment_no"],
                                                   "fee": db.to_major(fee), "currency": ccy},
                           customer_id=s["customer_id"])
            count += 1
    return count


def repay_next_installment(conn, loan_id, channel="BRANCH"):
    """Debit the loan's account for the next unpaid instalment (including any late fee)."""
    with db.tx(conn):
        loan = get_loan(conn, loan_id)
        if loan["status"] != "DISBURSED":
            raise CBSError("Loan is not active")
        inst = conn.execute(
            "SELECT * FROM loan_schedule WHERE loan_id = ? AND paid = 0 ORDER BY installment_no LIMIT 1",
            (loan_id,)).fetchone()
        account = get_account_by_id(conn, loan["account_id"])
        require_operable(account)
        total = inst["principal_due"] + inst["interest_due"] + inst["fee_due"]
        relief = min(loan["accrued_interest"], inst["interest_due"])  # accrued interest being settled
        ref = new_ref()
        post_entry(conn, account["id"], "LOAN_REPAYMENT", total, channel, ref,
                   f"Loan {loan_id} instalment {inst['installment_no']}", credit=False)
        ledger.post(conn, ref, [(DEPOSITS, total, 0), (LOANS_RECEIVABLE, 0, inst["principal_due"]),
                                (ACCRUED_RECEIVABLE, 0, relief + inst["fee_due"]),
                                (INTEREST_INCOME, 0, inst["interest_due"] - relief)],
                    "Loan repayment", account["currency"])
        conn.execute("UPDATE loan_schedule SET paid = 1, paid_at = CURRENT_TIMESTAMP WHERE id = ?", (inst["id"],))
        conn.execute("UPDATE loans SET accrued_interest = accrued_interest - ? WHERE id = ?", (relief, loan_id))
        remaining = conn.execute("SELECT COUNT(*) FROM loan_schedule WHERE loan_id = ? AND paid = 0",
                                 (loan_id,)).fetchone()[0]
        if remaining == 0:
            leftover = loan["accrued_interest"] - relief  # accrued beyond the schedule: reverse it
            if leftover > 0:
                ledger.post(conn, f"{ref}-REV", [(INTEREST_INCOME, leftover, 0), (ACCRUED_RECEIVABLE, 0, leftover)],
                            "Reverse excess interest accrual", account["currency"])
                conn.execute("UPDATE loans SET accrued_interest = 0 WHERE id = ?", (loan_id,))
            conn.execute("UPDATE loans SET status = 'CLOSED' WHERE id = ?", (loan_id,))
            conn.execute("UPDATE loan_collaterals SET lien_status = 'RELEASED' WHERE loan_id = ?", (loan_id,))
        audit(conn, channel, "LOAN_REPAYMENT", f"loan={loan_id} ref={ref} amount={total}")
    return {"ref": ref, "paid": db.to_major(total), "installment_no": inst["installment_no"],
            "loan_status": "CLOSED" if remaining == 0 else "DISBURSED"}
