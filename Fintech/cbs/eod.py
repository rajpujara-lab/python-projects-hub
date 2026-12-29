"""End-of-day batch: closes the accounting business day.

The whole run is one atomic transaction (day-end cut-off: other writers wait). If any step fails or
the books do not reconcile, nothing is committed, the failure is recorded, and the day stays open
so the run can be repeated after the cause is fixed.
"""
import json
from datetime import timedelta

from . import db, deposits, events, fees, forex, ledger, loans, standing, statements, warehouse
from .compliance import audit
from .errors import CBSError


def _month_end_credit(conn, bd):
    if (bd + timedelta(days=1)).day != 1:
        return None
    return {"interest_credited": deposits.credit_all_accrued(conn),
            "maintenance_fees_accrued": fees.accrue_monthly_maintenance(conn, bd)}


def _statements(conn, bd):
    if (bd + timedelta(days=1)).day != 1:
        return None
    return {"statements": statements.generate_month_end(conn, bd.replace(day=1), bd)}


STEPS = [
    ("loan_interest_accrual", lambda c, bd: loans.accrue_interest(c, bd)),
    ("loan_late_fees", lambda c, bd: loans.assess_late_fees(c, bd)),
    ("savings_interest_accrual", lambda c, bd: deposits.accrue_daily_interest(c, bd)),
    ("deposit_capitalization", lambda c, bd: deposits.capitalize_due(c, bd)),
    ("rd_installments", lambda c, bd: deposits.process_rd_installments(c, bd)),
    ("standing_instructions", lambda c, bd: standing.process_due(c, bd)),
    ("deposit_maturities", lambda c, bd: deposits.process_maturities(c, bd)),
    ("month_end_credit", _month_end_credit),
    ("fee_posting", lambda c, bd: fees.post_accrued(c)),
    ("fx_revaluation", lambda c, bd: forex.revalue(c, bd)),
    ("statements", _statements),
]


def _record_failure(conn, bd, message):
    with db.tx(conn):
        conn.execute("INSERT OR REPLACE INTO eod_runs (business_date, status, started_at, finished_at, summary) "
                     "VALUES (?, 'FAILED', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, ?)",
                     (bd.isoformat(), json.dumps({"error": message})))


def run(conn, dw=None):
    """Close the current business day and open the next one. Optionally load the warehouse."""
    bd = db.business_date(conn)
    step_name = "start"
    try:
        with db.tx(conn):
            done = conn.execute("SELECT 1 FROM eod_runs WHERE business_date = ? AND status = 'COMPLETED'",
                                (bd.isoformat(),)).fetchone()
            if done:
                raise CBSError(f"Business day {bd.isoformat()} is already closed", 409)
            summary = {}
            for step_name, step in STEPS:
                with db.tx(conn):
                    summary[step_name] = step(conn, bd)
            step_name = "reconciliation"
            reconciliation = ledger.reconcile(conn)
            if not reconciliation["balanced"]:
                raise CBSError(f"Books do not reconcile: {json.dumps(reconciliation['breaks'])[:300]}", 500)
            next_day = bd + timedelta(days=1)
            conn.execute("INSERT OR REPLACE INTO eod_runs (business_date, status, started_at, finished_at, summary) "
                         "VALUES (?, 'COMPLETED', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, ?)",
                         (bd.isoformat(), json.dumps(summary)))
            db.set_business_date(conn, next_day)
            audit(conn, "SYSTEM", "EOD_COMPLETED", f"business_date={bd.isoformat()}")
            events.publish(conn, "eod.completed", {"business_date": bd.isoformat(),
                                                    "next_business_date": next_day.isoformat()})
    except CBSError as exc:
        if exc.status != 409:
            _record_failure(conn, bd, f"{step_name}: {exc.message}")
        raise
    except Exception as exc:
        _record_failure(conn, bd, f"{step_name}: {exc}")
        raise CBSError(f"EOD failed at step '{step_name}': {exc}", 500) from exc
    result = {"business_date": bd.isoformat(), "next_business_date": next_day.isoformat(), "steps": summary}
    if dw is not None:
        result["warehouse"] = warehouse.run_etl(conn, dw)
    return result


def status(conn):
    runs = conn.execute("SELECT business_date, status, finished_at FROM eod_runs ORDER BY business_date DESC LIMIT 10")
    return {"business_date": db.business_date(conn).isoformat(), "recent_runs": [dict(r) for r in runs]}
