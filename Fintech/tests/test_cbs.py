import hashlib
import hmac
import json
import os
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

from cbs import (accounts, approvals, clearing, compliance, customers, db, deposits, eod, events, forex, fx, ledger,
                 loans, products, standing, statements, transactions, warehouse)
from cbs.channels.api import Principal, create_server
from cbs.dates import add_months
from cbs.errors import CBSError


def verified_customer(conn, name="Test User", level=1):
    c = customers.create_customer(conn, name, "1990-01-01", "+9779811111111", email="t@example.com")
    customers.submit_kyc(conn, c["id"], "NID", "12345", level)
    customers.review_kyc(conn, c["id"], True)
    return c


def new_loan(conn, cust, account, amount, rate, term, **kw):
    """Apply and have a checker approve; returns the disbursed loan."""
    applied = loans.apply_for_loan(conn, cust["id"], account, amount, rate, term, maker="teller1", **kw)
    approvals.decide(conn, applied["approval_id"], "supervisor1", True)
    return loans.get_loan(conn, applied["id"])


class CBSTestCase(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.cust = verified_customer(self.conn)
        self.sav = accounts.open_account(self.conn, self.cust["id"], "SAVINGS")["number"]
        self.cur = accounts.open_account(self.conn, self.cust["id"], "CURRENT")["number"]
        self.today = db.business_date(self.conn)

    def balance(self, number):
        return accounts.get_account(self.conn, number)["balance"]

    def gl(self, code):
        row = next(r for r in ledger.trial_balance(self.conn)["accounts"] if r["code"] == code)
        return row["debit"], row["credit"]

    def assertBooksOk(self):
        result = ledger.reconcile(self.conn)
        self.assertTrue(result["balanced"], result["breaks"])


# ------------------------------------------------------------------ core ledger & concurrency

class TestLedgerCore(CBSTestCase):
    def test_deposit_withdraw_transfer(self):
        transactions.deposit(self.conn, self.sav, "1000.50")
        transactions.withdraw(self.conn, self.sav, "200")
        transactions.transfer(self.conn, self.sav, self.cur, "300.25")
        self.assertEqual(self.balance(self.sav), 1000_50 - 200_00 - 300_25)
        self.assertEqual(self.balance(self.cur), 300_25)
        self.assertBooksOk()

    def test_insufficient_funds_rolls_back(self):
        transactions.deposit(self.conn, self.sav, "100")
        with self.assertRaises(CBSError):
            transactions.transfer(self.conn, self.sav, self.cur, "150")
        self.assertEqual((self.balance(self.sav), self.balance(self.cur)), (100_00, 0))

    def test_postings_are_append_only(self):
        transactions.deposit(self.conn, self.sav, "10")
        for sql in ("UPDATE transactions SET amount = 1", "DELETE FROM transactions",
                    "UPDATE gl_entries SET debit = 0", "DELETE FROM audit_log"):
            with self.assertRaises(sqlite3.DatabaseError):
                self.conn.execute(sql)

    def test_reconciliation_detects_tampered_balance(self):
        transactions.deposit(self.conn, self.sav, "10")
        self.assertBooksOk()
        self.conn.execute("UPDATE accounts SET balance = balance + 1 WHERE number = ?", (self.sav,))
        result = ledger.reconcile(self.conn)
        self.assertFalse(result["balanced"])
        self.assertEqual({b["check"] for b in result["breaks"]}, {"account_balance", "deposits_vs_gl"})

    def test_stale_version_is_rejected(self):
        version = accounts.get_account(self.conn, self.sav)["version"]
        transactions.deposit(self.conn, self.sav, "5")
        with self.assertRaises(CBSError) as cm:
            accounts.set_status(self.conn, self.sav, "FROZEN", expected_version=version)
        self.assertEqual(cm.exception.status, 409)

    def test_concurrent_withdrawals_never_overdraw(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            path = os.path.join(tmp, "c.db")
            conn = db.connect(path)
            cust = verified_customer(conn)
            number = accounts.open_account(conn, cust["id"], "SAVINGS")["number"]
            transactions.deposit(conn, number, "500")
            outcomes = []

            def worker():
                c = db.connect(path, init=False)
                try:
                    transactions.withdraw(c, number, "100")
                    outcomes.append("ok")
                except CBSError as exc:
                    outcomes.append(exc.status)
                finally:
                    c.close()

            threads = [threading.Thread(target=worker) for _ in range(10)]
            [t.start() for t in threads]
            [t.join() for t in threads]
            self.assertEqual(outcomes.count("ok"), 5)
            self.assertEqual(accounts.get_account(conn, number)["balance"], 0)
            self.assertTrue(ledger.reconcile(conn)["balanced"])
            conn.close()


# ------------------------------------------------------------------ multi-currency

class TestFX(CBSTestCase):
    def setUp(self):
        super().setUp()
        fx.set_rate(self.conn, "USD", "133")
        self.usd = accounts.open_account(self.conn, self.cust["id"], "SAVINGS", "USD")["number"]

    def test_missing_rate_blocks_foreign_postings(self):
        eur = accounts.open_account(self.conn, self.cust["id"], "SAVINGS", "EUR")["number"]
        with self.assertRaises(CBSError):
            transactions.deposit(self.conn, eur, "10")
        with self.assertRaises(CBSError):
            accounts.open_account(self.conn, self.cust["id"], "SAVINGS", "XYZ")

    def test_cross_currency_transfer_needs_conversion(self):
        transactions.deposit(self.conn, self.usd, "10")
        with self.assertRaises(CBSError):
            transactions.transfer(self.conn, self.usd, self.sav, "5")

    def test_conversion_books_realized_margin(self):
        transactions.deposit(self.conn, self.usd, "100")
        result = forex.convert(self.conn, self.usd, self.sav, "100")
        self.assertEqual(result["credited"], "13233.50")  # 100 USD x 133 less 0.5% margin
        self.assertEqual(self.balance(self.usd), 0)
        self.assertEqual(self.gl("4200"), (0, 66_50))
        self.assertBooksOk()

    def test_unrealized_revaluation_of_open_position(self):
        transactions.deposit(self.conn, self.usd, "100")
        forex.convert(self.conn, self.usd, self.sav, "100")  # bank is left holding 100 USD of cash
        fx.set_rate(self.conn, "USD", "135")
        entries = forex.revalue(self.conn)
        self.assertEqual([(e["gl"], e["adjustment"]) for e in entries], [("1000", "200.00")])
        self.assertEqual(self.gl("4300"), (0, 200_00))
        self.assertEqual(forex.revalue(self.conn), [])  # idempotent for the same rates
        self.assertBooksOk()

    def test_conversion_only_between_own_accounts(self):
        other = verified_customer(self.conn, "Other")
        theirs = accounts.open_account(self.conn, other["id"], "SAVINGS")["number"]
        transactions.deposit(self.conn, self.usd, "10")
        with self.assertRaises(CBSError) as cm:
            forex.convert(self.conn, self.usd, theirs, "10")
        self.assertEqual(cm.exception.status, 403)


# ------------------------------------------------------------------ KYC / AML / maker-checker / audit

class TestRiskAndCompliance(CBSTestCase):
    def test_account_requires_verified_kyc(self):
        c = customers.create_customer(self.conn, "No KYC", "1990-01-01", "+9779822222222")
        with self.assertRaises(CBSError) as cm:
            accounts.open_account(self.conn, c["id"], "SAVINGS")
        self.assertEqual(cm.exception.status, 403)

    def test_minor_rejected(self):
        young = date.today().replace(year=date.today().year - 10).isoformat()
        with self.assertRaises(CBSError):
            customers.create_customer(self.conn, "Kid", young, "+9779833333333")

    def test_kyc_tier_limits_and_upgrade(self):
        transactions.deposit(self.conn, self.sav, "300000")
        with self.assertRaises(CBSError) as cm:
            transactions.withdraw(self.conn, self.sav, "120000")
        self.assertEqual(cm.exception.status, 403)
        self.assertIn("KYC level 1", cm.exception.message)
        customers.submit_kyc(self.conn, self.cust["id"], "PASSPORT", "P1", 2)
        customers.review_kyc(self.conn, self.cust["id"], True)
        transactions.withdraw(self.conn, self.sav, "120000")
        with self.assertRaises(CBSError):  # can't "upgrade" to a level already held
            customers.submit_kyc(self.conn, self.cust["id"], "PASSPORT", "P1", 2)

    def test_rejected_upgrade_keeps_existing_level(self):
        customers.submit_kyc(self.conn, self.cust["id"], "PASSPORT", "P1", 3)
        customers.review_kyc(self.conn, self.cust["id"], False)
        cust = customers.get_customer(self.conn, self.cust["id"])
        self.assertEqual((cust["kyc_level"], cust["kyc_status"]), (1, "VERIFIED"))

    def test_atm_daily_limit_and_frozen_account(self):
        transactions.deposit(self.conn, self.sav, "100000")
        transactions.withdraw(self.conn, self.sav, "40000", channel="ATM")
        with self.assertRaises(CBSError) as cm:
            transactions.withdraw(self.conn, self.sav, "20000", channel="ATM")
        self.assertEqual(cm.exception.status, 403)
        accounts.set_status(self.conn, self.sav, "FROZEN")
        with self.assertRaises(CBSError):
            transactions.deposit(self.conn, self.sav, "1")

    def test_invalid_amounts(self):
        for bad in ("0", "-5", "abc", "NaN", "1e30"):
            with self.assertRaises(CBSError):
                transactions.deposit(self.conn, self.sav, bad)

    def alerts(self, rule=None):
        return [a for a in compliance.list_alerts(self.conn) if rule in (None, a["rule"])]

    def test_high_value_alert(self):
        transactions.deposit(self.conn, self.sav, "1000000")
        self.assertEqual([a["rule"] for a in self.alerts()], ["HIGH_VALUE"])

    def test_velocity_alert(self):
        transactions.deposit(self.conn, self.sav, "1000")
        for _ in range(5):
            transactions.withdraw(self.conn, self.sav, "10")
        self.assertEqual(len(self.alerts("VELOCITY")), 1)  # raised once, not per transaction

    def test_structuring_alert(self):
        for _ in range(3):
            transactions.deposit(self.conn, self.sav, "600000")
        alert = self.alerts("STRUCTURING")[0]
        self.assertEqual(alert["severity"], "HIGH")
        resolved = compliance.resolve_alert(self.conn, alert["id"], "supervisor1", "reviewed")
        self.assertEqual(resolved["status"], "RESOLVED")
        with self.assertRaises(CBSError):
            compliance.resolve_alert(self.conn, alert["id"], "supervisor1")

    def test_smurfing_alert(self):
        target = accounts.open_account(self.conn, verified_customer(self.conn, "Target")["id"], "SAVINGS")["number"]
        for i in range(4):
            sender = verified_customer(self.conn, f"Sender {i}", level=2)
            number = accounts.open_account(self.conn, sender["id"], "SAVINGS")["number"]
            transactions.deposit(self.conn, number, "130000")
            transactions.transfer(self.conn, number, target, "130000")
        self.assertEqual(len(self.alerts("SMURFING")), 1)


class TestMakerChecker(CBSTestCase):
    def test_transfer_needs_a_different_checker(self):
        transactions.deposit(self.conn, self.sav, "900000")
        customers.submit_kyc(self.conn, self.cust["id"], "PASSPORT", "P1", 3)
        customers.review_kyc(self.conn, self.cust["id"], True)
        payload = {"from_account": self.sav, "to_account": self.cur, "amount": "600000", "narrative": "big",
                   "channel": "BRANCH"}
        a = approvals.submit(self.conn, "TRANSFER", payload, "teller1")
        self.assertEqual(self.balance(self.cur), 0)
        with self.assertRaises(CBSError) as cm:
            approvals.decide(self.conn, a["id"], "teller1", True)
        self.assertEqual(cm.exception.status, 403)
        done = approvals.decide(self.conn, a["id"], "supervisor1", True)
        self.assertEqual((done["status"], done["checker"]), ("APPROVED", "supervisor1"))
        self.assertEqual(self.balance(self.cur), 600_000_00)
        with self.assertRaises(CBSError) as cm:
            approvals.decide(self.conn, a["id"], "supervisor2", True)
        self.assertEqual(cm.exception.status, 409)

    def test_failed_execution_is_recorded_and_rolled_back(self):
        a = approvals.submit(self.conn, "TRANSFER", {"from_account": self.sav, "to_account": self.cur,
                                                     "amount": "50", "narrative": "x", "channel": "BRANCH"}, "t")
        done = approvals.decide(self.conn, a["id"], "s", True)  # no funds
        self.assertEqual(done["status"], "FAILED")
        self.assertIn("Insufficient", done["result"]["error"])

    def test_rate_change_requires_approval_and_applies_from_effective_date(self):
        eff = (self.today + timedelta(days=10)).isoformat()
        a = products.propose_change(self.conn, "SAVINGS", "4.25", eff, "teller1")
        self.assertEqual(products.get_rate(self.conn, "SAVINGS", self.today + timedelta(days=11)), "3.5")
        approvals.decide(self.conn, a["id"], "supervisor1", True)
        self.assertEqual(products.get_rate(self.conn, "SAVINGS", self.today + timedelta(days=9)), "3.5")
        self.assertEqual(products.get_rate(self.conn, "SAVINGS", self.today + timedelta(days=10)), "4.25")
        with self.assertRaises(CBSError):
            products.propose_change(self.conn, "SAVINGS", "99", eff, "teller1")
        with self.assertRaises(CBSError):
            products.propose_change(self.conn, "SAVINGS", "4", "2000-01-01", "teller1")

    def test_loan_needs_approval_before_money_moves(self):
        applied = loans.apply_for_loan(self.conn, self.cust["id"], self.sav, "10000", "10", 3, maker="teller1")
        self.assertEqual((applied["status"], self.balance(self.sav)), ("APPLIED", 0))
        approvals.decide(self.conn, applied["approval_id"], "supervisor1", False, "no")
        self.assertEqual(loans.get_loan(self.conn, applied["id"])["status"], "REJECTED")
        self.assertEqual(self.balance(self.sav), 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM loan_schedule").fetchone()[0], 0)


class TestAuditTrail(CBSTestCase):
    def test_system_versioned_history_records_actor_before_and_after(self):
        self.conn.actor = "alice"
        accounts.set_status(self.conn, self.sav, "FROZEN")
        self.conn.actor = "bob"
        accounts.set_status(self.conn, self.sav, "ACTIVE")
        acct_id = accounts.get_account(self.conn, self.sav)["id"]
        rows = self.conn.execute("SELECT * FROM entity_history WHERE entity_type = 'accounts' AND entity_id = ? "
                                 "ORDER BY id", (acct_id,)).fetchall()
        self.assertEqual([r["op"] for r in rows], ["INSERT", "UPDATE", "UPDATE"])
        self.assertEqual([r["user_id"] for r in rows][1:], ["alice", "bob"])
        self.assertEqual(json.loads(rows[1]["before"])["status"], "ACTIVE")
        self.assertEqual(json.loads(rows[1]["after"])["status"], "FROZEN")

    def test_balance_changes_do_not_flood_history(self):
        acct_id = accounts.get_account(self.conn, self.sav)["id"]
        before = self.conn.execute("SELECT COUNT(*) FROM entity_history WHERE entity_type = 'accounts' "
                                   "AND entity_id = ?", (acct_id,)).fetchone()[0]
        transactions.deposit(self.conn, self.sav, "10")
        after = self.conn.execute("SELECT COUNT(*) FROM entity_history WHERE entity_type = 'accounts' "
                                  "AND entity_id = ?", (acct_id,)).fetchone()[0]
        self.assertEqual(before, after)

    def test_customer_profile_changes_are_tracked_and_history_is_immutable(self):
        self.conn.actor = "carol"
        customers.submit_kyc(self.conn, self.cust["id"], "PASSPORT", "P9", 2)
        row = self.conn.execute("SELECT * FROM entity_history WHERE entity_type = 'customers' AND entity_id = ? "
                                "ORDER BY id DESC", (self.cust["id"],)).fetchone()
        self.assertEqual((row["user_id"], json.loads(row["after"])["kyc_status"]), ("carol", "SUBMITTED"))
        with self.assertRaises(sqlite3.DatabaseError):
            self.conn.execute("UPDATE entity_history SET user_id = 'x'")


# ------------------------------------------------------------------ products

class TestDeposits(CBSTestCase):
    def test_fixed_deposit_compounds_quarterly_to_maturity(self):
        transactions.deposit(self.conn, self.sav, "10000")
        fd = deposits.open_fixed_deposit(self.conn, self.sav, "10000", 12)
        self.assertEqual((self.balance(self.sav), fd["balance"]), (0, 10000_00))
        with self.assertRaises(CBSError):
            deposits.mature_deposit(self.conn, fd["number"])
        result = deposits.mature_deposit(self.conn, fd["number"], as_of=add_months(self.today, 12))
        self.assertEqual(result["interest"], "718.59")  # 4 x 1.75% compounded, not 7% simple
        self.assertEqual(self.balance(self.sav), 10718_59)
        self.assertEqual(accounts.get_account(self.conn, fd["number"])["status"], "CLOSED")
        self.assertBooksOk()

    def test_eod_capitalises_interest_on_schedule(self):
        transactions.deposit(self.conn, self.sav, "10000")
        fd = deposits.open_fixed_deposit(self.conn, self.sav, "10000", 12, "MONTHLY")
        self.assertEqual(deposits.capitalize_due(self.conn, add_months(self.today, 1)), 1)
        self.assertEqual(self.balance(fd["number"]), 10058_33)  # 7% / 12
        self.assertEqual(deposits.capitalize_due(self.conn, add_months(self.today, 1)), 0)

    def test_premature_closure_forfeits_part_of_interest(self):
        transactions.deposit(self.conn, self.sav, "10000")
        fd = deposits.open_fixed_deposit(self.conn, self.sav, "10000", 12)
        result = deposits.close_early(self.conn, fd["number"], self.today + timedelta(days=200))
        self.assertGreater(float(result["interest_paid"]), 0)
        self.assertGreater(float(result["interest_forfeited"]), 0)
        self.assertEqual(self.balance(self.sav), int(float(result["payout"]) * 100))
        self.assertBooksOk()

    def test_closure_within_minimum_holding_period_pays_no_interest(self):
        transactions.deposit(self.conn, self.sav, "10000")
        fd = deposits.open_fixed_deposit(self.conn, self.sav, "10000", 12)
        result = deposits.close_early(self.conn, fd["number"], self.today + timedelta(days=3))
        self.assertEqual((result["interest_paid"], result["payout"]), ("0.00", "10000.00"))
        with self.assertRaises(CBSError):
            deposits.close_early(self.conn, fd["number"])
        self.assertBooksOk()

    def test_recurring_deposit_lifecycle(self):
        transactions.deposit(self.conn, self.sav, "10000")
        rd = deposits.open_recurring_deposit(self.conn, self.sav, "1000", 6)
        self.assertEqual((rd["balance"], rd["installments_paid"]), (1000_00, 1))
        for k in range(1, 6):
            as_of = add_months(self.today, k)
            deposits.process_rd_installments(self.conn, as_of)
            deposits.capitalize_due(self.conn, as_of)
        rd_now = accounts.get_account(self.conn, rd["number"])
        self.assertEqual((rd_now["installments_paid"], rd_now["principal"]), (6, 6000_00))
        result = deposits.mature_deposit(self.conn, rd["number"], add_months(self.today, 6))
        self.assertGreater(float(result["interest"]), 0)
        self.assertEqual(self.balance(self.sav), 4000_00 + int(float(result["payout"]) * 100))
        self.assertBooksOk()

    def test_recurring_deposit_missed_instalment_is_retried(self):
        transactions.deposit(self.conn, self.sav, "1000")
        rd = deposits.open_recurring_deposit(self.conn, self.sav, "1000", 6)
        as_of = add_months(self.today, 1)
        self.assertEqual(deposits.process_rd_installments(self.conn, as_of), {"collected": 0, "missed": 1})
        transactions.deposit(self.conn, self.sav, "1000")
        self.assertEqual(deposits.process_rd_installments(self.conn, as_of + timedelta(days=1)),
                         {"collected": 1, "missed": 0})
        self.assertEqual(accounts.get_account(self.conn, rd["number"])["installments_paid"], 2)

    def test_daily_savings_interest_credited_once(self):
        transactions.deposit(self.conn, self.sav, "12000")
        for i in range(30):
            deposits.accrue_daily_interest(self.conn, self.today + timedelta(days=i))
        deposits.accrue_daily_interest(self.conn, self.today)  # idempotent per day
        self.assertEqual(deposits.credit_accrued_interest(self.conn, self.sav)["interest"], "34.52")
        self.assertEqual(deposits.credit_accrued_interest(self.conn, self.sav)["interest"], "0.00")
        self.assertBooksOk()


class TestLoans(CBSTestCase):
    def test_schedule_sums_to_principal(self):
        rows = loans.build_schedule(100_000_00, "12", 12)
        self.assertEqual(sum(r["principal_due"] for r in rows), 100_000_00)
        self.assertEqual(len({r["principal_due"] + r["interest_due"] for r in rows[:-1]}), 1)

    def test_zero_rate_schedule(self):
        rows = loans.build_schedule(1000_00, "0", 3)
        self.assertEqual((sum(r["principal_due"] for r in rows), sum(r["interest_due"] for r in rows)), (1000_00, 0))

    def test_origination_and_full_repayment_releases_collateral(self):
        loan = new_loan(self.conn, self.cust, self.sav, "10000", "10", 3,
                        collaterals=[{"type": "vehicle", "description": "Car", "value": "20000"}])
        self.assertEqual((loan["status"], loan["processing_fee"]), ("DISBURSED", 100_00))
        self.assertEqual(self.balance(self.sav), 10000_00 - 100_00)
        transactions.deposit(self.conn, self.sav, "5000")
        for _ in range(3):
            loans.repay_next_installment(self.conn, loan["id"])
        done = loans.get_loan(self.conn, loan["id"])
        self.assertEqual((done["status"], done["outstanding_principal"]), ("CLOSED", 0))
        self.assertEqual(done["collaterals"][0]["lien_status"], "RELEASED")
        with self.assertRaises(CBSError):
            loans.repay_next_installment(self.conn, loan["id"])
        self.assertBooksOk()

    def test_loan_requires_own_account(self):
        other = verified_customer(self.conn, "Other")
        with self.assertRaises(CBSError) as cm:
            loans.apply_for_loan(self.conn, other["id"], self.sav, "1000", "10", 3)
        self.assertEqual(cm.exception.status, 403)

    def test_large_loans_need_collateral_or_guarantor(self):
        args = (self.cust["id"], self.sav, "600000", "10", 12)
        with self.assertRaises(CBSError):
            loans.apply_for_loan(self.conn, *args)
        with self.assertRaises(CBSError):  # 70% of 800k = 560k < 600k
            loans.apply_for_loan(self.conn, *args, collaterals=[{"type": "PROPERTY", "value": "800000"}])
        ok = loans.apply_for_loan(self.conn, *args, collaterals=[{"type": "PROPERTY", "value": "900000"}])
        self.assertEqual(ok["collaterals"][0]["value"], 900000_00)
        guarantor = verified_customer(self.conn, "Guarantor")
        ok = loans.apply_for_loan(self.conn, *args, guarantors=[guarantor["id"]])
        self.assertEqual(ok["guarantors"][0]["customer_id"], guarantor["id"])
        with self.assertRaises(CBSError):
            loans.apply_for_loan(self.conn, *args, guarantors=[self.cust["id"]])

    def test_daily_interest_accrual_is_settled_by_repayment(self):
        loan = new_loan(self.conn, self.cust, self.sav, "12000", "12", 6)
        loans.accrue_interest(self.conn, self.today + timedelta(days=30))
        self.assertEqual(loans.get_loan(self.conn, loan["id"])["accrued_interest"], 118_36)
        self.assertEqual(self.gl("1110"), (118_36, 0))
        loans.accrue_interest(self.conn, self.today + timedelta(days=30))  # same day again: nothing new
        self.assertEqual(self.gl("1110"), (118_36, 0))
        transactions.deposit(self.conn, self.sav, "5000")
        loans.repay_next_installment(self.conn, loan["id"])
        self.assertEqual(self.gl("1110"), (118_36, 118_36))  # accrued receivable fully relieved
        self.assertEqual(self.gl("4000"), (0, 120_00))       # instalment interest, accrued + remainder
        self.assertBooksOk()

    def test_late_fee_after_grace_period(self):
        loan = new_loan(self.conn, self.cust, self.sav, "12000", "12", 6, grace_days=5)
        due = date.fromisoformat(loans.get_schedule(self.conn, loan["id"])[0]["due_date"])
        self.assertEqual(loans.assess_late_fees(self.conn, due + timedelta(days=5)), 0)  # still in grace
        self.assertEqual(loans.assess_late_fees(self.conn, due + timedelta(days=6)), 1)
        self.assertEqual(loans.assess_late_fees(self.conn, due + timedelta(days=9)), 0)  # charged once
        first = loans.get_schedule(self.conn, loan["id"])[0]
        self.assertGreaterEqual(first["fee_due"], 5_00)
        transactions.deposit(self.conn, self.sav, "5000")
        paid = loans.repay_next_installment(self.conn, loan["id"])
        self.assertEqual(paid["paid"], db.to_major(first["principal_due"] + first["interest_due"] + first["fee_due"]))
        self.assertEqual(self.gl("4100")[1], 120_00 + first["fee_due"])  # processing fee + late fee
        self.assertBooksOk()


class TestStandingInstructions(CBSTestCase):
    def make(self, **kw):
        args = dict(customer_id=self.cust["id"], source_account=self.sav, kind="TRANSFER", frequency="MONTHLY",
                    amount="500", target_account=self.cur)
        return standing.create(self.conn, **{**args, **kw})

    def test_insufficient_funds_retries_then_succeeds(self):
        si = self.make()
        self.assertEqual(standing.process_due(self.conn, self.today),
                         {"enqueued": 1, "succeeded": 0, "retried": 1, "failed": 0})
        transactions.deposit(self.conn, self.sav, "1000")
        self.assertEqual(standing.process_due(self.conn, self.today + timedelta(days=1))["succeeded"], 1)
        row = standing.executions(self.conn, si["id"])[0]
        self.assertEqual((row["status"], row["attempt"]), ("SUCCESS", 1))
        self.assertEqual(self.balance(self.cur), 500_00)
        self.assertEqual(standing.process_due(self.conn, self.today + timedelta(days=1))["succeeded"], 0)

    def test_gives_up_after_max_retries_and_notifies(self):
        si = self.make(max_retries=1)
        standing.process_due(self.conn, self.today)
        summary = standing.process_due(self.conn, self.today + timedelta(days=1))
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(standing.executions(self.conn, si["id"])[0]["status"], "FAILED")
        types = [r["event_type"] for r in self.conn.execute("SELECT event_type FROM events")]
        self.assertIn("standing_instruction.failed", types)

    def test_monthly_recurrence_and_end_date(self):
        transactions.deposit(self.conn, self.sav, "5000")
        si = self.make(end_date=add_months(self.today, 2).isoformat())
        for k in range(4):
            standing.process_due(self.conn, add_months(self.today, k))
        self.assertEqual(self.balance(self.cur), 1500_00)  # months 0, 1, 2 only
        self.assertEqual(standing.get(self.conn, si["id"])["status"], "COMPLETED")

    def test_one_off_bill_payment_and_cancellation(self):
        transactions.deposit(self.conn, self.sav, "1000")
        si = self.make(kind="BILL_PAYMENT", frequency="ONCE", amount="120", biller_code="ELEC", biller_ref="99",
                       target_account=None, start_date=(self.today + timedelta(days=2)).isoformat())
        self.assertEqual(standing.process_due(self.conn, self.today)["enqueued"], 0)
        standing.process_due(self.conn, self.today + timedelta(days=2))
        self.assertEqual(self.balance(self.sav), 880_00)
        self.assertEqual(self.gl("2300"), (0, 120_00))
        gone = self.make()
        standing.cancel(self.conn, gone["id"])
        self.assertEqual(standing.process_due(self.conn, self.today + timedelta(days=3))["enqueued"], 0)

    def test_loan_repayment_instruction(self):
        loan = new_loan(self.conn, self.cust, self.sav, "6000", "12", 3)
        si = standing.create(self.conn, self.cust["id"], self.sav, "LOAN_REPAYMENT", "MONTHLY", loan_id=loan["id"],
                             start_date=add_months(self.today, 1).isoformat())
        transactions.deposit(self.conn, self.sav, "3000")
        for k in range(1, 5):
            standing.process_due(self.conn, add_months(self.today, k))
        self.assertEqual(loans.get_loan(self.conn, loan["id"])["status"], "CLOSED")
        statuses = [e["status"] for e in standing.executions(self.conn, si["id"])]
        self.assertEqual(statuses, ["SUCCESS"] * 3 + ["CANCELLED"])  # 4th run finds the loan already closed
        self.assertBooksOk()


# ------------------------------------------------------------------ EOD, statements, warehouse, events

class TestEndOfDay(CBSTestCase):
    def test_eod_closes_day_and_runs_the_batch(self):
        transactions.deposit(self.conn, self.sav, "12000")
        result = eod.run(self.conn)
        self.assertEqual(result["business_date"], self.today.isoformat())
        self.assertEqual(db.business_date(self.conn), self.today + timedelta(days=1))
        self.assertEqual(result["steps"]["savings_interest_accrual"], 1)
        status = eod.status(self.conn)
        self.assertEqual(status["recent_runs"][0]["status"], "COMPLETED")

    def test_month_end_credits_interest_posts_fees_and_generates_statements(self):
        with db.tx(self.conn):
            db.set_business_date(self.conn, date(2026, 1, 31))
        transactions.deposit(self.conn, self.sav, "12000")
        transactions.deposit(self.conn, self.cur, "100")  # low balance current account: maintenance fee
        result = eod.run(self.conn)
        self.assertEqual(result["steps"]["month_end_credit"]["interest_credited"], 1)
        self.assertEqual(result["steps"]["fee_posting"]["posted"], 1)
        self.assertEqual(result["steps"]["statements"]["statements"], 2)
        self.assertEqual(self.balance(self.cur), 95_00)
        self.assertEqual(db.business_date(self.conn), date(2026, 2, 1))
        listing = statements.list_for_account(self.conn, self.sav)
        self.assertEqual(listing[0]["period_start"], "2026-01-01")
        self.assertEqual(listing[0]["closing_balance"], self.balance(self.sav))
        self.assertTrue(statements.get_pdf(self.conn, listing[0]["id"]).startswith(b"%PDF"))
        self.assertBooksOk()

    def test_fees_are_deferred_until_funds_are_available(self):
        with db.tx(self.conn):
            db.set_business_date(self.conn, date(2026, 1, 31))
        eod.run(self.conn)  # zero balance: fee accrued but not posted
        self.assertEqual(self.balance(self.cur), 0)
        transactions.deposit(self.conn, self.cur, "50")
        result = eod.run(self.conn)
        self.assertEqual(result["steps"]["fee_posting"]["posted"], 1)
        self.assertEqual(self.balance(self.cur), 45_00)

    def test_failed_reconciliation_aborts_the_whole_day(self):
        transactions.deposit(self.conn, self.sav, "1000")
        self.conn.execute("UPDATE accounts SET balance = balance + 1 WHERE number = ?", (self.sav,))
        with self.assertRaises(CBSError) as cm:
            eod.run(self.conn)
        self.assertEqual(cm.exception.status, 500)
        self.assertEqual(db.business_date(self.conn), self.today)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM interest_accruals").fetchone()[0], 0)
        self.assertEqual(eod.status(self.conn)["recent_runs"][0]["status"], "FAILED")

    def test_eod_revalues_open_foreign_positions(self):
        fx.set_rate(self.conn, "USD", "133")
        usd = accounts.open_account(self.conn, self.cust["id"], "SAVINGS", "USD")["number"]
        transactions.deposit(self.conn, usd, "10")
        forex.convert(self.conn, usd, self.sav, "10")
        eod.run(self.conn)  # rate unchanged next day: revaluation is a no-op
        fx.set_rate(self.conn, "USD", "140")
        eod.run(self.conn)
        self.assertEqual(self.gl("4300"), (0, 70_00))
        self.assertBooksOk()


class TestWarehouse(CBSTestCase):
    def test_incremental_etl_with_scd2_dimensions(self):
        dw = warehouse.connect(":memory:")
        self.addCleanup(dw.close)
        transactions.deposit(self.conn, self.sav, "1000")
        transactions.withdraw(self.conn, self.sav, "100")
        first = warehouse.run_etl(self.conn, dw)
        self.assertEqual(first["transactions_loaded"], 2)
        self.assertEqual(warehouse.run_etl(self.conn, dw)["transactions_loaded"], 0)
        accounts.set_status(self.conn, self.sav, "FROZEN")
        transactions_before = dw.execute("SELECT COUNT(*) FROM fact_transactions").fetchone()[0]
        warehouse.run_etl(self.conn, dw)
        versions = dw.execute("SELECT status, is_current FROM dim_account WHERE number = ? ORDER BY account_key",
                              (self.sav,)).fetchall()
        self.assertEqual([(v["status"], v["is_current"]) for v in versions], [("ACTIVE", 0), ("FROZEN", 1)])
        self.assertEqual(dw.execute("SELECT COUNT(*) FROM fact_transactions").fetchone()[0], transactions_before)
        summary = warehouse.daily_summary(dw)
        self.assertEqual({(r["txn_type"], r["base_total"]) for r in summary},
                         {("DEPOSIT", 1000_00), ("WITHDRAWAL", 100_00)})
        net = dw.execute("SELECT SUM(signed_base_amount) FROM fact_transactions").fetchone()[0]
        self.assertEqual(net, 900_00)
        self.assertEqual(warehouse.branch_summary(dw)[0]["branch"], "HQ")


class TestEventsAndStatements(CBSTestCase):
    def test_transaction_events_become_sms_and_email(self):
        transactions.deposit(self.conn, self.sav, "50")
        sent = []
        result = events.dispatch(self.conn, {"SMS": lambda c, n: sent.append(("SMS", n["body"])),
                                             "EMAIL": lambda c, n: sent.append(("EMAIL", n["recipient"]))})
        self.assertEqual(result["sent"], 2)
        self.assertEqual(sorted(s[0] for s in sent), ["EMAIL", "SMS"])
        self.assertIn("DEPOSIT 50.00 NPR", [s[1] for s in sent if s[0] == "SMS"][0])
        self.assertEqual(events.dispatch(self.conn)["events_expanded"], 0)

    def test_failed_delivery_is_retried_then_given_up(self):
        transactions.deposit(self.conn, self.sav, "50")

        def broken(conn, n):
            raise RuntimeError("provider down")

        for _ in range(events.MAX_ATTEMPTS):
            events.dispatch(self.conn, {"SMS": broken, "EMAIL": lambda c, n: None})
        row = self.conn.execute("SELECT status, attempts, last_error FROM notifications WHERE channel = 'SMS'").fetchone()
        self.assertEqual((row["status"], row["attempts"], row["last_error"]),
                         ("FAILED", events.MAX_ATTEMPTS, "provider down"))

    def test_signed_webhook_delivery(self):
        received = []

        class Hook(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append((self.headers["X-CBS-Signature"], self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(204)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Hook)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        hook = events.add_webhook(self.conn, f"http://127.0.0.1:{server.server_port}/h", "transaction.posted", "s3cret")
        transactions.deposit(self.conn, self.sav, "50")
        events.dispatch(self.conn, {"SMS": lambda c, n: None, "EMAIL": lambda c, n: None})
        signature, body = received[0]
        self.assertEqual(signature, hmac.new(b"s3cret", body, hashlib.sha256).hexdigest())
        self.assertEqual(json.loads(body)["type"], "transaction.posted")
        self.assertEqual(hook["event_types"], "transaction.posted")
        with self.assertRaises(CBSError):
            events.add_webhook(self.conn, "file:///etc/passwd")

    def test_pdf_statement_is_generated_once(self):
        transactions.deposit(self.conn, self.sav, "1234.56")
        start, end = self.today.replace(day=1), self.today
        first = statements.generate(self.conn, self.sav, start, end)
        again = statements.generate(self.conn, self.sav, start, end)
        self.assertEqual((first["id"], first["closing_balance"], first["txn_count"]), (again["id"], 1234_56, 1))
        pdf = statements.get_pdf(self.conn, first["id"])
        self.assertTrue(pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF"))
        self.assertIn(b"1234.56", pdf)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM events WHERE event_type = 'statement.ready'")
                         .fetchone()[0], 1)


# ------------------------------------------------------------------ HTTP API

class TestAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        keys = {"b": Principal("BRANCH", "b1", frozenset({"MAKER"})),
                "c": Principal("BRANCH", "c1", frozenset({"CHECKER"})),
                "m": Principal("MOBILE", "mob"), "a": Principal("ATM", "atm"),
                "s": Principal("SYSTEM", "sys", frozenset({"ADMIN"}))}
        cls.server = create_server(os.path.join(cls.tmp.name, "t.db"), port=0, keys=keys,
                                   dw_path=os.path.join(cls.tmp.name, "dw.db"))
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def call(self, method, path, key, body=None, idem=None):
        headers = {"X-API-Key": key, "Content-Type": "application/json"}
        if idem:
            headers["Idempotency-Key"] = idem
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(r) as resp:
                raw = resp.read()
                payload = raw if resp.headers["Content-Type"] == "application/pdf" else json.loads(raw)
                return resp.status, payload, resp.headers
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read()), e.headers

    def new_account(self, name, level=1, currency=None):
        _, cust, _ = self.call("POST", "/customers", "b", {"name": name, "dob": "1985-03-03", "phone": "+9779844444444"})
        self.call("POST", f"/customers/{cust['id']}/kyc", "b", {"doc_type": "NID", "doc_number": "9", "level": level})
        self.call("POST", f"/customers/{cust['id']}/kyc/review", "b", {"approve": True})
        body = {"customer_id": cust["id"], "account_type": "SAVINGS"}
        if currency:
            body["currency"] = currency
        s, acc, _ = self.call("POST", "/accounts", "b", body)
        self.assertEqual(s, 201)
        return cust["id"], acc["number"]

    def test_channel_controls(self):
        self.assertEqual(self.call("GET", "/ledger/trial-balance", "wrong")[0], 401)
        _, num = self.new_account("Api User")
        self.assertEqual(self.call("POST", f"/accounts/{num}/deposit", "b", {"amount": "500"}, "dep-1")[0], 200)
        self.assertEqual(self.call("POST", f"/accounts/{num}/deposit", "m", {"amount": "5"}, "dep-m")[0], 403)
        self.assertEqual(self.call("GET", "/ledger/trial-balance", "a")[0], 403)
        s, w, _ = self.call("POST", f"/accounts/{num}/withdraw", "a", {"amount": "100"}, "w-1")
        self.assertEqual((s, w["balance"]), (200, "400.00"))
        self.assertEqual(self.call("POST", f"/accounts/{num}/withdraw", "a", {"amount": "1000"}, "w-2")[0], 422)
        self.assertEqual(self.call("GET", f"/accounts/{num}/statement", "m")[0], 200)
        self.assertEqual(self.call("GET", "/nope", "b")[0], 404)

    def test_idempotency_key_prevents_double_posting(self):
        _, num = self.new_account("Idem User")
        s, _, _ = self.call("POST", f"/accounts/{num}/deposit", "b", {"amount": "100"})
        self.assertEqual(s, 400)  # key required for money movement
        first = self.call("POST", f"/accounts/{num}/deposit", "b", {"amount": "100"}, "same-key")
        replay = self.call("POST", f"/accounts/{num}/deposit", "b", {"amount": "100"}, "same-key")
        self.assertEqual((first[0], replay[0], replay[1]), (200, 200, first[1]))
        self.assertEqual(replay[2]["Idempotent-Replay"], "true")
        self.assertNotIn("Idempotent-Replay", first[2])
        self.assertEqual(self.call("GET", f"/accounts/{num}", "b")[1]["balance"], "100.00")
        s, err, _ = self.call("POST", f"/accounts/{num}/deposit", "b", {"amount": "999"}, "same-key")
        self.assertEqual(s, 422)
        # business errors are replayed too, and never post anything
        for _ in range(2):
            self.assertEqual(self.call("POST", f"/accounts/{num}/withdraw", "b", {"amount": "5000"}, "fail-key")[0], 422)

    def test_concurrent_retries_with_same_key_post_once(self):
        _, num = self.new_account("Race User")
        results = []

        def go():
            results.append(self.call("POST", f"/accounts/{num}/deposit", "b", {"amount": "10"}, "race-key"))

        threads = [threading.Thread(target=go) for _ in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual({r[0] for r in results}, {200})
        self.assertEqual(len({r[1]["ref"] for r in results}), 1)
        self.assertEqual(self.call("GET", f"/accounts/{num}", "b")[1]["balance"], "10.00")

    def test_high_value_transfer_goes_through_maker_checker(self):
        cid, src = self.new_account("Big Spender", level=3)
        _, dst = self.new_account("Receiver")
        self.call("POST", f"/accounts/{src}/deposit", "b", {"amount": "900000"}, "big-dep")
        body = {"from_account": src, "to_account": dst, "amount": "600000"}
        s, pending, _ = self.call("POST", "/transfers", "b", body, "big-1")
        self.assertEqual((s, pending["status"]), (202, "PENDING_APPROVAL"))
        aid = pending["approval"]["id"]
        self.assertEqual(self.call("GET", f"/accounts/{dst}", "b")[1]["balance"], "0.00")
        self.assertEqual(self.call("POST", f"/approvals/{aid}/approve", "b", {})[0], 403)  # maker lacks CHECKER role
        self.assertEqual(self.call("POST", f"/approvals/{aid}/approve", "m", {})[0], 403)
        s, done, _ = self.call("POST", f"/approvals/{aid}/approve", "c", {"comment": "ok"})
        self.assertEqual((s, done["status"], done["checker"]), (200, "APPROVED", "c1"))
        self.assertEqual(self.call("GET", f"/accounts/{dst}", "b")[1]["balance"], "600000.00")
        self.assertEqual(self.call("POST", f"/approvals/{aid}/approve", "c", {})[0], 409)
        history = self.call("GET", f"/audit/log", "b")[1]
        self.assertTrue(any(h["action"] == "APPROVAL_APPROVED" and h["user_id"] == "c1" for h in history))

    def test_loan_rate_and_history_endpoints(self):
        cid, num = self.new_account("Borrower")
        s, resp, _ = self.call("POST", "/loans", "b", {"customer_id": cid, "account_number": num, "amount": "10000",
                                                       "annual_rate": "10", "term_months": 3})
        self.assertEqual((s, resp["loan"]["status"]), (202, "APPLIED"))
        self.assertEqual(self.call("POST", f"/approvals/{resp['approval_id']}/approve", "c", {})[0], 200)
        loan = self.call("GET", f"/loans/{resp['loan']['id']}", "m")[1]
        self.assertEqual((loan["status"], loan["principal"]), ("DISBURSED", "10000.00"))
        s, rate, _ = self.call("POST", "/rates", "b", {"code": "SAVINGS", "rate": "4.0",
                                                       "effective_from": "2099-01-01"})
        self.assertEqual(s, 202)
        self.assertEqual(self.call("POST", "/rates", "m", {"code": "SAVINGS", "rate": "9"})[0], 403)
        self.call("POST", f"/approvals/{rate['approval']['id']}/approve", "c", {})
        self.assertTrue(any(r["effective_from"] == "2099-01-01" for r in self.call("GET", "/rates", "b")[1]))
        self.call("POST", f"/accounts/{num}/status", "b", {"status": "FROZEN"})
        s, hist, _ = self.call("GET", f"/audit/history?entity_type=loans&entity_id={resp['loan']['id']}", "b")
        self.assertEqual(s, 200)
        self.assertEqual([h["op"] for h in hist], ["INSERT", "UPDATE"])  # applied -> disbursed
        self.assertEqual(hist[1]["after"]["status"], "DISBURSED")
        self.assertEqual(self.call("GET", "/audit/history?entity_type=bogus&entity_id=1", "b")[0], 400)

    def test_fx_eod_statements_and_reports(self):
        self.assertEqual(self.call("POST", "/fx/rates", "b", {"currency": "USD", "rate": "133"})[0], 403)
        self.assertEqual(self.call("POST", "/fx/rates", "s", {"currency": "USD", "rate": "133"})[0], 201)
        cid, usd = self.new_account("Dollar User", currency="USD")
        _, npr = self.new_account("Peso User")
        self.call("POST", f"/accounts/{usd}/deposit", "b", {"amount": "50"}, "usd-dep")
        self.assertEqual(self.call("POST", "/fx/convert", "m", {"from_account": usd, "to_account": npr,
                                                               "amount": "10"}, "fx-1")[0], 403)  # not own account
        s, eod_result, _ = self.call("POST", "/eod/run", "s", {})
        self.assertEqual(s, 200)
        self.assertEqual(self.call("POST", "/eod/run", "b", {})[0], 403)
        self.assertEqual(eod_result["warehouse"]["transactions_loaded"] > 0, True)
        s, summary, _ = self.call("GET", "/reports/summary", "b")
        self.assertEqual(s, 200)
        self.assertTrue(summary["daily"])
        self.assertEqual(self.call("GET", "/ledger/reconciliation", "b")[1]["balanced"], True)
        today = date.today()
        s, st, _ = self.call("POST", f"/accounts/{usd}/statements", "b", {"period": today.strftime("%Y-%m")})
        self.assertEqual(s, 201)
        s, pdf, headers = self.call("GET", f"/statements/{st['id']}/pdf", "m")
        self.assertEqual((s, headers["Content-Type"]), (200, "application/pdf"))
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.call("POST", "/events/dispatch", "s", {})
        self.assertTrue(self.call("GET", "/notifications", "s")[1])


if __name__ == "__main__":
    unittest.main()
