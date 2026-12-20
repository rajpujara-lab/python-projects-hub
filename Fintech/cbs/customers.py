"""Customer profiles and tiered KYC."""
import re
from datetime import date

from . import db
from .compliance import audit
from .errors import CBSError


def create_customer(conn, name, dob, phone, email=None, address=None, channel="BRANCH", branch_id=1):
    if not name or not name.strip():
        raise CBSError("Name is required")
    try:
        born = date.fromisoformat(dob)
    except (TypeError, ValueError):
        raise CBSError("dob must be YYYY-MM-DD")
    today = date.today()
    age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    if age < 18:
        raise CBSError("Customer must be at least 18 years old")
    if not re.fullmatch(r"\+?\d{7,15}", phone or ""):
        raise CBSError("Invalid phone number")
    with db.tx(conn):
        if not conn.execute("SELECT 1 FROM branches WHERE id = ?", (branch_id,)).fetchone():
            raise CBSError("Unknown branch")
        cur = conn.execute(
            "INSERT INTO customers (name, dob, phone, email, address, branch_id) VALUES (?, ?, ?, ?, ?, ?)",
            (name.strip(), dob, phone, email, address, branch_id),
        )
        audit(conn, channel, "CUSTOMER_CREATED", f"customer_id={cur.lastrowid}")
    return get_customer(conn, cur.lastrowid)


def get_customer(conn, customer_id):
    row = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
    if row is None:
        raise CBSError("Customer not found", 404)
    return dict(row)


def list_tiers(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM kyc_tiers ORDER BY level").fetchall()]


def submit_kyc(conn, customer_id, doc_type, doc_number, level=1, channel="BRANCH"):
    customer = get_customer(conn, customer_id)
    if not doc_type or not doc_number:
        raise CBSError("doc_type and doc_number are required")
    if not isinstance(level, int) or not 1 <= level <= 3:
        raise CBSError("level must be 1, 2 or 3")
    if level <= customer["kyc_level"]:
        raise CBSError(f"Customer already has KYC level {customer['kyc_level']}")
    with db.tx(conn):
        conn.execute(
            "UPDATE customers SET kyc_doc_type = ?, kyc_doc_number = ?, kyc_status = 'SUBMITTED', "
            "kyc_level_requested = ?, version = version + 1 WHERE id = ?",
            (doc_type, doc_number, level, customer_id))
        audit(conn, channel, "KYC_SUBMITTED", f"customer_id={customer_id} level={level}")
    return get_customer(conn, customer_id)


def review_kyc(conn, customer_id, approve, channel="BRANCH"):
    customer = get_customer(conn, customer_id)
    if customer["kyc_status"] != "SUBMITTED":
        raise CBSError("KYC has not been submitted")
    with db.tx(conn):
        if approve:
            conn.execute("UPDATE customers SET kyc_status = 'VERIFIED', kyc_level = kyc_level_requested, "
                         "kyc_level_requested = NULL, version = version + 1 WHERE id = ?", (customer_id,))
        else:  # a rejected upgrade leaves the existing level in force
            status = "VERIFIED" if customer["kyc_level"] >= 1 else "REJECTED"
            conn.execute("UPDATE customers SET kyc_status = ?, kyc_level_requested = NULL, version = version + 1 "
                         "WHERE id = ?", (status, customer_id))
        audit(conn, channel, "KYC_APPROVED" if approve else "KYC_REJECTED", f"customer_id={customer_id}")
    return get_customer(conn, customer_id)


def require_verified(customer):
    if customer["kyc_level"] < 1:
        raise CBSError("Customer KYC is not verified", 403)
