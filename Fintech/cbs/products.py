"""Product interest rates: append-only history, changes go through maker-checker approval."""
from datetime import date
from decimal import Decimal, InvalidOperation

from . import approvals, db
from .compliance import audit
from .errors import CBSError

CODES = {"SAVINGS", "CURRENT", "FD_SHORT", "FD_MID", "FD_LONG", "RD"}


def fd_code_for_term(term_months: int) -> str:
    if term_months >= 12:
        return "FD_LONG"
    if term_months >= 6:
        return "FD_MID"
    return "FD_SHORT"


def get_rate(conn, code, on_date=None) -> str:
    on_date = on_date or db.business_date(conn)
    row = conn.execute(
        "SELECT rate FROM product_rates WHERE code = ? AND effective_from <= ? "
        "ORDER BY effective_from DESC, id DESC LIMIT 1", (code, on_date.isoformat())).fetchone()
    if row is None:
        raise CBSError(f"No rate configured for {code}", 500)
    return row["rate"]


def validate(code, rate, effective_from):
    if code not in CODES:
        raise CBSError(f"code must be one of {sorted(CODES)}")
    try:
        value = Decimal(str(rate))
    except InvalidOperation:
        raise CBSError("Invalid rate")
    if not value.is_finite() or not 0 <= value <= 25:
        raise CBSError("rate must be between 0 and 25")
    return value, effective_from


def set_rate(conn, code, rate, effective_from, set_by, approval_id=None):
    value, effective_from = validate(code, rate, effective_from)
    with db.tx(conn):
        conn.execute("INSERT INTO product_rates (code, rate, effective_from, set_by, approval_id) "
                     "VALUES (?, ?, ?, ?, ?)", (code, str(value), effective_from, set_by, approval_id))
        audit(conn, "BRANCH", "RATE_CHANGED", f"{code}={value} effective={effective_from} approval={approval_id}")
    return {"code": code, "rate": str(value), "effective_from": effective_from}


def propose_change(conn, code, rate, effective_from, maker, channel="BRANCH"):
    """Rate changes never apply directly: a checker must approve them."""
    value, _ = validate(code, rate, effective_from)
    try:
        eff = date.fromisoformat(effective_from) if effective_from else db.business_date(conn)
    except (TypeError, ValueError):
        raise CBSError("effective_from must be YYYY-MM-DD")
    if eff < db.business_date(conn):
        raise CBSError("effective_from cannot be in the past")
    return approvals.submit(conn, "RATE_CHANGE", {"code": code, "rate": str(value), "effective_from": eff.isoformat()},
                            maker, channel)


def list_rates(conn):
    rows = conn.execute(
        "SELECT code, rate, effective_from, set_by, approval_id FROM product_rates ORDER BY code, effective_from, id"
    ).fetchall()
    return [dict(r) for r in rows]
