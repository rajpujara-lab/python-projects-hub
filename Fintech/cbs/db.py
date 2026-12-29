"""SQLite storage layer.

* Money is stored as integer minor units (2 decimals for every supported currency).
* All writes go through `tx()`: the outermost call takes the database write lock up front
  (`BEGIN IMMEDIATE`, SQLite's equivalent of `SELECT ... FOR UPDATE`), nested calls are savepoints.
* Ledger, transaction, audit and rate tables are append-only (enforced by triggers).
* Customer / account / loan / standing-instruction changes are captured with before/after
  snapshots in `entity_history` by triggers, attributed to the actor set on the connection.
"""
import sqlite3
from contextlib import contextmanager
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

BASE_CURRENCY = "NPR"
SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS system_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit_context (user_id TEXT NOT NULL, channel TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS branches (
    id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS currencies (
    code TEXT PRIMARY KEY, name TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS fx_rates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    currency TEXT NOT NULL REFERENCES currencies(code),
    rate_date TEXT NOT NULL,
    rate TEXT NOT NULL,              -- base currency units per 1 unit of `currency` (mid rate)
    source TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_fx_rates ON fx_rates(currency, rate_date);
CREATE TABLE IF NOT EXISTS kyc_tiers (
    level INTEGER PRIMARY KEY, name TEXT NOT NULL,
    daily_limit INTEGER, monthly_limit INTEGER   -- base-currency minor units; NULL = unlimited
);
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    dob TEXT NOT NULL,
    phone TEXT NOT NULL,
    email TEXT,
    address TEXT,
    branch_id INTEGER NOT NULL DEFAULT 1 REFERENCES branches(id),
    kyc_status TEXT NOT NULL DEFAULT 'PENDING',
    kyc_level INTEGER NOT NULL DEFAULT 0 REFERENCES kyc_tiers(level),
    kyc_level_requested INTEGER,
    kyc_doc_type TEXT,
    kyc_doc_number TEXT,
    version INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    number TEXT NOT NULL UNIQUE,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    branch_id INTEGER NOT NULL DEFAULT 1 REFERENCES branches(id),
    type TEXT NOT NULL CHECK (type IN ('SAVINGS','CURRENT','FIXED_DEPOSIT','RECURRING_DEPOSIT')),
    currency TEXT NOT NULL REFERENCES currencies(code),
    balance INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    interest_rate TEXT NOT NULL DEFAULT '0',
    opened_on TEXT NOT NULL,
    maturity_date TEXT,
    source_account_id INTEGER REFERENCES accounts(id),
    compounding TEXT,
    next_cap_date TEXT,
    interest_through TEXT,
    principal INTEGER NOT NULL DEFAULT 0,
    term_months INTEGER,
    monthly_installment INTEGER,
    installments_paid INTEGER NOT NULL DEFAULT 0,
    next_installment_date TEXT,
    missed_installments INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 0,
    opened_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ref TEXT NOT NULL,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    type TEXT NOT NULL,
    direction TEXT NOT NULL CHECK (direction IN ('CR','DR')),
    amount INTEGER NOT NULL,
    currency TEXT NOT NULL,
    base_amount INTEGER NOT NULL,
    balance_after INTEGER NOT NULL,
    channel TEXT NOT NULL,
    narrative TEXT,
    business_date TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_txn_account ON transactions(account_id, business_date);
CREATE INDEX IF NOT EXISTS idx_txn_ref ON transactions(ref);
CREATE TABLE IF NOT EXISTS gl_accounts (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('ASSET','LIABILITY','INCOME','EXPENSE'))
);
CREATE TABLE IF NOT EXISTS gl_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ref TEXT NOT NULL,
    gl_code TEXT NOT NULL REFERENCES gl_accounts(code),
    debit INTEGER NOT NULL DEFAULT 0,        -- base currency
    credit INTEGER NOT NULL DEFAULT 0,       -- base currency
    currency TEXT NOT NULL,
    fcy_debit INTEGER NOT NULL DEFAULT 0,    -- transaction currency (equals base for base-currency rows)
    fcy_credit INTEGER NOT NULL DEFAULT 0,
    description TEXT,
    business_date TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_gl_code ON gl_entries(gl_code, currency);
CREATE TABLE IF NOT EXISTS loans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    principal INTEGER NOT NULL,
    annual_rate TEXT NOT NULL,
    term_months INTEGER NOT NULL,
    processing_fee INTEGER NOT NULL DEFAULT 0,
    grace_days INTEGER NOT NULL DEFAULT 5,
    late_fee_pct TEXT NOT NULL DEFAULT '2',
    accrued_interest INTEGER NOT NULL DEFAULT 0,
    last_accrual_date TEXT,
    disbursed_on TEXT,
    status TEXT NOT NULL DEFAULT 'APPLIED' CHECK (status IN ('APPLIED','DISBURSED','CLOSED','REJECTED')),
    created_by TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS loan_schedule (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    loan_id INTEGER NOT NULL REFERENCES loans(id),
    installment_no INTEGER NOT NULL,
    due_date TEXT NOT NULL,
    principal_due INTEGER NOT NULL,
    interest_due INTEGER NOT NULL,
    fee_due INTEGER NOT NULL DEFAULT 0,
    late_fee_assessed INTEGER NOT NULL DEFAULT 0,
    paid INTEGER NOT NULL DEFAULT 0,
    paid_at TEXT
);
CREATE TABLE IF NOT EXISTS loan_collaterals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    loan_id INTEGER NOT NULL REFERENCES loans(id),
    type TEXT NOT NULL,
    description TEXT,
    value INTEGER NOT NULL,
    lien_status TEXT NOT NULL DEFAULT 'ACTIVE'
);
CREATE TABLE IF NOT EXISTS loan_guarantors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    loan_id INTEGER NOT NULL REFERENCES loans(id),
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    UNIQUE (loan_id, customer_id)
);
CREATE TABLE IF NOT EXISTS clearing (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ref TEXT NOT NULL UNIQUE,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    amount INTEGER NOT NULL,
    beneficiary_bank TEXT NOT NULL,
    beneficiary_account TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS compliance_flags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL,
    ref TEXT NOT NULL,
    rule TEXT NOT NULL,
    severity TEXT NOT NULL,
    reason TEXT NOT NULL,
    detail TEXT,
    status TEXT NOT NULL DEFAULT 'OPEN',
    business_date TEXT NOT NULL,
    resolved_by TEXT,
    resolution_note TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL,
    user_id TEXT NOT NULL DEFAULT 'system',
    action TEXT NOT NULL,
    detail TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS entity_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id INTEGER NOT NULL,
    op TEXT NOT NULL,
    user_id TEXT NOT NULL,
    channel TEXT NOT NULL,
    before TEXT,
    after TEXT,
    changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_history_entity ON entity_history(entity_type, entity_id);
CREATE TABLE IF NOT EXISTS idempotency_keys (
    scope TEXT NOT NULL,
    key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    status_code INTEGER NOT NULL,
    response TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (scope, key)
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    payload TEXT NOT NULL,
    maker TEXT NOT NULL,
    maker_channel TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','APPROVED','REJECTED','FAILED')),
    checker TEXT,
    comment TEXT,
    result TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    decided_at TEXT
);
CREATE TABLE IF NOT EXISTS product_rates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL,
    rate TEXT NOT NULL,
    effective_from TEXT NOT NULL,
    set_by TEXT NOT NULL,
    approval_id INTEGER REFERENCES approvals(id),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS interest_accruals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    accrual_date TEXT NOT NULL,
    balance INTEGER NOT NULL,
    rate TEXT NOT NULL,
    amount TEXT NOT NULL,            -- fractional minor units (Decimal text)
    credited_ref TEXT,
    UNIQUE (account_id, accrual_date)
);
CREATE TABLE IF NOT EXISTS fee_accruals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    fee_code TEXT NOT NULL,
    amount INTEGER NOT NULL,
    accrual_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACCRUED',
    posted_ref TEXT,
    UNIQUE (account_id, fee_code, accrual_date)
);
CREATE TABLE IF NOT EXISTS standing_instructions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    source_account_id INTEGER NOT NULL REFERENCES accounts(id),
    kind TEXT NOT NULL CHECK (kind IN ('TRANSFER','BILL_PAYMENT','LOAN_REPAYMENT')),
    frequency TEXT NOT NULL CHECK (frequency IN ('ONCE','DAILY','WEEKLY','MONTHLY')),
    amount INTEGER NOT NULL DEFAULT 0,
    target_account TEXT,
    biller_code TEXT,
    biller_ref TEXT,
    loan_id INTEGER REFERENCES loans(id),
    start_date TEXT NOT NULL,
    end_date TEXT,
    next_run_date TEXT,
    occurrences INTEGER NOT NULL DEFAULT 0,
    max_retries INTEGER NOT NULL DEFAULT 3,
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','COMPLETED','CANCELLED')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS si_executions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    si_id INTEGER NOT NULL REFERENCES standing_instructions(id),
    due_date TEXT NOT NULL,
    attempt INTEGER NOT NULL DEFAULT 0,
    scheduled_for TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','SUCCESS','FAILED','CANCELLED')),
    ref TEXT,
    message TEXT,
    UNIQUE (si_id, due_date)
);
CREATE TABLE IF NOT EXISTS eod_runs (
    business_date TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    summary TEXT
);
CREATE TABLE IF NOT EXISTS statements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    opening_balance INTEGER NOT NULL,
    closing_balance INTEGER NOT NULL,
    txn_count INTEGER NOT NULL,
    pdf BLOB NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (account_id, period_start, period_end)
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    customer_id INTEGER,
    payload TEXT NOT NULL,
    processed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS webhook_subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL,
    secret TEXT NOT NULL,
    event_types TEXT NOT NULL DEFAULT '*',
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES events(id),
    channel TEXT NOT NULL CHECK (channel IN ('EMAIL','SMS','WEBHOOK')),
    recipient TEXT NOT NULL,
    webhook_id INTEGER REFERENCES webhook_subscriptions(id),
    subject TEXT,
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','SENT','FAILED')),
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sent_at TEXT
);
"""

CHART_OF_ACCOUNTS = [
    ("1000", "Cash", "ASSET"),
    ("1100", "Loans Receivable", "ASSET"),
    ("1110", "Accrued Interest & Fees Receivable", "ASSET"),
    ("1200", "Clearing / Settlement", "ASSET"),
    ("2000", "Customer Deposits (Savings/Current)", "LIABILITY"),
    ("2100", "Fixed Deposits", "LIABILITY"),
    ("2150", "Recurring Deposits", "LIABILITY"),
    ("2300", "Bill Payments Payable", "LIABILITY"),
    ("4000", "Interest Income", "INCOME"),
    ("4100", "Fee Income", "INCOME"),
    ("4200", "FX Gain/Loss - Realized", "INCOME"),
    ("4300", "FX Gain/Loss - Unrealized Revaluation", "INCOME"),
    ("5000", "Interest Expense", "EXPENSE"),
]
CURRENCIES = [("NPR", "Nepalese Rupee"), ("USD", "US Dollar"), ("EUR", "Euro"),
              ("GBP", "Pound Sterling"), ("INR", "Indian Rupee")]
KYC_TIERS = [  # level, name, daily, monthly (base minor units)
    (0, "Unverified", 0, 0),
    (1, "Basic", 100_000_00, 1_000_000_00),
    (2, "Standard", 1_000_000_00, 10_000_000_00),
    (3, "Enhanced", None, None),
]
RATE_SEEDS = [("SAVINGS", "3.5"), ("CURRENT", "0"), ("FD_SHORT", "5.0"), ("FD_MID", "6.0"),
              ("FD_LONG", "7.0"), ("RD", "6.5")]
IMMUTABLE_TABLES = ["transactions", "gl_entries", "audit_log", "entity_history", "product_rates", "fx_rates"]
AUDITED = {  # table -> columns captured in before/after snapshots
    "customers": ["name", "dob", "phone", "email", "address", "branch_id", "kyc_status", "kyc_level",
                  "kyc_doc_type", "kyc_doc_number"],
    "accounts": ["customer_id", "branch_id", "type", "currency", "status", "interest_rate", "maturity_date"],
    "loans": ["status", "principal", "annual_rate", "term_months", "grace_days", "late_fee_pct"],
    "standing_instructions": ["status", "amount", "frequency", "next_run_date", "end_date"],
}

_ACTOR = "COALESCE((SELECT user_id FROM audit_context LIMIT 1), 'system')"
_CHANNEL = "COALESCE((SELECT channel FROM audit_context LIMIT 1), 'SYSTEM')"


def _triggers():
    out = []
    for table in IMMUTABLE_TABLES:
        for op in ("UPDATE", "DELETE"):
            out.append(f"CREATE TRIGGER IF NOT EXISTS trg_{table}_no_{op.lower()} BEFORE {op} ON {table} "
                       f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;")
    out.append("CREATE TRIGGER IF NOT EXISTS trg_accounts_no_overdraft BEFORE UPDATE OF balance ON accounts "
               "WHEN NEW.balance < 0 BEGIN SELECT RAISE(ABORT, 'negative balance'); END;")
    for table, cols in AUDITED.items():
        def snap(prefix):
            return "json_object(" + ", ".join(f"'{c}', {prefix}.{c}" for c in cols) + ")"
        changed = " OR ".join(f"OLD.{c} IS NOT NEW.{c}" for c in cols)
        out.append(
            f"CREATE TRIGGER IF NOT EXISTS trg_{table}_audit_ins AFTER INSERT ON {table} BEGIN "
            f"INSERT INTO entity_history (entity_type, entity_id, op, user_id, channel, after) "
            f"VALUES ('{table}', NEW.id, 'INSERT', {_ACTOR}, {_CHANNEL}, {snap('NEW')}); END;")
        out.append(
            f"CREATE TRIGGER IF NOT EXISTS trg_{table}_audit_upd AFTER UPDATE ON {table} WHEN {changed} BEGIN "
            f"INSERT INTO entity_history (entity_type, entity_id, op, user_id, channel, before, after) "
            f"VALUES ('{table}', NEW.id, 'UPDATE', {_ACTOR}, {_CHANNEL}, {snap('OLD')}, {snap('NEW')}); END;")
    return "\n".join(out)


class CBSConnection(sqlite3.Connection):
    """Connection carrying the acting user/channel used to attribute audit records."""
    actor = "system"
    channel = "SYSTEM"
    depth = 0


def connect(path=":memory:", init=True):
    conn = sqlite3.connect(path, factory=CBSConnection, isolation_level=None, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if path != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    if init:
        _init(conn)
    return conn


def _init(conn):
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    existing = conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'customers'").fetchone()
    if existing and version != SCHEMA_VERSION:
        raise RuntimeError(f"Database schema version {version} is not supported (expected "
                           f"{SCHEMA_VERSION}); create a new database file.")
    conn.executescript(SCHEMA + _triggers())
    with tx(conn):
        conn.execute("INSERT OR IGNORE INTO branches (id, code, name) VALUES (1, 'HQ', 'Head Office')")
        conn.executemany("INSERT OR IGNORE INTO currencies (code, name) VALUES (?, ?)", CURRENCIES)
        conn.executemany("INSERT OR IGNORE INTO kyc_tiers (level, name, daily_limit, monthly_limit) "
                         "VALUES (?, ?, ?, ?)", KYC_TIERS)
        conn.executemany("INSERT OR IGNORE INTO gl_accounts (code, name, category) VALUES (?, ?, ?)",
                         CHART_OF_ACCOUNTS)
        conn.execute("INSERT OR IGNORE INTO system_state (key, value) VALUES ('business_date', ?)",
                     (date.today().isoformat(),))
        for code, rate in RATE_SEEDS:
            conn.execute("INSERT INTO product_rates (code, rate, effective_from, set_by) "
                         "SELECT ?, ?, '1970-01-01', 'system' "
                         "WHERE NOT EXISTS (SELECT 1 FROM product_rates WHERE code = ?)", (code, rate, code))
    if not conn.execute("SELECT 1 FROM audit_context").fetchone():
        conn.execute("INSERT INTO audit_context (user_id, channel) VALUES ('system', 'SYSTEM')")
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


@contextmanager
def tx(conn):
    """Atomic unit of work. Outermost: BEGIN IMMEDIATE (exclusive writer). Nested: savepoint."""
    if conn.in_transaction:
        conn.depth += 1
        name = f"sp{conn.depth}"
        conn.execute(f"SAVEPOINT {name}")
        try:
            yield conn
        except BaseException:
            conn.execute(f"ROLLBACK TO {name}")
            conn.execute(f"RELEASE {name}")
            raise
        else:
            conn.execute(f"RELEASE {name}")
        finally:
            conn.depth -= 1
    else:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("UPDATE audit_context SET user_id = ?, channel = ?", (conn.actor, conn.channel))
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")


def business_date(conn) -> date:
    return date.fromisoformat(conn.execute(
        "SELECT value FROM system_state WHERE key = 'business_date'").fetchone()[0])


def set_business_date(conn, value: date):
    conn.execute("UPDATE system_state SET value = ? WHERE key = 'business_date'", (value.isoformat(),))


def to_minor(amount) -> int:
    """Convert a decimal amount (str/int/float/Decimal) to integer minor units."""
    value = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return int(value * 100)


def to_major(minor: int) -> str:
    return str((Decimal(minor) / 100).quantize(Decimal("0.01")))
