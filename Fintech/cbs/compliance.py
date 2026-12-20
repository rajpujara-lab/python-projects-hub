"""Compliance controls: channel + KYC-tier limits, AML / fraud monitoring, audit trail."""
from datetime import timedelta

from . import db, events
from .errors import CBSError

# Daily outgoing limits per channel, in base-currency minor units. None = unlimited.
DAILY_LIMITS = {
    "ATM": 50_000_00,
    "MOBILE": 200_000_00,
    "WEB": 500_000_00,
    "BRANCH": None,
    "SYSTEM": None,
}
AML_THRESHOLD = 1_000_000_00      # transactions at/above this are flagged for review
VELOCITY_COUNT, VELOCITY_MINUTES = 5, 10
STRUCTURING_MIN_COUNT, STRUCTURING_DAYS = 3, 3
SMURFING_SENDERS = 4
OUTGOING = ("WITHDRAWAL", "TRANSFER_OUT", "CLEARING_OUT", "BILL_PAYMENT")
MONITORED = set(OUTGOING) | {"DEPOSIT", "TRANSFER_IN", "CLEARING_IN"}


def audit(conn, channel, action, detail=""):
    conn.execute("INSERT INTO audit_log (channel, user_id, action, detail) VALUES (?, ?, ?, ?)",
                 (channel, conn.actor, action, detail))


def check_limits(conn, account, channel, base_amount):
    """Enforce channel daily limit and the customer's KYC-tier daily/monthly outgoing limits."""
    if channel not in DAILY_LIMITS:
        raise CBSError(f"Unknown channel '{channel}'", 400)
    bd = db.business_date(conn).isoformat()
    marks = ",".join("?" * len(OUTGOING))
    limit = DAILY_LIMITS[channel]
    if limit is not None:
        used = conn.execute(
            f"SELECT COALESCE(SUM(base_amount), 0) FROM transactions WHERE account_id = ? AND channel = ? "
            f"AND direction = 'DR' AND type IN ({marks}) AND business_date = ?",
            (account["id"], channel, *OUTGOING, bd)).fetchone()[0]
        if used + base_amount > limit:
            raise CBSError(f"Daily limit exceeded for channel {channel}", 403)
    tier = conn.execute("SELECT t.* FROM kyc_tiers t JOIN customers c ON c.kyc_level = t.level WHERE c.id = ?",
                        (account["customer_id"],)).fetchone()
    base_sql = (f"SELECT COALESCE(SUM(t.base_amount), 0) FROM transactions t JOIN accounts a ON a.id = t.account_id "
                f"WHERE a.customer_id = ? AND t.direction = 'DR' AND t.type IN ({marks}) AND ")
    if tier["daily_limit"] is not None:
        used = conn.execute(base_sql + "t.business_date = ?", (account["customer_id"], *OUTGOING, bd)).fetchone()[0]
        if used + base_amount > tier["daily_limit"]:
            raise CBSError(f"KYC level {tier['level']} ({tier['name']}) daily limit exceeded", 403)
    if tier["monthly_limit"] is not None:
        used = conn.execute(base_sql + "substr(t.business_date, 1, 7) = ?",
                            (account["customer_id"], *OUTGOING, bd[:7])).fetchone()[0]
        if used + base_amount > tier["monthly_limit"]:
            raise CBSError(f"KYC level {tier['level']} ({tier['name']}) monthly limit exceeded", 403)


def raise_alert(conn, account_id, ref, rule, severity, reason, detail="", dedupe=True):
    bd = db.business_date(conn).isoformat()
    if dedupe and conn.execute(
            "SELECT 1 FROM compliance_flags WHERE account_id = ? AND rule = ? AND business_date = ? "
            "AND status = 'OPEN'", (account_id, rule, bd)).fetchone():
        return
    cur = conn.execute(
        "INSERT INTO compliance_flags (account_id, ref, rule, severity, reason, detail, business_date) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)", (account_id, ref, rule, severity, reason, detail, bd))
    events.publish(conn, "alert.raised", {"alert_id": cur.lastrowid, "rule": rule, "severity": severity,
                                          "account_id": account_id, "ref": ref})


def monitor(conn, account_id, ref, txn_type, base_amount):
    """Rule-based transaction monitoring. Called right after a monitored entry is posted."""
    if txn_type not in MONITORED:
        return
    bd = db.business_date(conn)
    if base_amount >= AML_THRESHOLD:
        raise_alert(conn, account_id, ref, "HIGH_VALUE", "MEDIUM", "High-value transaction (AML threshold)",
                    f"base_amount={base_amount}", dedupe=False)
    if txn_type in OUTGOING:
        marks = ",".join("?" * len(OUTGOING))
        count = conn.execute(
            f"SELECT COUNT(*) FROM transactions WHERE account_id = ? AND direction = 'DR' AND type IN ({marks}) "
            f"AND created_at >= datetime('now', ?)",
            (account_id, *OUTGOING, f"-{VELOCITY_MINUTES} minutes")).fetchone()[0]
        if count >= VELOCITY_COUNT:
            raise_alert(conn, account_id, ref, "VELOCITY", "MEDIUM",
                        f"{count} outgoing transactions within {VELOCITY_MINUTES} minutes")
    if txn_type == "DEPOSIT":
        since = (bd - timedelta(days=STRUCTURING_DAYS - 1)).isoformat()
        count, total = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(base_amount), 0) FROM transactions WHERE account_id = ? "
            "AND type = 'DEPOSIT' AND business_date >= ? AND base_amount >= ? AND base_amount < ?",
            (account_id, since, AML_THRESHOLD // 2, AML_THRESHOLD)).fetchone()
        if count >= STRUCTURING_MIN_COUNT and total >= AML_THRESHOLD:
            raise_alert(conn, account_id, ref, "STRUCTURING", "HIGH",
                        f"{count} deposits just below the reporting threshold in {STRUCTURING_DAYS} days",
                        f"total={total}")
    if txn_type == "TRANSFER_IN":
        senders, total = conn.execute(
            "SELECT COUNT(DISTINCT o.account_id), COALESCE(SUM(i.base_amount), 0) FROM transactions i "
            "JOIN transactions o ON o.ref = i.ref AND o.type = 'TRANSFER_OUT' "
            "WHERE i.account_id = ? AND i.type = 'TRANSFER_IN' AND i.business_date = ?",
            (account_id, bd.isoformat())).fetchone()
        if senders >= SMURFING_SENDERS and total >= AML_THRESHOLD // 2:
            raise_alert(conn, account_id, ref, "SMURFING", "HIGH",
                        f"Funds received from {senders} distinct accounts in one day", f"total={total}")


def list_alerts(conn, status=None):
    sql, args = "SELECT * FROM compliance_flags", ()
    if status:
        sql, args = sql + " WHERE status = ?", (status.upper(),)
    return [dict(r) for r in conn.execute(sql + " ORDER BY id DESC LIMIT 200", args).fetchall()]


def resolve_alert(conn, alert_id, user, note=""):
    with db.tx(conn):
        row = conn.execute("SELECT status FROM compliance_flags WHERE id = ?", (alert_id,)).fetchone()
        if row is None:
            raise CBSError("Alert not found", 404)
        if row["status"] != "OPEN":
            raise CBSError("Alert already resolved", 409)
        conn.execute("UPDATE compliance_flags SET status = 'RESOLVED', resolved_by = ?, resolution_note = ? "
                     "WHERE id = ?", (user, note, alert_id))
        audit(conn, "BRANCH", "ALERT_RESOLVED", f"alert={alert_id}")
    return dict(conn.execute("SELECT * FROM compliance_flags WHERE id = ?", (alert_id,)).fetchone())
