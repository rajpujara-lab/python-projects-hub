"""Analytical warehouse (star schema) loaded from the operational ledger by an incremental ETL.

    fact_transactions --> dim_date, dim_customer (SCD2), dim_account (SCD2), dim_branch

The ETL is idempotent: facts are keyed by the source transaction id and a watermark tracks progress.
Dimensions keep history (valid_from / valid_to) so facts join to the attributes in force at the time.
"""
import calendar
import sqlite3
from datetime import date, timedelta

from . import db

OPEN_END = "9999-12-31"

DW_SCHEMA = """
CREATE TABLE IF NOT EXISTS dim_date (
    date_key INTEGER PRIMARY KEY, full_date TEXT NOT NULL UNIQUE, year INTEGER, quarter INTEGER, month INTEGER,
    month_name TEXT, day INTEGER, day_of_week TEXT, is_weekend INTEGER
);
CREATE TABLE IF NOT EXISTS dim_branch (
    branch_key INTEGER PRIMARY KEY AUTOINCREMENT, branch_id INTEGER NOT NULL UNIQUE, code TEXT, name TEXT
);
CREATE TABLE IF NOT EXISTS dim_customer (
    customer_key INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER NOT NULL, name TEXT, kyc_level INTEGER,
    kyc_status TEXT, branch_id INTEGER, valid_from TEXT NOT NULL, valid_to TEXT NOT NULL, is_current INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dim_customer ON dim_customer(customer_id, valid_from);
CREATE TABLE IF NOT EXISTS dim_account (
    account_key INTEGER PRIMARY KEY AUTOINCREMENT, account_id INTEGER NOT NULL, number TEXT, customer_id INTEGER,
    type TEXT, currency TEXT, status TEXT, branch_id INTEGER, valid_from TEXT NOT NULL, valid_to TEXT NOT NULL,
    is_current INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dim_account ON dim_account(account_id, valid_from);
CREATE TABLE IF NOT EXISTS fact_transactions (
    transaction_id INTEGER PRIMARY KEY, ref TEXT NOT NULL, date_key INTEGER NOT NULL REFERENCES dim_date(date_key),
    customer_key INTEGER REFERENCES dim_customer(customer_key), account_key INTEGER REFERENCES dim_account(account_key),
    branch_key INTEGER REFERENCES dim_branch(branch_key), txn_type TEXT NOT NULL, channel TEXT NOT NULL,
    direction TEXT NOT NULL, currency TEXT NOT NULL, amount INTEGER NOT NULL, base_amount INTEGER NOT NULL,
    signed_base_amount INTEGER NOT NULL, balance_after INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fact_date ON fact_transactions(date_key);
CREATE TABLE IF NOT EXISTS etl_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def connect(path=":memory:"):
    dw = sqlite3.connect(path, timeout=15)
    dw.row_factory = sqlite3.Row
    dw.executescript(DW_SCHEMA)
    return dw


def _scd2(dw, table, id_col, key_col, rows, attrs, today):
    changed = 0
    for row in rows:
        current = dw.execute(f"SELECT * FROM {table} WHERE {id_col} = ? AND is_current = 1", (row[id_col],)).fetchone()
        if current and all(current[c] == row[c] for c in attrs):
            continue
        if current:
            dw.execute(f"UPDATE {table} SET valid_to = ?, is_current = 0 WHERE {key_col} = ?",
                       (today, current[key_col]))
        cols = [id_col, *attrs]
        dw.execute(f"INSERT INTO {table} ({', '.join(cols)}, valid_from, valid_to, is_current) "
                   f"VALUES ({', '.join('?' * len(cols))}, ?, ?, 1)",
                   [row[c] for c in cols] + [today if current else "1900-01-01", OPEN_END])
        changed += 1
    return changed


def _ensure_dates(dw, start: date, end: date):
    d = start
    while d <= end:
        dw.execute("INSERT OR IGNORE INTO dim_date VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (int(d.strftime("%Y%m%d")), d.isoformat(), d.year, (d.month - 1) // 3 + 1, d.month,
                    calendar.month_name[d.month], d.day, calendar.day_name[d.weekday()], int(d.weekday() >= 5)))
        d += timedelta(days=1)


def _key_at(dw, table, key_col, id_col, entity_id, on_date):
    row = dw.execute(f"SELECT {key_col} FROM {table} WHERE {id_col} = ? AND valid_from <= ? AND valid_to > ? "
                     f"ORDER BY valid_from DESC LIMIT 1", (entity_id, on_date, on_date)).fetchone()
    return row[0] if row else None


def run_etl(conn, dw):
    """Load new operational data into the warehouse. Returns counts. Safe to re-run."""
    conn.execute("BEGIN")  # consistent read snapshot of the operational DB
    try:
        today = db.business_date(conn).isoformat()
        branches = [dict(r) for r in conn.execute("SELECT id AS branch_id, code, name FROM branches")]
        customers = [dict(r) for r in conn.execute(
            "SELECT id AS customer_id, name, kyc_level, kyc_status, branch_id FROM customers")]
        accounts = [dict(r) for r in conn.execute(
            "SELECT id AS account_id, number, customer_id, type, currency, status, branch_id FROM accounts")]
        watermark = int((dw.execute("SELECT value FROM etl_state WHERE key = 'last_transaction_id'").fetchone()
                         or [0])[0])
        txns = [dict(r) for r in conn.execute("SELECT * FROM transactions WHERE id > ? ORDER BY id", (watermark,))]
    finally:
        conn.execute("COMMIT")
    with dw:
        for b in branches:
            dw.execute("INSERT INTO dim_branch (branch_id, code, name) VALUES (?, ?, ?) "
                       "ON CONFLICT(branch_id) DO UPDATE SET code = excluded.code, name = excluded.name",
                       (b["branch_id"], b["code"], b["name"]))
        customers_changed = _scd2(dw, "dim_customer", "customer_id", "customer_key", customers,
                                  ["name", "kyc_level", "kyc_status", "branch_id"], today)
        accounts_changed = _scd2(dw, "dim_account", "account_id", "account_key", accounts,
                                 ["number", "customer_id", "type", "currency", "status", "branch_id"], today)
        dates = [date.fromisoformat(t["business_date"]) for t in txns] + [date.fromisoformat(today)]
        _ensure_dates(dw, min(dates), max(dates))
        branch_keys = {r["branch_id"]: r["branch_key"] for r in dw.execute("SELECT * FROM dim_branch")}
        account_branch = {a["account_id"]: a for a in accounts}
        loaded = 0
        for t in txns:
            acct = account_branch[t["account_id"]]
            cur = dw.execute(
                "INSERT OR IGNORE INTO fact_transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (t["id"], t["ref"], int(t["business_date"].replace("-", "")),
                 _key_at(dw, "dim_customer", "customer_key", "customer_id", acct["customer_id"], t["business_date"]),
                 _key_at(dw, "dim_account", "account_key", "account_id", t["account_id"], t["business_date"]),
                 branch_keys.get(acct["branch_id"]), t["type"], t["channel"], t["direction"], t["currency"],
                 t["amount"], t["base_amount"], t["base_amount"] if t["direction"] == "CR" else -t["base_amount"],
                 t["balance_after"]))
            loaded += cur.rowcount
        if txns:
            dw.execute("INSERT OR REPLACE INTO etl_state VALUES ('last_transaction_id', ?)", (str(txns[-1]["id"]),))
    return {"transactions_loaded": loaded, "customer_versions": customers_changed,
            "account_versions": accounts_changed}


def daily_summary(dw, date_from=None, date_to=None):
    rows = dw.execute(
        """SELECT d.full_date AS date, f.txn_type, f.channel, COUNT(*) AS transactions,
                  SUM(f.base_amount) AS base_total
           FROM fact_transactions f JOIN dim_date d ON d.date_key = f.date_key
           WHERE d.full_date >= COALESCE(?, '0000') AND d.full_date <= COALESCE(?, '9999')
           GROUP BY d.full_date, f.txn_type, f.channel ORDER BY d.full_date, f.txn_type, f.channel""",
        (date_from, date_to)).fetchall()
    return [dict(r) for r in rows]


def branch_summary(dw):
    rows = dw.execute(
        """SELECT b.code AS branch, COUNT(*) AS transactions, SUM(f.base_amount) AS base_total,
                  SUM(f.signed_base_amount) AS net_flow
           FROM fact_transactions f JOIN dim_branch b ON b.branch_key = f.branch_key
           GROUP BY b.code ORDER BY b.code""").fetchall()
    return [dict(r) for r in rows]
