# Simple Core Banking System (CBS)

A dependency-free (Python 3.10+ stdlib, SQLite) core banking system: customers & KYC, accounts, payments,
lending, term deposits, multi-currency, general ledger, risk controls, end-of-day batch, analytical
warehouse, notifications and a channel API.

```powershell
python main.py demo                       # in-memory walkthrough of every module
python main.py serve --port 8080          # API (cbs.db) + background notification dispatcher + warehouse (cbs_dw.db)
python main.py eod --days 1               # run the end-of-day batch from the CLI
python -m unittest discover -s tests -t . # 63 tests
```

> The schema changed from v1. An old `cbs.db` is rejected with a clear error: delete it and start fresh.

## 1. Core architecture

| Principle | How it is enforced |
|---|---|
| **Double-entry GL** | `ledger.post` / `post_raw` refuse unbalanced journals (`sum(debits) == sum(credits)` in base currency). Every money movement posts a journal in the same DB transaction as the account change. |
| **Balances come from immutable postings** | `transactions`, `gl_entries`, `audit_log`, `entity_history`, `product_rates`, `fx_rates` are append-only (triggers abort UPDATE/DELETE). `accounts.balance` is a cache that `ledger.reconcile()` re-derives from the transactions and compares to the GL and sub-ledgers (deposits, loans). It runs in every EOD and at `GET /ledger/reconciliation`. |
| **Concurrency** | All writes use `db.tx`: the outermost call takes the write lock up front (`BEGIN IMMEDIATE`, SQLite's equivalent of `SELECT ... FOR UPDATE`); nested calls are savepoints. Balance updates also carry an optimistic `version` check (`UPDATE ... WHERE version = ?`), so the code stays correct on engines with row-level locking. Concurrency is covered by a multi-threaded test. |
| **Idempotency** | Money-moving POSTs require an `Idempotency-Key` header. Same key + same request replays the stored response (`Idempotent-Replay: true`); same key + different request is 422. The key is claimed in the same transaction as the business change, so concurrent retries post exactly once. Keys are scoped per channel/user. |
| **Multi-currency & FX** | Accounts carry a currency; GL lines carry both base and foreign amounts. `fx_rates` holds dated mid rates. `POST /fx/convert` converts between a customer's own accounts at mid ± 0.5% and books the margin as **realized** FX (4200). Daily **unrealized** revaluation of every foreign GL position to the closing rate posts to 4300 (a credit is a gain). Base currency is `NPR` (`db.BASE_CURRENCY`). |

## 2. Products

- **Loans (LMS):** application -> maker-checker approval -> disbursement. EMI schedule, **daily interest accrual** (actual/365, posted at EOD to accrued-interest receivable and relieved on repayment), **late fee** (2%, min 5.00, once per instalment) after a **grace period**, processing fee, **collateral** (70% LTV) and **guarantors** (required for loans above 500,000 without sufficient cover); liens are released on closure.
- **Term deposits:** FD with **monthly / quarterly / annual compounding** capitalised automatically by EOD; **premature closure** pays the principal plus earned interest scaled by (rate - 1pp) / rate, and nothing if closed within 7 days. **Recurring deposits** collect instalments from the source account each month (missed instalments retry every EOD).
- **Savings/current:** interest accrues daily and is credited at month-end; current accounts under 10,000 accrue a monthly maintenance fee that posts when funds are available.
- **Standing instructions:** transfers, bill payments, loan repayments; ONCE/DAILY/WEEKLY/MONTHLY; one `si_executions` row per due date (idempotent); **retry queue** re-attempts insufficient-funds failures daily up to `max_retries`, then fails and notifies the customer.

## 3. Risk, compliance & security

- **Tiered KYC:** levels 0-3 with daily/monthly outgoing limits (`GET /kyc/tiers`); upgrades go through submit -> review, and a rejected upgrade keeps the current level. Channel limits (ATM/mobile/web) apply on top.
- **Monitoring rules** (alerts at `GET /compliance/alerts`, resolvable): `HIGH_VALUE`, `VELOCITY` (5 outgoing in 10 min), `STRUCTURING` (3+ deposits just under the reporting threshold in 3 days), `SMURFING` (4+ distinct senders into one account in a day).
- **Maker-checker:** transfers/outward payments of 500,000+, every loan disbursement and every interest-rate change are created as pending approvals (HTTP 202). Approval needs the `CHECKER` role and a user different from the maker; the action executes atomically on approval; failures at execution are recorded as `FAILED`.
- **System-versioned audit:** triggers snapshot before/after JSON of customers, accounts, loans and standing instructions into `entity_history` with the acting user and channel (`GET /audit/history?entity_type=accounts&entity_id=1`); business events go to `audit_log` (`GET /audit/log`).

## 4. EOD batch & data layer

- **EOD** (`POST /eod/run`, `main.py eod`) is one atomic transaction: loan accrual, late fees, savings accrual, FD/RD capitalisation, RD instalments, standing instructions, maturities, month-end interest credit and fee accrual, fee posting, FX revaluation, month-end statements, then **reconciliation**. Any failure (including a reconciliation break) rolls back the whole day, records `FAILED` and leaves the business date unchanged; otherwise it closes the day and opens the next. FX revaluation needs a rate for every foreign position.
- **Warehouse** (`cbs/warehouse.py`): star schema `fact_transactions` + `dim_date`, `dim_customer` (SCD2), `dim_account` (SCD2), `dim_branch`, loaded incrementally and idempotently after each EOD (`GET /reports/summary`).
- **Events & notifications:** transactional outbox (`events`) written with each change; a dispatcher expands events into SMS/email (customer) and signed webhook (`X-CBS-Signature`, HMAC-SHA256) notifications with retries (5 attempts). SMS/email use a logging sender; plug a real provider into `events.DEFAULT_SENDERS`.
- **PDF statements:** generated at month-end (or `POST /accounts/{no}/statements {"period":"2026-11"}`), stored and downloadable at `GET /statements/{id}/pdf`.

## API

Authentication is `X-API-Key`; the key maps to a channel, a user and roles, e.g. `CBS_API_KEYS="key1:BRANCH:alice:MAKER,key2:BRANCH:bob:CHECKER,key3:SYSTEM:ops:ADMIN,key4:MOBILE"`.
Demo keys: `demo-branch-key` (teller1, MAKER), `demo-checker-key` (supervisor1, CHECKER), `demo-system-key` (ADMIN), `demo-mobile-key`, `demo-web-key`, `demo-atm-key`.

| Area | Endpoints |
|---|---|
| Customers | `POST /customers`, `GET /customers/{id}`, `POST /customers/{id}/kyc` (`level` 1-3), `POST /customers/{id}/kyc/review`, `GET /kyc/tiers` |
| Accounts | `POST /accounts` (`currency`), `GET /accounts/{no}` (includes `version`), `POST /accounts/{no}/status` (`expected_version`), `GET /accounts/{no}/statement` |
| Payments* | `POST /accounts/{no}/deposit`, `/withdraw`, `/bill-payments`, `/interest`; `POST /transfers`; `POST /clearing/outward`, `/clearing/inward`, `/clearing/{ref}/settle`, `/reject` |
| FX | `GET/POST /fx/rates` (ADMIN), `POST /fx/convert`*, `POST /fx/revalue` (ADMIN) |
| Deposits | `POST /fixed-deposits`*, `POST /recurring-deposits`*, `POST /deposits/{no}/mature`*, `POST /deposits/{no}/close-early`* |
| Loans | `POST /loans` (202 + approval), `GET /loans/{id}`, `GET /loans/{id}/schedule`, `POST /loans/{id}/repay`* |
| Standing instr. | `POST /standing-instructions`, `GET /standing-instructions/{id}`, `/executions`, `POST .../cancel` |
| Workflow | `GET /approvals`, `GET /approvals/{id}`, `POST /approvals/{id}/approve` / `reject` (CHECKER), `POST /rates` (MAKER, 202), `GET /rates` |
| Compliance & audit | `GET /compliance/alerts`, `POST /compliance/alerts/{id}/resolve`, `GET /audit/history`, `GET /audit/log` |
| Ledger | `GET /ledger/trial-balance`, `GET /ledger/reconciliation` |
| Operations | `POST /eod/run` (ADMIN), `GET /eod/status`, `GET /reports/summary`, `POST /events/dispatch` (ADMIN), `GET /notifications` (ADMIN), `POST /webhooks` (ADMIN), statements: `POST/GET /accounts/{no}/statements`, `GET /statements/{id}/pdf` |

\* requires an `Idempotency-Key` header.

```powershell
$h = @{ "X-API-Key" = "demo-branch-key"; "Content-Type" = "application/json"; "Idempotency-Key" = [guid]::NewGuid().ToString() }
Invoke-RestMethod -Method Post "http://127.0.0.1:8080/accounts/100000000001/deposit" -Headers $h -Body '{"amount":"5000"}'
```

## Production gaps (demo scope)

- Demo API keys; no end-user authentication or ownership checks on self-service channels; no TLS.
- SQLite serialises writers (the EOD run blocks other writes for its duration). On PostgreSQL replace `BEGIN IMMEDIATE` with `SELECT ... FOR UPDATE` on the touched rows; the `version` check is already in place.
- Idempotency keys are never purged; add a retention job. Webhook creation is admin-only, but URLs are not restricted to public hosts (SSRF) - add an allow-list before exposing it.
- Every currency is treated as 2-decimal; deposit interest is booked when credited/capitalised rather than accrued daily in the GL; business days are calendar days (no holiday calendar).
- SMS/email are simulated by a logging sender.
