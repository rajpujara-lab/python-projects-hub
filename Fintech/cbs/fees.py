"""Account fees: accrued at period end, posted when the account can pay (retried each EOD)."""
from . import db, ledger
from .compliance import audit
from .transactions import DEPOSITS, new_ref, post_entry

FEE_INCOME = "4100"
MAINTENANCE_FEE = 5_00                 # monthly, current accounts in base currency
MAINTENANCE_WAIVER_BALANCE = 10_000_00  # no fee when the balance is at/above this


def accrue_monthly_maintenance(conn, as_of):
    count = 0
    with db.tx(conn):
        for acct in conn.execute(
                "SELECT id FROM accounts WHERE type = 'CURRENT' AND status = 'ACTIVE' AND currency = ? "
                "AND balance < ?", (db.BASE_CURRENCY, MAINTENANCE_WAIVER_BALANCE)).fetchall():
            cur = conn.execute("INSERT OR IGNORE INTO fee_accruals (account_id, fee_code, amount, accrual_date) "
                               "VALUES (?, 'MAINTENANCE', ?, ?)", (acct["id"], MAINTENANCE_FEE, as_of.isoformat()))
            count += cur.rowcount
    return count


def post_accrued(conn, channel="SYSTEM"):
    """Post accrued fees to accounts with sufficient funds; the rest stay ACCRUED for the next run."""
    posted = deferred = 0
    with db.tx(conn):
        for fee in conn.execute("SELECT f.*, a.balance, a.currency, a.status AS account_status FROM fee_accruals f "
                                "JOIN accounts a ON a.id = f.account_id WHERE f.status = 'ACCRUED' "
                                "ORDER BY f.id").fetchall():
            if (fee["account_status"] != "ACTIVE" or fee["balance"] < fee["amount"]
                    or fee["currency"] != db.BASE_CURRENCY):
                deferred += 1
                continue
            ref = new_ref()
            post_entry(conn, fee["account_id"], "FEE", fee["amount"], channel, ref, f"{fee['fee_code']} fee",
                       credit=False)
            ledger.post(conn, ref, [(DEPOSITS, fee["amount"], 0), (FEE_INCOME, 0, fee["amount"])], "Account fee")
            conn.execute("UPDATE fee_accruals SET status = 'POSTED', posted_ref = ? WHERE id = ?", (ref, fee["id"]))
            audit(conn, channel, "FEE_POSTED", f"ref={ref} account_id={fee['account_id']} amount={fee['amount']}")
            posted += 1
    return {"posted": posted, "deferred": deferred}
