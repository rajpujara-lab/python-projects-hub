"""Monthly account statements rendered to PDF and stored for download."""
from datetime import date

from . import db, events, pdf
from .accounts import get_account
from .errors import CBSError

SIGNED = "CASE direction WHEN 'CR' THEN amount ELSE -amount END"


def generate(conn, number, period_start: date, period_end: date):
    """Create (or return the existing) statement for the period. Idempotent."""
    if period_end < period_start:
        raise CBSError("period_end cannot precede period_start")
    with db.tx(conn):
        acct = get_account(conn, number)
        existing = conn.execute("SELECT id FROM statements WHERE account_id = ? AND period_start = ? "
                                "AND period_end = ?", (acct["id"], period_start.isoformat(),
                                                       period_end.isoformat())).fetchone()
        if existing:
            return get(conn, existing["id"])
        opening = conn.execute(f"SELECT COALESCE(SUM({SIGNED}), 0) FROM transactions WHERE account_id = ? "
                               "AND business_date < ?", (acct["id"], period_start.isoformat())).fetchone()[0]
        txns = conn.execute("SELECT * FROM transactions WHERE account_id = ? AND business_date BETWEEN ? AND ? "
                            "ORDER BY id", (acct["id"], period_start.isoformat(), period_end.isoformat())).fetchall()
        closing = opening + sum(t["amount"] if t["direction"] == "CR" else -t["amount"] for t in txns)
        customer = conn.execute("SELECT name FROM customers WHERE id = ?", (acct["customer_id"],)).fetchone()
        ccy = acct["currency"]
        lines = ["CORE BANKING SYSTEM - ACCOUNT STATEMENT", "=" * 100,
                 f"Customer : {customer['name']}", f"Account  : {acct['number']} ({acct['type']}, {ccy})",
                 f"Period   : {period_start.isoformat()} to {period_end.isoformat()}",
                 f"Opening balance: {db.to_major(opening)} {ccy}", "",
                 f"{'Date':<10} {'Ref':<12} {'Type':<16} {'Description':<28} {'Debit':>12} {'Credit':>12} {'Balance':>13}",
                 "-" * 108]
        for t in txns:
            debit = db.to_major(t["amount"]) if t["direction"] == "DR" else ""
            credit = db.to_major(t["amount"]) if t["direction"] == "CR" else ""
            lines.append(f"{t['business_date']:<10} {t['ref']:<12} {t['type'][:16]:<16} "
                         f"{(t['narrative'] or '')[:28]:<28} {debit:>12} {credit:>12} {db.to_major(t['balance_after']):>13}")
        lines += ["-" * 108, f"Closing balance: {db.to_major(closing)} {ccy}    Transactions: {len(txns)}"]
        cur = conn.execute(
            "INSERT INTO statements (account_id, period_start, period_end, opening_balance, closing_balance, "
            "txn_count, pdf) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (acct["id"], period_start.isoformat(), period_end.isoformat(), opening, closing, len(txns),
             pdf.render(lines)))
        events.publish(conn, "statement.ready", {
            "statement_id": cur.lastrowid, "account": number, "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat()}, customer_id=acct["customer_id"])
    return get(conn, cur.lastrowid)


def generate_month_end(conn, period_start: date, period_end: date):
    rows = conn.execute(
        "SELECT a.number FROM accounts a WHERE a.status != 'CLOSED' OR EXISTS "
        "(SELECT 1 FROM transactions t WHERE t.account_id = a.id AND t.business_date BETWEEN ? AND ?) ORDER BY a.id",
        (period_start.isoformat(), period_end.isoformat())).fetchall()
    for r in rows:
        generate(conn, r["number"], period_start, period_end)
    return len(rows)


def get(conn, statement_id):
    row = conn.execute("SELECT id, account_id, period_start, period_end, opening_balance, closing_balance, "
                       "txn_count, created_at FROM statements WHERE id = ?", (statement_id,)).fetchone()
    if row is None:
        raise CBSError("Statement not found", 404)
    return dict(row)


def get_pdf(conn, statement_id) -> bytes:
    row = conn.execute("SELECT pdf FROM statements WHERE id = ?", (statement_id,)).fetchone()
    if row is None:
        raise CBSError("Statement not found", 404)
    return bytes(row["pdf"])


def list_for_account(conn, number):
    acct = get_account(conn, number)
    rows = conn.execute("SELECT id, period_start, period_end, opening_balance, closing_balance, txn_count "
                        "FROM statements WHERE account_id = ? ORDER BY period_end DESC", (acct["id"],)).fetchall()
    return [dict(r) for r in rows]
