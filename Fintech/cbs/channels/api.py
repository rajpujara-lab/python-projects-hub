"""JSON-over-HTTP channel gateway for mobile, web, ATM, branch and back-office (SYSTEM) clients.

Authentication: `X-API-Key` maps to a principal (channel, user, roles). The channel and user are
derived from the key, never from client input, so limits and audit records cannot be spoofed.

Idempotency: money-moving POSTs require an `Idempotency-Key` header. A repeated key with the same
request replays the stored response (`Idempotent-Replay: true`); with a different request it is
rejected (422). Key bookkeeping commits atomically with the business change.
"""
import hashlib
import hmac
import json
import logging
import os
import re
import threading
from dataclasses import dataclass
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from .. import (accounts, approvals, clearing, compliance, customers, db, deposits, eod, events, forex, fx, ledger,
                loans, products, standing, statements, transactions, warehouse)
from ..errors import CBSError

log = logging.getLogger("cbs.api")
MAX_BODY = 1_000_000
CONFIG = {"dw_path": None}


@dataclass(frozen=True)
class Principal:
    channel: str
    user: str
    roles: frozenset = frozenset()


# Demo keys only. Override with CBS_API_KEYS="key:CHANNEL[:user[:ROLE+ROLE]],..." for anything real.
DEFAULT_KEYS = {
    "demo-branch-key": Principal("BRANCH", "teller1", frozenset({"MAKER"})),
    "demo-checker-key": Principal("BRANCH", "supervisor1", frozenset({"CHECKER"})),
    "demo-mobile-key": Principal("MOBILE", "mobile-app"),
    "demo-web-key": Principal("WEB", "web-portal"),
    "demo-atm-key": Principal("ATM", "atm-network"),
    "demo-system-key": Principal("SYSTEM", "system", frozenset({"ADMIN", "MAKER"})),
}

CUSTOMER_SELF_SERVICE = {
    "account.get", "account.statement", "transfer", "clearing.outward", "bill.pay", "fd.open", "rd.open",
    "deposit.close_early", "fx.convert", "fx.rates", "si.create", "si.get", "si.cancel", "si.executions",
    "loan.get", "loan.schedule", "loan.repay", "statement.list", "statement.pdf", "approval.get",
}
PERMISSIONS = {
    "BRANCH": "*",
    "SYSTEM": "*",
    "MOBILE": CUSTOMER_SELF_SERVICE,
    "WEB": CUSTOMER_SELF_SERVICE,
    "ATM": {"account.get", "account.statement", "withdraw"},
}
ROLE_REQUIRED = {
    "approval.decide": "CHECKER", "rate.propose": "MAKER", "eod.run": "ADMIN", "fx.rate.set": "ADMIN",
    "fx.revalue": "ADMIN", "events.dispatch": "ADMIN", "webhook.create": "ADMIN", "notifications.list": "ADMIN",
}
MONEY_ACTIONS = {"deposit", "withdraw", "transfer", "bill.pay", "clearing.outward", "clearing.inward", "fd.open",
                 "rd.open", "deposit.close_early", "deposit.mature", "loan.repay", "fx.convert", "interest"}


def load_keys():
    raw = os.environ.get("CBS_API_KEYS")
    if not raw:
        return dict(DEFAULT_KEYS)
    keys = {}
    for entry in raw.split(","):
        parts = [p.strip() for p in entry.split(":")]
        if len(parts) >= 2 and parts[0] and parts[1].upper() in PERMISSIONS:
            channel = parts[1].upper()
            user = parts[2] if len(parts) > 2 and parts[2] else channel.lower()
            roles = frozenset(r.upper() for r in parts[3].split("+")) if len(parts) > 3 and parts[3] else frozenset()
            keys[parts[0]] = Principal(channel, user, roles)
    return keys


def money(row, *fields):
    out = dict(row)
    for f in fields:
        if f in out and out[f] is not None:
            out[f] = db.to_major(out[f])
    return out


def fmt_account(a):
    return money(a, "balance", "principal", "monthly_installment")


def fmt_loan(loan):
    out = money(loan, "principal", "processing_fee", "outstanding_principal", "accrued_interest")
    out["collaterals"] = [money(c, "value") for c in loan.get("collaterals", [])]
    return out


def req(body, *names):
    missing = [n for n in names if body.get(n) in (None, "")]
    if missing:
        raise CBSError(f"Missing field(s): {', '.join(missing)}")
    return [body[n] for n in names]


def parse_date(value, field):
    try:
        return date.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        raise CBSError(f"{field} must be YYYY-MM-DD")


def int_param(value, field):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise CBSError(f"{field} must be an integer")


# --- route handlers: (conn, principal, path_params, body, query) -> (status, payload) ---

def h_create_customer(conn, pr, p, b, q):
    name, dob, phone = req(b, "name", "dob", "phone")
    return 201, customers.create_customer(conn, name, dob, phone, b.get("email"), b.get("address"), pr.channel,
                                          b.get("branch_id", 1))


def h_get_customer(conn, pr, p, b, q):
    return 200, customers.get_customer(conn, int(p[0]))


def h_kyc_tiers(conn, pr, p, b, q):
    return 200, [money(t, "daily_limit", "monthly_limit") for t in customers.list_tiers(conn)]


def h_submit_kyc(conn, pr, p, b, q):
    doc_type, doc_number = req(b, "doc_type", "doc_number")
    return 200, customers.submit_kyc(conn, int(p[0]), doc_type, doc_number, b.get("level", 1), pr.channel)


def h_review_kyc(conn, pr, p, b, q):
    return 200, customers.review_kyc(conn, int(p[0]), bool(b.get("approve", False)), pr.channel)


def h_open_account(conn, pr, p, b, q):
    customer_id, account_type = req(b, "customer_id", "account_type")
    return 201, fmt_account(accounts.open_account(conn, customer_id, account_type, b.get("currency"), pr.channel))


def h_get_account(conn, pr, p, b, q):
    return 200, fmt_account(accounts.get_account(conn, p[0]))


def h_set_status(conn, pr, p, b, q):
    (status,) = req(b, "status")
    return 200, fmt_account(accounts.set_status(conn, p[0], status, pr.channel, b.get("expected_version")))


def h_statement_txns(conn, pr, p, b, q):
    return 200, [money(t, "amount", "base_amount", "balance_after") for t in accounts.statement(conn, p[0])]


def h_deposit(conn, pr, p, b, q):
    (amount,) = req(b, "amount")
    return 200, transactions.deposit(conn, p[0], amount, pr.channel, b.get("narrative", "Cash deposit"))


def h_withdraw(conn, pr, p, b, q):
    (amount,) = req(b, "amount")
    return 200, transactions.withdraw(conn, p[0], amount, pr.channel, b.get("narrative", "Cash withdrawal"))


def h_bill_pay(conn, pr, p, b, q):
    amount, code, ref = req(b, "amount", "biller_code", "biller_ref")
    return 200, transactions.pay_bill(conn, p[0], amount, code, ref, pr.channel)


def h_interest(conn, pr, p, b, q):
    return 200, deposits.credit_accrued_interest(conn, p[0], pr.channel)


def h_transfer(conn, pr, p, b, q):
    from_acc, to_acc, amount = req(b, "from_account", "to_account", "amount")
    narrative = b.get("narrative", "Fund transfer")
    source, _ = accounts.get_account(conn, from_acc), accounts.get_account(conn, to_acc)
    if approvals.needs_approval(conn, source["currency"], transactions.parse_amount(amount)):
        approval = approvals.submit(conn, "TRANSFER", {"from_account": from_acc, "to_account": to_acc,
                                                       "amount": str(amount), "narrative": narrative,
                                                       "channel": pr.channel}, pr.user, pr.channel)
        return 202, {"status": "PENDING_APPROVAL", "approval": approval}
    return 200, transactions.transfer(conn, from_acc, to_acc, amount, pr.channel, narrative)


def h_outward(conn, pr, p, b, q):
    acc, amount, bank, benef = req(b, "account_number", "amount", "beneficiary_bank", "beneficiary_account")
    source = accounts.get_account(conn, acc)
    if approvals.needs_approval(conn, source["currency"], transactions.parse_amount(amount)):
        approval = approvals.submit(conn, "CLEARING_OUT", {
            "account_number": acc, "amount": str(amount), "beneficiary_bank": bank, "beneficiary_account": benef,
            "channel": pr.channel}, pr.user, pr.channel)
        return 202, {"status": "PENDING_APPROVAL", "approval": approval}
    return 201, clearing.outward_payment(conn, acc, amount, bank, benef, pr.channel)


def h_inward(conn, pr, p, b, q):
    acc, amount, bank = req(b, "account_number", "amount", "remitter_bank")
    return 200, clearing.inward_credit(conn, acc, amount, bank, pr.channel)


def h_settle(conn, pr, p, b, q):
    return 200, clearing.settle(conn, p[0], pr.channel)


def h_reject(conn, pr, p, b, q):
    return 200, clearing.reject(conn, p[0], pr.channel)


def h_open_fd(conn, pr, p, b, q):
    source, amount, term = req(b, "source_account", "amount", "term_months")
    return 201, fmt_account(deposits.open_fixed_deposit(conn, source, amount, term, b.get("compounding"), pr.channel))


def h_open_rd(conn, pr, p, b, q):
    source, amount, term = req(b, "source_account", "monthly_amount", "term_months")
    return 201, fmt_account(deposits.open_recurring_deposit(conn, source, amount, term, b.get("compounding"),
                                                            pr.channel))


def h_mature(conn, pr, p, b, q):
    return 200, deposits.mature_deposit(conn, p[0], parse_date(b.get("as_of"), "as_of"), pr.channel)


def h_close_early(conn, pr, p, b, q):
    return 200, deposits.close_early(conn, p[0], parse_date(b.get("as_of"), "as_of"), pr.channel)


def h_apply_loan(conn, pr, p, b, q):
    cid, acc, amount, rate, term = req(b, "customer_id", "account_number", "amount", "annual_rate", "term_months")
    loan = loans.apply_for_loan(conn, cid, acc, amount, rate, term, b.get("collaterals"), b.get("guarantors"),
                                b.get("grace_days", 5), pr.user, pr.channel)
    return 202, {"status": "PENDING_APPROVAL", "loan": fmt_loan(loan), "approval_id": loan["approval_id"]}


def h_get_loan(conn, pr, p, b, q):
    return 200, fmt_loan(loans.get_loan(conn, int(p[0])))


def h_schedule(conn, pr, p, b, q):
    return 200, [money(r, "principal_due", "interest_due", "fee_due") for r in loans.get_schedule(conn, int(p[0]))]


def h_repay(conn, pr, p, b, q):
    return 200, loans.repay_next_installment(conn, int(p[0]), pr.channel)


def h_si_create(conn, pr, p, b, q):
    cid, source, kind, freq = req(b, "customer_id", "source_account", "kind", "frequency")
    si = standing.create(conn, cid, source, kind, freq, b.get("amount"), b.get("start_date"), b.get("end_date"),
                         b.get("target_account"), b.get("biller_code"), b.get("biller_ref"), b.get("loan_id"),
                         b.get("max_retries", 3), pr.channel)
    return 201, money(si, "amount")


def h_si_get(conn, pr, p, b, q):
    return 200, money(standing.get(conn, int(p[0])), "amount")


def h_si_cancel(conn, pr, p, b, q):
    return 200, money(standing.cancel(conn, int(p[0]), pr.channel), "amount")


def h_si_executions(conn, pr, p, b, q):
    return 200, standing.executions(conn, int(p[0]))


def h_fx_rates(conn, pr, p, b, q):
    return 200, fx.list_rates(conn)


def h_fx_set(conn, pr, p, b, q):
    currency, rate = req(b, "currency", "rate")
    return 201, fx.set_rate(conn, currency, rate, parse_date(b.get("date"), "date"), b.get("source", "manual"),
                            pr.channel)


def h_fx_convert(conn, pr, p, b, q):
    from_acc, to_acc, amount = req(b, "from_account", "to_account", "amount")
    return 200, forex.convert(conn, from_acc, to_acc, amount, pr.channel)


def h_fx_revalue(conn, pr, p, b, q):
    return 200, forex.revalue(conn, channel=pr.channel)


def h_approvals(conn, pr, p, b, q):
    return 200, approvals.list_approvals(conn, (q.get("status") or [None])[0])


def h_approval_get(conn, pr, p, b, q):
    approval = approvals.get(conn, int(p[0]))
    if pr.channel in ("MOBILE", "WEB", "ATM") and approval["maker"] != pr.user:
        raise CBSError("Approval not found", 404)
    return 200, approval


def h_approve(conn, pr, p, b, q):
    return 200, approvals.decide(conn, int(p[0]), pr.user, True, b.get("comment", ""), pr.channel)


def h_decline(conn, pr, p, b, q):
    return 200, approvals.decide(conn, int(p[0]), pr.user, False, b.get("comment", ""), pr.channel)


def h_rate_propose(conn, pr, p, b, q):
    code, rate = req(b, "code", "rate")
    approval = products.propose_change(conn, code, rate, b.get("effective_from"), pr.user, pr.channel)
    return 202, {"status": "PENDING_APPROVAL", "approval": approval}


def h_rates(conn, pr, p, b, q):
    return 200, products.list_rates(conn)


def h_alerts(conn, pr, p, b, q):
    return 200, compliance.list_alerts(conn, (q.get("status") or [None])[0])


def h_alert_resolve(conn, pr, p, b, q):
    return 200, compliance.resolve_alert(conn, int(p[0]), pr.user, b.get("note", ""))


def h_history(conn, pr, p, b, q):
    entity = (q.get("entity_type") or [""])[0]
    if entity not in db.AUDITED:
        raise CBSError(f"entity_type must be one of {sorted(db.AUDITED)}")
    entity_id = int_param((q.get("entity_id") or [None])[0], "entity_id")
    rows = conn.execute("SELECT * FROM entity_history WHERE entity_type = ? AND entity_id = ? ORDER BY id",
                        (entity, entity_id)).fetchall()
    return 200, [{**dict(r), "before": json.loads(r["before"]) if r["before"] else None,
                  "after": json.loads(r["after"]) if r["after"] else None} for r in rows]


def h_audit_log(conn, pr, p, b, q):
    return 200, [dict(r) for r in conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 200")]


def h_trial_balance(conn, pr, p, b, q):
    tb = ledger.trial_balance(conn)
    for row in tb["accounts"]:
        row["debit"], row["credit"] = db.to_major(row["debit"]), db.to_major(row["credit"])
    tb["total_debit"], tb["total_credit"] = db.to_major(tb["total_debit"]), db.to_major(tb["total_credit"])
    return 200, tb


def h_reconcile(conn, pr, p, b, q):
    return 200, ledger.reconcile(conn)


def h_eod_run(conn, pr, p, b, q):
    dw = warehouse.connect(CONFIG["dw_path"]) if CONFIG["dw_path"] else None
    try:
        return 200, eod.run(conn, dw)
    finally:
        if dw:
            dw.close()


def h_eod_status(conn, pr, p, b, q):
    return 200, eod.status(conn)


def h_stmt_generate(conn, pr, p, b, q):
    (period,) = req(b, "period")
    if not re.fullmatch(r"\d{4}-\d{2}", str(period)):
        raise CBSError("period must be YYYY-MM")
    start = parse_date(f"{period}-01", "period")
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return 201, money(statements.generate(conn, p[0], start, end), "opening_balance", "closing_balance")


def h_stmt_list(conn, pr, p, b, q):
    return 200, [money(s, "opening_balance", "closing_balance") for s in statements.list_for_account(conn, p[0])]


def h_stmt_pdf(conn, pr, p, b, q):
    return 200, statements.get_pdf(conn, int(p[0]))


def h_report_summary(conn, pr, p, b, q):
    if not CONFIG["dw_path"]:
        raise CBSError("Warehouse is not configured", 503)
    dw = warehouse.connect(CONFIG["dw_path"])
    try:
        rows = warehouse.daily_summary(dw, (q.get("date_from") or [None])[0], (q.get("date_to") or [None])[0])
        branches = warehouse.branch_summary(dw)
    finally:
        dw.close()
    return 200, {"daily": [money(r, "base_total") for r in rows],
                 "branches": [money(r, "base_total", "net_flow") for r in branches]}


def h_dispatch(conn, pr, p, b, q):
    return 200, events.dispatch(conn)


def h_notifications(conn, pr, p, b, q):
    return 200, events.list_notifications(conn)


def h_webhook_create(conn, pr, p, b, q):
    (url,) = req(b, "url")
    return 201, events.add_webhook(conn, url, b.get("event_types", "*"), b.get("secret"))


ACC = r"(\d{12})"
REF = r"([0-9A-F]{12})"
ROUTES = [
    ("POST", r"/customers", "customer.create", h_create_customer),
    ("GET", r"/customers/(\d+)", "customer.get", h_get_customer),
    ("GET", r"/kyc/tiers", "kyc.tiers", h_kyc_tiers),
    ("POST", r"/customers/(\d+)/kyc", "kyc.submit", h_submit_kyc),
    ("POST", r"/customers/(\d+)/kyc/review", "kyc.review", h_review_kyc),
    ("POST", r"/accounts", "account.open", h_open_account),
    ("GET", rf"/accounts/{ACC}", "account.get", h_get_account),
    ("POST", rf"/accounts/{ACC}/status", "account.status", h_set_status),
    ("GET", rf"/accounts/{ACC}/statement", "account.statement", h_statement_txns),
    ("POST", rf"/accounts/{ACC}/deposit", "deposit", h_deposit),
    ("POST", rf"/accounts/{ACC}/withdraw", "withdraw", h_withdraw),
    ("POST", rf"/accounts/{ACC}/bill-payments", "bill.pay", h_bill_pay),
    ("POST", rf"/accounts/{ACC}/interest", "interest", h_interest),
    ("POST", rf"/accounts/{ACC}/statements", "statement.generate", h_stmt_generate),
    ("GET", rf"/accounts/{ACC}/statements", "statement.list", h_stmt_list),
    ("GET", r"/statements/(\d+)/pdf", "statement.pdf", h_stmt_pdf),
    ("POST", r"/transfers", "transfer", h_transfer),
    ("POST", r"/fixed-deposits", "fd.open", h_open_fd),
    ("POST", r"/recurring-deposits", "rd.open", h_open_rd),
    ("POST", rf"/deposits/{ACC}/mature", "deposit.mature", h_mature),
    ("POST", rf"/deposits/{ACC}/close-early", "deposit.close_early", h_close_early),
    ("POST", r"/loans", "loan.apply", h_apply_loan),
    ("GET", r"/loans/(\d+)", "loan.get", h_get_loan),
    ("GET", r"/loans/(\d+)/schedule", "loan.schedule", h_schedule),
    ("POST", r"/loans/(\d+)/repay", "loan.repay", h_repay),
    ("POST", r"/standing-instructions", "si.create", h_si_create),
    ("GET", r"/standing-instructions/(\d+)", "si.get", h_si_get),
    ("POST", r"/standing-instructions/(\d+)/cancel", "si.cancel", h_si_cancel),
    ("GET", r"/standing-instructions/(\d+)/executions", "si.executions", h_si_executions),
    ("POST", r"/clearing/outward", "clearing.outward", h_outward),
    ("POST", r"/clearing/inward", "clearing.inward", h_inward),
    ("POST", rf"/clearing/{REF}/settle", "clearing.settle", h_settle),
    ("POST", rf"/clearing/{REF}/reject", "clearing.reject", h_reject),
    ("GET", r"/fx/rates", "fx.rates", h_fx_rates),
    ("POST", r"/fx/rates", "fx.rate.set", h_fx_set),
    ("POST", r"/fx/convert", "fx.convert", h_fx_convert),
    ("POST", r"/fx/revalue", "fx.revalue", h_fx_revalue),
    ("GET", r"/approvals", "approval.list", h_approvals),
    ("GET", r"/approvals/(\d+)", "approval.get", h_approval_get),
    ("POST", r"/approvals/(\d+)/approve", "approval.decide", h_approve),
    ("POST", r"/approvals/(\d+)/reject", "approval.decide", h_decline),
    ("POST", r"/rates", "rate.propose", h_rate_propose),
    ("GET", r"/rates", "rate.list", h_rates),
    ("GET", r"/compliance/alerts", "compliance.read", h_alerts),
    ("GET", r"/compliance/flags", "compliance.read", h_alerts),
    ("POST", r"/compliance/alerts/(\d+)/resolve", "compliance.resolve", h_alert_resolve),
    ("GET", r"/audit/history", "audit.read", h_history),
    ("GET", r"/audit/log", "audit.read", h_audit_log),
    ("GET", r"/ledger/trial-balance", "ledger.read", h_trial_balance),
    ("GET", r"/ledger/reconciliation", "ledger.read", h_reconcile),
    ("POST", r"/eod/run", "eod.run", h_eod_run),
    ("GET", r"/eod/status", "eod.status", h_eod_status),
    ("GET", r"/reports/summary", "report.read", h_report_summary),
    ("POST", r"/events/dispatch", "events.dispatch", h_dispatch),
    ("GET", r"/notifications", "notifications.list", h_notifications),
    ("POST", r"/webhooks", "webhook.create", h_webhook_create),
]
COMPILED = [(m, re.compile(rf"^{pat}$"), action, fn) for m, pat, action, fn in ROUTES]


def allowed(principal, action):
    perms = PERMISSIONS[principal.channel]
    if perms != "*" and action not in perms:
        return False
    role = ROLE_REQUIRED.get(action)
    return role is None or role in principal.roles


def execute(conn, pr, action, fn, params, body, query, method, path, key):
    """Run a handler; with an idempotency key, claim/replay it atomically with the business change."""
    conn.actor, conn.channel = pr.user, pr.channel
    if method == "GET" or not key:
        status, payload = fn(conn, pr, params, body, query)
        return status, payload, False
    scope = f"{pr.channel}:{pr.user}"
    digest = hashlib.sha256(f"{method} {path}\n{json.dumps(body, sort_keys=True)}".encode()).hexdigest()
    with db.tx(conn):
        row = conn.execute("SELECT request_hash, status_code, response FROM idempotency_keys "
                           "WHERE scope = ? AND key = ?", (scope, key)).fetchone()
        if row:
            if row["request_hash"] != digest:
                raise CBSError("Idempotency-Key was already used with a different request", 422)
            return row["status_code"], json.loads(row["response"]), True
        try:
            with db.tx(conn):
                status, payload = fn(conn, pr, params, body, query)
        except CBSError as exc:
            if exc.status >= 500:
                raise
            status, payload = exc.status, {"error": exc.message}
        conn.execute("INSERT INTO idempotency_keys (scope, key, request_hash, status_code, response) "
                     "VALUES (?, ?, ?, ?, ?)", (scope, key, digest, status, json.dumps(payload, default=str)))
    return status, payload, False


def make_handler(db_path, keys):
    class Handler(BaseHTTPRequestHandler):
        server_version = "CBS/2.0"

        def _send(self, status, payload, replayed=False):
            if isinstance(payload, bytes):
                data, ctype = payload, "application/pdf"
            else:
                data, ctype = json.dumps(payload, default=str).encode(), "application/json"
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            if replayed:
                self.send_header("Idempotent-Replay", "true")
            self.end_headers()
            self.wfile.write(data)

        def _principal(self):
            supplied = self.headers.get("X-API-Key", "").encode()
            found = None
            for key, principal in keys.items():  # constant-time comparison against every key
                if hmac.compare_digest(supplied, key.encode()):
                    found = principal
            return found

        def _dispatch(self, method):
            parts = urlsplit(self.path)
            path, query = parts.path.rstrip("/") or "/", parse_qs(parts.query)
            principal = self._principal()
            if principal is None:
                return self._send(401, {"error": "Invalid or missing API key"})
            matched_path = False
            for route_method, pattern, action, fn in COMPILED:
                m = pattern.match(path)
                if not m:
                    continue
                matched_path = True
                if route_method != method:
                    continue
                if not allowed(principal, action):
                    return self._send(403, {"error": f"{principal.channel}/{principal.user} may not perform {action}"})
                try:
                    body, key = {}, self.headers.get("Idempotency-Key")
                    if method == "POST":
                        length = int(self.headers.get("Content-Length") or 0)
                        if length < 0:
                            raise CBSError("Invalid Content-Length")
                        if length > MAX_BODY:
                            raise CBSError("Request body too large", 413)
                        body = json.loads((self.rfile.read(length) if length else b"") or b"{}")
                        if not isinstance(body, dict):
                            raise CBSError("JSON body must be an object")
                        if action in MONEY_ACTIONS and not key:
                            raise CBSError("Idempotency-Key header is required for this operation")
                        if key is not None and not 1 <= len(key) <= 128:
                            raise CBSError("Idempotency-Key must be 1-128 characters")
                    conn = db.connect(db_path, init=False)
                    try:
                        status, payload, replayed = execute(conn, principal, action, fn, m.groups(), body, query,
                                                            method, path, key)
                    finally:
                        conn.close()
                    return self._send(status, payload, replayed)
                except CBSError as e:
                    return self._send(e.status, {"error": e.message})
                except (json.JSONDecodeError, ValueError):
                    return self._send(400, {"error": "Malformed request"})
                except Exception:
                    log.exception("Unhandled error")
                    return self._send(500, {"error": "Internal error"})
            self._send(405 if matched_path else 404, {"error": "Not found"})

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def log_message(self, fmt, *args):
            log.info("%s %s", self.address_string(), fmt % args)

    return Handler


def create_server(db_path, host="127.0.0.1", port=8080, keys=None, dw_path=None):
    db.connect(db_path).close()  # create/upgrade schema once
    CONFIG["dw_path"] = dw_path
    return ThreadingHTTPServer((host, port), make_handler(db_path, keys or load_keys()))


def _dispatcher(db_path, stop, interval=2.0):
    conn = db.connect(db_path, init=False)
    conn.actor = "dispatcher"
    while not stop.is_set():
        try:
            events.dispatch(conn)
        except Exception:
            log.exception("Notification dispatch failed")
        stop.wait(interval)
    conn.close()


def serve(db_path="cbs.db", host="127.0.0.1", port=8080, dw_path=None):
    logging.basicConfig(level=logging.INFO)
    server = create_server(db_path, host, port, dw_path=dw_path)
    stop = threading.Event()
    threading.Thread(target=_dispatcher, args=(db_path, stop), daemon=True).start()
    log.info("CBS API listening on http://%s:%s", host, port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
