"""Account records (savings / current / fixed deposit / recurring deposit)."""
from . import db, fx, products
from .compliance import audit
from .customers import get_customer, require_verified
from .errors import CBSError

NUMBER_PREFIX = {"SAVINGS": "10", "CURRENT": "20", "FIXED_DEPOSIT": "30", "RECURRING_DEPOSIT": "40"}
EXTRA_COLUMNS = {"maturity_date", "source_account_id", "compounding", "next_cap_date", "interest_through",
                 "principal", "term_months", "monthly_installment", "next_installment_date"}


def open_account(conn, customer_id, account_type, currency=None, channel="BRANCH"):
    if account_type not in ("SAVINGS", "CURRENT"):
        raise CBSError("account_type must be SAVINGS or CURRENT (use the deposit APIs for FD/RD)")
    with db.tx(conn):
        require_verified(get_customer(conn, customer_id))
        currency = fx.require_currency(conn, currency)
        return create_account_row(conn, customer_id, account_type, currency,
                                  products.get_rate(conn, account_type), channel=channel)


def create_account_row(conn, customer_id, account_type, currency, rate, channel="BRANCH", **extra):
    """Insert an account inside the caller's transaction."""
    unknown = set(extra) - EXTRA_COLUMNS
    if unknown:
        raise ValueError(f"Unknown account columns {unknown}")
    customer = get_customer(conn, customer_id)
    columns = ["number", "customer_id", "branch_id", "type", "currency", "interest_rate", "opened_on", *extra]
    values = ["PENDING", customer_id, customer["branch_id"], account_type, currency, rate,
              db.business_date(conn).isoformat(), *extra.values()]
    cur = conn.execute(f"INSERT INTO accounts ({', '.join(columns)}) VALUES ({', '.join('?' * len(values))})", values)
    number = f"{NUMBER_PREFIX[account_type]}{cur.lastrowid:010d}"
    conn.execute("UPDATE accounts SET number = ? WHERE id = ?", (number, cur.lastrowid))
    audit(conn, channel, "ACCOUNT_OPENED", f"number={number} type={account_type} currency={currency}")
    return get_account(conn, number)


def get_account(conn, number):
    row = conn.execute("SELECT * FROM accounts WHERE number = ?", (number,)).fetchone()
    if row is None:
        raise CBSError("Account not found", 404)
    return dict(row)


def get_account_by_id(conn, account_id):
    row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
    if row is None:
        raise CBSError("Account not found", 404)
    return dict(row)


def set_status(conn, number, status, channel="BRANCH", expected_version=None):
    if status not in ("ACTIVE", "FROZEN", "CLOSED"):
        raise CBSError("Invalid status")
    with db.tx(conn):
        account = get_account(conn, number)
        if expected_version is not None and expected_version != account["version"]:
            raise CBSError("Account was modified concurrently; reload and retry", 409)
        if status == "CLOSED" and account["balance"] != 0:
            raise CBSError("Cannot close an account with a non-zero balance")
        cur = conn.execute("UPDATE accounts SET status = ?, version = version + 1 WHERE id = ? AND version = ?",
                           (status, account["id"], account["version"]))
        if cur.rowcount != 1:
            raise CBSError("Account was modified concurrently; reload and retry", 409)
        audit(conn, channel, f"ACCOUNT_{status}", f"number={number}")
    return get_account(conn, number)


def statement(conn, number, limit=100):
    account = get_account(conn, number)
    rows = conn.execute(
        "SELECT * FROM transactions WHERE account_id = ? ORDER BY id DESC LIMIT ?",
        (account["id"], limit),
    ).fetchall()
    return [dict(r) for r in rows]
