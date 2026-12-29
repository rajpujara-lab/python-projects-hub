"""CLI: `python main.py demo | serve | eod`."""
import argparse
import logging
from datetime import date, timedelta

from cbs import (accounts, approvals, clearing, customers, db, deposits, eod, events, forex, fx, ledger, loans,
                 products, standing, statements, transactions, warehouse)
from cbs.channels.api import serve
from cbs.dates import add_months


def section(title):
    print(f"\n== {title}")


def demo():
    logging.basicConfig(level=logging.WARNING)
    conn = db.connect(":memory:")
    dw = warehouse.connect(":memory:")
    today = db.business_date(conn)
    maker, checker = "teller1", "supervisor1"

    section("Customer (KYC level 2), savings + USD accounts")
    cust = customers.create_customer(conn, "Asha Rai", "1990-05-17", "+9779800000000", "asha@example.com")
    customers.submit_kyc(conn, cust["id"], "PASSPORT", "P1234567", 2)
    customers.review_kyc(conn, cust["id"], True)
    fx.set_rate(conn, "USD", "133.00")
    sav = accounts.open_account(conn, cust["id"], "SAVINGS")["number"]
    usd = accounts.open_account(conn, cust["id"], "SAVINGS", "USD")["number"]
    print("savings", sav, "| usd", usd)

    section("Payments, FX conversion, clearing")
    print("deposit  :", transactions.deposit(conn, sav, "400000"))
    print("deposit  :", transactions.deposit(conn, usd, "1000"))
    print("fx       :", forex.convert(conn, usd, sav, "500"))
    out = clearing.outward_payment(conn, sav, "1000", "Other Bank", "9988776655")
    print("clearing :", clearing.settle(conn, out["ref"]))

    section("Maker-checker: high-value transfer")
    cur = accounts.open_account(conn, cust["id"], "CURRENT")["number"]
    pending = approvals.submit(conn, "TRANSFER", {"from_account": sav, "to_account": cur, "amount": "300000",
                                                  "narrative": "Rent", "channel": "BRANCH"}, maker)
    print("pending  :", pending["status"], "by", pending["maker"])
    print("approved :", approvals.decide(conn, pending["id"], checker, True)["status"], "by", checker)

    section("Term products")
    fd = deposits.open_fixed_deposit(conn, sav, "50000", 12, "QUARTERLY")
    rd = deposits.open_recurring_deposit(conn, sav, "2000", 6)
    print("fd", fd["number"], "| rd", rd["number"])

    section("Loan: application -> approval -> accrual")
    applied = loans.apply_for_loan(conn, cust["id"], sav, "100000", "12", 12, maker=maker,
                                   collaterals=[{"type": "VEHICLE", "description": "Car", "value": "150000"}])
    print("status   :", applied["status"])
    loan = approvals.decide(conn, applied["approval_id"], checker, True)["status"], loans.get_loan(conn, applied["id"])["status"]
    print("approval :", loan)

    section("Standing instructions")
    si = standing.create(conn, cust["id"], sav, "TRANSFER", "MONTHLY", "1000", target_account=cur)
    bill = standing.create(conn, cust["id"], sav, "BILL_PAYMENT", "MONTHLY", "250", biller_code="ELEC", biller_ref="42")
    print("instructions:", si["id"], bill["id"])

    section("End-of-day batch x 3 months")
    for _ in range(95):
        result = eod.run(conn, dw)
    print("business date now:", db.business_date(conn))
    print("last EOD steps  :", {k: v for k, v in result["steps"].items() if v})
    print("statements      :", len(statements.list_for_account(conn, sav)), "PDFs for", sav)

    section("Books")
    tb = ledger.trial_balance(conn)
    for row in tb["accounts"]:
        print(f"  {row['code']} {row['name']:<40} Dr {db.to_major(row['debit']):>14}  Cr {db.to_major(row['credit']):>14}")
    print(f"  {'TOTAL':<45} Dr {db.to_major(tb['total_debit']):>14}  Cr {db.to_major(tb['total_credit']):>14}")
    print("reconciliation  :", ledger.reconcile(conn))

    section("Warehouse (star schema)")
    for row in warehouse.branch_summary(dw):
        print(" ", row["branch"], row["transactions"], "txns, base total", db.to_major(row["base_total"]))
    print("  daily summary rows:", len(warehouse.daily_summary(dw)))

    section("Notifications")
    print(" ", events.dispatch(conn))
    print("  alerts raised:", conn.execute("SELECT COUNT(*) FROM compliance_flags").fetchone()[0])


def run_eod(path, dw_path, days):
    conn = db.connect(path)
    dw = warehouse.connect(dw_path) if dw_path else None
    for _ in range(days):
        result = eod.run(conn, dw)
        print("closed", result["business_date"], "->", result["next_business_date"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Simple Core Banking System")
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("serve", help="run the channel API (plus background notification dispatcher)")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8080)
    s.add_argument("--db", default="cbs.db")
    s.add_argument("--dw", default="cbs_dw.db", help="warehouse database file")
    e = sub.add_parser("eod", help="run the end-of-day batch from the command line")
    e.add_argument("--db", default="cbs.db")
    e.add_argument("--dw", default="cbs_dw.db")
    e.add_argument("--days", type=int, default=1)
    sub.add_parser("demo", help="in-memory walkthrough of every module")
    args = parser.parse_args()
    if args.command == "serve":
        serve(args.db, args.host, args.port, args.dw)
    elif args.command == "eod":
        run_eod(args.db, args.dw, args.days)
    else:
        demo()
