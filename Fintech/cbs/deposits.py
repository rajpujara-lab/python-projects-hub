"""Term deposits (FD), recurring deposits (RD) and savings interest.

* FD/RD interest is capitalised (compounded) on schedule: monthly / quarterly / annually.
* Savings/current interest accrues daily (balance x rate / 365) and is credited at month-end.
* Premature closure forfeits part of the interest (rate penalty) and pays out only what is due.
"""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from . import db, events, ledger, products
from .accounts import create_account_row, get_account, get_account_by_id
from .compliance import audit
from .dates import add_months
from .errors import CBSError
from .transactions import DEPOSIT_GL, DEPOSITS, new_ref, parse_amount, post_entry, require_operable

INTEREST_EXPENSE = "5000"
PERIODS_PER_YEAR = {"MONTHLY": 12, "QUARTERLY": 4, "ANNUAL": 1}
STEP_MONTHS = {"MONTHLY": 1, "QUARTERLY": 3, "ANNUAL": 12}
PENALTY_PCT = Decimal("1.0")   # percentage points deducted from the contract rate on early closure
MIN_HOLD_DAYS = 7              # no interest at all if closed earlier than this


def _round(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _compounding(value):
    value = (value or "QUARTERLY").upper()
    if value != "NONE" and value not in PERIODS_PER_YEAR:
        raise CBSError("compounding must be MONTHLY, QUARTERLY, ANNUAL or NONE")
    return value


def _next_cap(opened_on: date, compounding: str, after: date | None, maturity: date):
    """First capitalisation date strictly after `after` (or the first one), anchored to the opening day."""
    if compounding == "NONE":
        return None
    step = STEP_MONTHS[compounding]
    n = step
    while True:
        candidate = add_months(opened_on, n)
        if after is None or candidate > after:
            return candidate if candidate <= maturity else None
        n += step


def _deposit_event(conn, acct, payout, interest):
    events.publish(conn, "deposit.matured", {"account": acct["number"], "currency": acct["currency"],
                                              "payout": db.to_major(payout), "interest": db.to_major(interest)},
                   customer_id=acct["customer_id"])


# ---------------------------------------------------------------- fixed deposits

def open_fixed_deposit(conn, source_number, amount, term_months, compounding="QUARTERLY", channel="BRANCH"):
    minor = parse_amount(amount)
    compounding = _compounding(compounding)
    if not isinstance(term_months, int) or not 1 <= term_months <= 120:
        raise CBSError("term_months must be an integer between 1 and 120")
    with db.tx(conn):
        source = get_account(conn, source_number)
        require_operable(source)
        today = db.business_date(conn)
        maturity = add_months(today, term_months)
        ref = new_ref()
        first_cap = _next_cap(today, compounding, None, maturity)
        fd = create_account_row(
            conn, source["customer_id"], "FIXED_DEPOSIT", source["currency"],
            products.get_rate(conn, products.fd_code_for_term(term_months)), channel=channel,
            maturity_date=maturity.isoformat(), source_account_id=source["id"], compounding=compounding,
            next_cap_date=first_cap.isoformat() if first_cap else None,
            interest_through=today.isoformat(), principal=minor, term_months=term_months)
        post_entry(conn, source["id"], "FD_PLACEMENT", minor, channel, ref, f"FD {fd['number']}", credit=False)
        post_entry(conn, fd["id"], "FD_OPEN", minor, channel, ref, f"Funded from {source_number}", credit=True)
        ledger.post(conn, ref, [(DEPOSITS, minor, 0), (DEPOSIT_GL["FIXED_DEPOSIT"], 0, minor)],
                    "Fixed deposit placement", source["currency"])
        audit(conn, channel, "FD_OPENED", f"ref={ref} fd={fd['number']} amount={minor}")
    return get_account(conn, fd["number"])


def capitalize(conn, number, upto, channel="SYSTEM"):
    """Credit compounded interest to a term deposit for every capitalisation date up to `upto`."""
    done = 0
    with db.tx(conn):
        acct = get_account(conn, number)
        gl = DEPOSIT_GL[acct["type"]]
        while acct["next_cap_date"] and date.fromisoformat(acct["next_cap_date"]) <= upto:
            cap_date = date.fromisoformat(acct["next_cap_date"])
            maturity = date.fromisoformat(acct["maturity_date"])
            interest = _round(Decimal(acct["balance"]) * Decimal(acct["interest_rate"]) / 100
                              / PERIODS_PER_YEAR[acct["compounding"]])
            if interest > 0:
                ref = new_ref()
                post_entry(conn, acct["id"], "TD_INTEREST", interest, channel, ref, "Interest capitalised", credit=True)
                ledger.post(conn, ref, [(INTEREST_EXPENSE, interest, 0), (gl, 0, interest)],
                            "Deposit interest capitalisation", acct["currency"])
            nxt = _next_cap(date.fromisoformat(acct["opened_on"]), acct["compounding"], cap_date, maturity)
            conn.execute("UPDATE accounts SET next_cap_date = ?, interest_through = ? WHERE id = ?",
                         (nxt.isoformat() if nxt else None, cap_date.isoformat(), acct["id"]))
            acct = get_account(conn, number)
            done += 1
    return done


def capitalize_due(conn, as_of):
    rows = conn.execute(
        "SELECT number FROM accounts WHERE type IN ('FIXED_DEPOSIT','RECURRING_DEPOSIT') AND status = 'ACTIVE' "
        "AND next_cap_date IS NOT NULL AND next_cap_date <= ? ORDER BY id", (as_of.isoformat(),)).fetchall()
    return sum(capitalize(conn, r["number"], as_of) for r in rows)


def _close_to_source(conn, acct, payout, txn_type, channel, narrative, expense_adjust):
    source = get_account_by_id(conn, acct["source_account_id"])
    require_operable(source)
    ref = new_ref()
    post_entry(conn, acct["id"], "TD_CLOSE", acct["balance"], channel, ref, narrative, credit=False)
    post_entry(conn, source["id"], txn_type, payout, channel, ref, f"{narrative} {acct['number']}", credit=True)
    lines = [(DEPOSIT_GL[acct["type"]], acct["balance"], 0), (DEPOSITS, 0, payout)]
    if expense_adjust > 0:
        lines.append((INTEREST_EXPENSE, expense_adjust, 0))
    elif expense_adjust < 0:
        lines.append((INTEREST_EXPENSE, 0, -expense_adjust))
    ledger.post(conn, ref, lines, narrative, acct["currency"])
    conn.execute("UPDATE accounts SET status = 'CLOSED', version = version + 1 WHERE id = ?", (acct["id"],))
    return ref


def mature_deposit(conn, number, as_of=None, channel="SYSTEM"):
    """Pay balance (+ interest accrued since the last capitalisation) to the source account at maturity."""
    as_of = as_of or db.business_date(conn)
    with db.tx(conn):
        acct = get_account(conn, number)
        if acct["type"] not in ("FIXED_DEPOSIT", "RECURRING_DEPOSIT") or acct["status"] != "ACTIVE":
            raise CBSError("Not an active term deposit")
        maturity = date.fromisoformat(acct["maturity_date"])
        if as_of < maturity:
            raise CBSError(f"Deposit matures on {maturity.isoformat()}", 409)
        capitalize(conn, number, maturity, channel)
        acct = get_account(conn, number)
        stub_days = (maturity - date.fromisoformat(acct["interest_through"])).days
        stub = _round(Decimal(acct["balance"]) * Decimal(acct["interest_rate"]) * stub_days / 36500)
        payout = acct["balance"] + stub
        ref = _close_to_source(conn, acct, payout, "TD_MATURITY", channel, "Deposit matured", stub)
        interest = payout - acct["principal"]
        audit(conn, channel, "TD_MATURED", f"ref={ref} account={number} payout={payout}")
        _deposit_event(conn, acct, payout, interest)
    return {"ref": ref, "principal": db.to_major(acct["principal"]), "interest": db.to_major(interest),
            "payout": db.to_major(payout)}


def close_early(conn, number, as_of=None, channel="BRANCH"):
    """Premature closure: interest earned is scaled down by (rate - penalty) / rate."""
    as_of = as_of or db.business_date(conn)
    with db.tx(conn):
        acct = get_account(conn, number)
        if acct["type"] not in ("FIXED_DEPOSIT", "RECURRING_DEPOSIT") or acct["status"] != "ACTIVE":
            raise CBSError("Not an active term deposit")
        if as_of >= date.fromisoformat(acct["maturity_date"]):
            raise CBSError("Deposit has matured; use maturity processing", 409)
        capitalize(conn, number, as_of, channel)
        acct = get_account(conn, number)
        rate = Decimal(acct["interest_rate"])
        stub_days = (as_of - date.fromisoformat(acct["interest_through"])).days
        stub = _round(Decimal(acct["balance"]) * rate * stub_days / 36500)
        earned = acct["balance"] - acct["principal"] + stub
        held = (as_of - date.fromisoformat(acct["opened_on"])).days
        factor = Decimal(0) if held < MIN_HOLD_DAYS or rate <= 0 else max(rate - PENALTY_PCT, Decimal(0)) / rate
        paid_interest = _round(Decimal(earned) * factor)
        payout = acct["principal"] + paid_interest
        ref = _close_to_source(conn, acct, payout, "TD_PREMATURE", channel, "Premature closure",
                               payout - acct["balance"])
        audit(conn, channel, "TD_CLOSED_EARLY", f"ref={ref} account={number} payout={payout}")
        _deposit_event(conn, acct, payout, paid_interest)
    return {"ref": ref, "principal": db.to_major(acct["principal"]), "interest_paid": db.to_major(paid_interest),
            "interest_forfeited": db.to_major(earned - paid_interest), "payout": db.to_major(payout)}


def process_maturities(conn, as_of):
    matured = failed = 0
    rows = conn.execute("SELECT number FROM accounts WHERE type IN ('FIXED_DEPOSIT','RECURRING_DEPOSIT') "
                        "AND status = 'ACTIVE' AND maturity_date <= ? ORDER BY id", (as_of.isoformat(),)).fetchall()
    for r in rows:
        try:
            mature_deposit(conn, r["number"], as_of)
            matured += 1
        except CBSError:
            failed += 1
    return {"matured": matured, "failed": failed}


# ---------------------------------------------------------------- recurring deposits

def open_recurring_deposit(conn, source_number, monthly_amount, term_months, compounding="QUARTERLY",
                           channel="BRANCH"):
    minor = parse_amount(monthly_amount)
    compounding = _compounding(compounding)
    if not isinstance(term_months, int) or not 6 <= term_months <= 120:
        raise CBSError("term_months must be an integer between 6 and 120")
    with db.tx(conn):
        source = get_account(conn, source_number)
        require_operable(source)
        today = db.business_date(conn)
        maturity = add_months(today, term_months)
        first_cap = _next_cap(today, compounding, None, maturity)
        rd = create_account_row(
            conn, source["customer_id"], "RECURRING_DEPOSIT", source["currency"], products.get_rate(conn, "RD"),
            channel=channel, maturity_date=maturity.isoformat(), source_account_id=source["id"],
            compounding=compounding, next_cap_date=first_cap.isoformat() if first_cap else None,
            interest_through=today.isoformat(), term_months=term_months, monthly_installment=minor,
            next_installment_date=today.isoformat())
        _collect_installment(conn, rd["number"], channel)
        audit(conn, channel, "RD_OPENED", f"rd={rd['number']} monthly={minor} term={term_months}")
    return get_account(conn, rd["number"])


def _collect_installment(conn, number, channel):
    rd = get_account(conn, number)
    source = get_account_by_id(conn, rd["source_account_id"])
    require_operable(source)
    amount, ref = rd["monthly_installment"], new_ref()
    post_entry(conn, source["id"], "RD_INSTALLMENT", amount, channel, ref, f"RD {number}", credit=False)
    post_entry(conn, rd["id"], "RD_INSTALLMENT", amount, channel, ref, f"From {source['number']}", credit=True)
    ledger.post(conn, ref, [(DEPOSITS, amount, 0), (DEPOSIT_GL["RECURRING_DEPOSIT"], 0, amount)],
                "Recurring deposit instalment", rd["currency"])
    paid = rd["installments_paid"] + 1
    nxt = add_months(date.fromisoformat(rd["opened_on"]), paid) if paid < rd["term_months"] else None
    conn.execute("UPDATE accounts SET principal = principal + ?, installments_paid = ?, "
                 "next_installment_date = ?, missed_installments = 0 WHERE id = ?",
                 (amount, paid, nxt.isoformat() if nxt else None, rd["id"]))


def process_rd_installments(conn, as_of, channel="SYSTEM"):
    """Collect due instalments; a failed collection is retried on every following run."""
    collected = missed = 0
    rows = conn.execute(
        "SELECT number, customer_id, currency FROM accounts WHERE type = 'RECURRING_DEPOSIT' AND status = 'ACTIVE' "
        "AND next_installment_date IS NOT NULL AND next_installment_date <= ? ORDER BY id",
        (as_of.isoformat(),)).fetchall()
    for r in rows:
        try:
            with db.tx(conn):
                _collect_installment(conn, r["number"], channel)
            collected += 1
        except CBSError as exc:
            with db.tx(conn):
                conn.execute("UPDATE accounts SET missed_installments = missed_installments + 1 WHERE number = ?",
                             (r["number"],))
                events.publish(conn, "rd.installment_missed", {"account": r["number"], "reason": exc.message},
                               customer_id=r["customer_id"])
            missed += 1
    return {"collected": collected, "missed": missed}


# ---------------------------------------------------------------- savings / current interest

def accrue_daily_interest(conn, as_of):
    """Record one day of interest on every active savings/current balance (idempotent per day)."""
    count = 0
    with db.tx(conn):
        for acct in conn.execute("SELECT id, type, balance FROM accounts WHERE type IN ('SAVINGS','CURRENT') "
                                 "AND status = 'ACTIVE' AND balance > 0").fetchall():
            rate = Decimal(products.get_rate(conn, acct["type"], as_of))
            if rate <= 0:
                continue
            amount = Decimal(acct["balance"]) * rate / 36500
            cur = conn.execute("INSERT OR IGNORE INTO interest_accruals (account_id, accrual_date, balance, rate, amount)"
                               " VALUES (?, ?, ?, ?, ?)", (acct["id"], as_of.isoformat(), acct["balance"],
                                                           str(rate), str(amount)))
            count += cur.rowcount
    return count


def credit_accrued_interest(conn, number, channel="SYSTEM"):
    with db.tx(conn):
        acct = get_account(conn, number)
        require_operable(acct)
        rows = conn.execute("SELECT id, amount FROM interest_accruals WHERE account_id = ? AND credited_ref IS NULL",
                            (acct["id"],)).fetchall()
        interest = _round(sum((Decimal(r["amount"]) for r in rows), Decimal(0)))
        if not rows or interest == 0:
            return {"ref": None, "interest": "0.00"}
        ref = new_ref()
        post_entry(conn, acct["id"], "INTEREST", interest, channel, ref, "Interest credit", credit=True)
        ledger.post(conn, ref, [(INTEREST_EXPENSE, interest, 0), (DEPOSITS, 0, interest)], "Interest credit",
                    acct["currency"])
        conn.executemany("UPDATE interest_accruals SET credited_ref = ? WHERE id = ?", [(ref, r["id"]) for r in rows])
        audit(conn, channel, "INTEREST_CREDITED", f"ref={ref} account={number} amount={interest}")
    return {"ref": ref, "interest": db.to_major(interest)}


def credit_all_accrued(conn):
    rows = conn.execute("SELECT DISTINCT a.number FROM interest_accruals i JOIN accounts a ON a.id = i.account_id "
                        "WHERE i.credited_ref IS NULL AND a.status = 'ACTIVE' ORDER BY a.id").fetchall()
    credited = 0
    for r in rows:
        try:
            credited += credit_accrued_interest(conn, r["number"])["ref"] is not None
        except CBSError:
            pass
    return credited
