"""Customer FX conversion with realized margin, and daily revaluation of foreign-currency positions.

Realized FX gain/loss (4200): the conversion margin between the mid-rate value given up and the
value paid out. Unrealized (4300): the daily mark-to-market of every foreign-currency GL position
to the closing mid rate (a gain is a credit, a loss a debit).
"""
from decimal import Decimal, ROUND_HALF_UP

from . import db, fx, ledger
from .accounts import get_account
from .compliance import audit
from .errors import CBSError
from .transactions import DEPOSITS, new_ref, parse_amount, post_entry, require_operable

FX_REALIZED, FX_UNREALIZED = "4200", "4300"


def convert(conn, from_number, to_number, amount, channel="BRANCH"):
    """Convert `amount` (in the source account's currency) between two accounts of the same customer."""
    minor = parse_amount(amount)
    with db.tx(conn):
        source = get_account(conn, from_number)
        target = get_account(conn, to_number)
        require_operable(source)
        require_operable(target)
        if source["customer_id"] != target["customer_id"]:
            raise CBSError("FX conversion is only allowed between a customer's own accounts", 403)
        if source["currency"] == target["currency"]:
            raise CBSError("Accounts have the same currency; use a transfer")
        r_from, r_to = fx.get_rate(conn, source["currency"]), fx.get_rate(conn, target["currency"])
        base_value = fx.to_base(conn, source["currency"], minor)
        payout_base = Decimal(base_value) * (1 - Decimal(fx.SPREAD_BPS) / 10000)
        credit_minor = int((payout_base / r_to).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        if credit_minor <= 0:
            raise CBSError("Amount too small to convert")
        credit_base = fx.to_base(conn, target["currency"], credit_minor)
        ref = new_ref()
        balance = post_entry(conn, source["id"], "FX_SELL", minor, channel, ref,
                             f"FX to {target['currency']}", credit=False)
        post_entry(conn, target["id"], "FX_BUY", credit_minor, channel, ref,
                   f"FX from {source['currency']}", credit=True)
        margin = base_value - credit_base
        rows = [(DEPOSITS, base_value, 0, source["currency"], minor, 0),
                (DEPOSITS, 0, credit_base, target["currency"], 0, credit_minor),
                (FX_REALIZED, max(-margin, 0), max(margin, 0), db.BASE_CURRENCY, max(-margin, 0), max(margin, 0))]
        ledger.post_raw(conn, ref, rows, "FX conversion")
        audit(conn, channel, "FX_CONVERT", f"ref={ref} {from_number}->{to_number} {minor}->{credit_minor}")
    return {"ref": ref, "debited": db.to_major(minor), "from_currency": source["currency"],
            "credited": db.to_major(credit_minor), "to_currency": target["currency"],
            "mid_rate": str(r_from / r_to), "source_balance": db.to_major(balance)}


def revalue(conn, as_of=None, channel="SYSTEM"):
    """Mark every foreign-currency GL position to the closing rate; post the difference to 4300."""
    as_of = as_of or db.business_date(conn)
    entries = []
    with db.tx(conn):
        pools = conn.execute(
            "SELECT gl_code, currency, SUM(debit - credit) AS net_base, SUM(fcy_debit - fcy_credit) AS net_fcy "
            "FROM gl_entries WHERE currency != ? GROUP BY gl_code, currency ORDER BY gl_code, currency",
            (db.BASE_CURRENCY,)).fetchall()
        for pool in pools:
            target = fx.to_base(conn, pool["currency"], pool["net_fcy"], as_of)
            delta = target - pool["net_base"]  # +ve: position is worth more (debit-side pool)
            if delta == 0:
                continue
            ref = f"REVAL-{as_of.isoformat()}-{pool['gl_code']}-{pool['currency']}"
            ccy = pool["currency"]
            ledger.post_raw(conn, ref, [
                (pool["gl_code"], max(delta, 0), max(-delta, 0), ccy, 0, 0),
                (FX_UNREALIZED, max(-delta, 0), max(delta, 0), db.BASE_CURRENCY, max(-delta, 0), max(delta, 0)),
            ], "FX revaluation")
            entries.append({"gl": pool["gl_code"], "currency": ccy, "adjustment": db.to_major(delta)})
        if entries:
            audit(conn, channel, "FX_REVALUED", f"as_of={as_of.isoformat()} pools={len(entries)}")
    return entries
