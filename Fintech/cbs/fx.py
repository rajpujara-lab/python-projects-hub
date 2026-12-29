"""Currencies and exchange rates (mid rates, base-currency units per 1 unit of foreign currency)."""
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from . import db
from .compliance import audit
from .errors import CBSError

SPREAD_BPS = 50  # customer conversion margin, taken from the mid rate


def require_currency(conn, code):
    code = (code or db.BASE_CURRENCY).upper()
    row = conn.execute("SELECT active FROM currencies WHERE code = ?", (code,)).fetchone()
    if row is None or not row["active"]:
        raise CBSError(f"Unsupported currency '{code}'")
    return code


def get_rate(conn, currency, on_date=None) -> Decimal:
    if currency == db.BASE_CURRENCY:
        return Decimal(1)
    on_date = on_date or db.business_date(conn)
    row = conn.execute(
        "SELECT rate FROM fx_rates WHERE currency = ? AND rate_date <= ? ORDER BY rate_date DESC, id DESC LIMIT 1",
        (currency, on_date.isoformat())).fetchone()
    if row is None:
        raise CBSError(f"No FX rate available for {currency}", 422)
    return Decimal(row["rate"])


def to_base(conn, currency, amount, on_date=None) -> int:
    if currency == db.BASE_CURRENCY:
        return amount
    return int((Decimal(amount) * get_rate(conn, currency, on_date)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def set_rate(conn, currency, rate, rate_date=None, source="manual", channel="SYSTEM"):
    currency = require_currency(conn, currency)
    if currency == db.BASE_CURRENCY:
        raise CBSError("Cannot set a rate for the base currency")
    try:
        value = Decimal(str(rate))
    except InvalidOperation:
        raise CBSError("Invalid rate")
    if not value.is_finite() or not Decimal("0.000001") <= value <= Decimal("1000000"):
        raise CBSError("Rate out of range")
    rate_date = rate_date or db.business_date(conn)
    with db.tx(conn):
        conn.execute("INSERT INTO fx_rates (currency, rate_date, rate, source) VALUES (?, ?, ?, ?)",
                     (currency, rate_date.isoformat(), str(value), source))
        audit(conn, channel, "FX_RATE_SET", f"{currency}={value} date={rate_date.isoformat()}")
    return {"currency": currency, "rate": str(value), "rate_date": rate_date.isoformat()}


def list_rates(conn):
    rows = conn.execute(
        """SELECT currency, rate, rate_date, source FROM fx_rates r
           WHERE id = (SELECT id FROM fx_rates WHERE currency = r.currency ORDER BY rate_date DESC, id DESC LIMIT 1)
           ORDER BY currency""").fetchall()
    return [dict(r) for r in rows]
