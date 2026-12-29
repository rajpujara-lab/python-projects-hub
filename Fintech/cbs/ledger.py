"""General ledger: balanced double-entry postings (append-only), trial balance, reconciliation.

Every posting is balanced in base currency. Foreign-currency postings carry the transaction
currency amounts alongside, so positions can be revalued and reconciled to sub-ledgers.
"""
from . import db, fx
from .errors import CBSError

DEPOSIT_GL = {"SAVINGS": "2000", "CURRENT": "2000", "FIXED_DEPOSIT": "2100", "RECURRING_DEPOSIT": "2150"}


def post_raw(conn, ref, rows, description=""):
    """rows: (gl_code, base_debit, base_credit, currency, fcy_debit, fcy_credit). Does not commit."""
    total_debit = sum(r[1] for r in rows)
    total_credit = sum(r[2] for r in rows)
    if total_debit != total_credit:
        raise CBSError(f"Unbalanced journal {ref}: {total_debit} != {total_credit}", 500)
    bd = db.business_date(conn).isoformat()
    for gl_code, debit, credit, ccy, fcy_debit, fcy_credit in rows:
        if debit or credit or fcy_debit or fcy_credit:
            conn.execute(
                "INSERT INTO gl_entries (ref, gl_code, debit, credit, currency, fcy_debit, fcy_credit, "
                "description, business_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (ref, gl_code, debit, credit, ccy, fcy_debit, fcy_credit, description, bd))


def post(conn, ref, lines, description="", currency=None):
    """Post balanced journal lines [(gl_code, debit, credit), ...] given in `currency` minor units."""
    currency = currency or db.BASE_CURRENCY
    total_debit = sum(d for _, d, _ in lines)
    total_credit = sum(c for _, _, c in lines)
    if total_debit != total_credit:
        raise CBSError(f"Unbalanced journal {ref}: {total_debit} != {total_credit}", 500)
    if currency == db.BASE_CURRENCY:
        post_raw(conn, ref, [(g, d, c, currency, d, c) for g, d, c in lines], description)
        return
    base_total = fx.to_base(conn, currency, total_debit)

    def convert(amounts):
        converted = [fx.to_base(conn, currency, a) for a in amounts]
        if converted:  # push rounding residue onto the largest line so both sides equal the converted total
            converted[amounts.index(max(amounts))] += base_total - sum(converted)
        return converted

    debits = convert([d for _, d, _ in lines])
    credits = convert([c for _, _, c in lines])
    post_raw(conn, ref, [(g, bd, bc, currency, d, c) for (g, d, c), bd, bc in zip(lines, debits, credits)],
             description)


def trial_balance(conn):
    rows = conn.execute(
        """
        SELECT a.code, a.name, a.category,
               COALESCE(SUM(e.debit), 0) AS debit, COALESCE(SUM(e.credit), 0) AS credit
        FROM gl_accounts a LEFT JOIN gl_entries e ON e.gl_code = a.code
        GROUP BY a.code ORDER BY a.code
        """
    ).fetchall()
    result = [dict(r) for r in rows]
    return {
        "accounts": result,
        "total_debit": sum(r["debit"] for r in result),
        "total_credit": sum(r["credit"] for r in result),
    }


def reconcile(conn):
    """Check the books: trial balance, account balances vs. immutable transactions, sub-ledgers vs. GL."""
    breaks = []
    tb = trial_balance(conn)
    if tb["total_debit"] != tb["total_credit"]:
        breaks.append({"check": "trial_balance", "debit": tb["total_debit"], "credit": tb["total_credit"]})

    for r in conn.execute(
            """SELECT a.number, a.balance,
                      COALESCE(SUM(CASE t.direction WHEN 'CR' THEN t.amount ELSE -t.amount END), 0) AS computed
               FROM accounts a LEFT JOIN transactions t ON t.account_id = a.id
               GROUP BY a.id HAVING a.balance != computed""").fetchall():
        breaks.append({"check": "account_balance", "account": r["number"], "stored": r["balance"],
                       "computed": r["computed"]})

    gl = {(r["gl_code"], r["currency"]): r["net"] for r in conn.execute(
        "SELECT gl_code, currency, SUM(fcy_credit - fcy_debit) AS net FROM gl_entries "
        "WHERE gl_code IN ('2000','2100','2150') GROUP BY gl_code, currency")}
    sub = {}
    for r in conn.execute("SELECT type, currency, SUM(balance) AS total FROM accounts GROUP BY type, currency"):
        key = (DEPOSIT_GL[r["type"]], r["currency"])
        sub[key] = sub.get(key, 0) + r["total"]
    for key in sorted(set(gl) | set(sub)):
        if gl.get(key, 0) != sub.get(key, 0):
            breaks.append({"check": "deposits_vs_gl", "gl": key[0], "currency": key[1],
                           "gl_balance": gl.get(key, 0), "sub_ledger": sub.get(key, 0)})

    loan_gl = {r["currency"]: r["net"] for r in conn.execute(
        "SELECT currency, SUM(fcy_debit - fcy_credit) AS net FROM gl_entries WHERE gl_code = '1100' "
        "GROUP BY currency")}
    loan_sub = {r["currency"]: r["total"] for r in conn.execute(
        """SELECT a.currency, SUM(s.principal_due) AS total FROM loan_schedule s
           JOIN loans l ON l.id = s.loan_id JOIN accounts a ON a.id = l.account_id
           WHERE s.paid = 0 AND l.status = 'DISBURSED' GROUP BY a.currency""")}
    for ccy in sorted(set(loan_gl) | set(loan_sub)):
        if loan_gl.get(ccy, 0) != loan_sub.get(ccy, 0):
            breaks.append({"check": "loans_vs_gl", "currency": ccy, "gl_balance": loan_gl.get(ccy, 0),
                           "sub_ledger": loan_sub.get(ccy, 0)})
    return {"balanced": not breaks, "breaks": breaks}
