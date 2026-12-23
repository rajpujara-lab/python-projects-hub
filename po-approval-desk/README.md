# PO Approval Desk — Procure-to-Pay on .NET 9

A complete Procure-to-Pay (P2P) system: **purchase requisition → rule-driven approvals → budget encumbrance → RFQ / sealed bidding → purchase order (with versioned change orders) → goods receipt → three-way invoice match → payment release**, built around strict server-side state machines, optimistic concurrency, idempotent commands, an immutable audit log and a transactional outbox.

It is deliberately *not* a CRUD app: every status change is validated by a state machine, every money-moving command is concurrency-safe, and every decision leaves an append-only audit trail with before/after diffs.

```
po-approval-desk/
├── apps/
│   ├── api/              PoDesk.Api      REST API (minimal APIs), JWT auth, idempotency, error mapping, OpenAPI
│   └── web/              PoDesk.Web      Role-based SPA (requester, approver, procurement, finance, vendor portal, auditor, admin)
├── workers/              PoDesk.Workers  Outbox dispatcher + SLA reminder/escalation + RFQ deadline jobs
├── packages/
│   ├── contracts/        PoDesk.Contracts  Shared enums, roles, state-machine tables, DTOs, validation rules (+ openapi/ export)
│   └── domain/           PoDesk.Domain     Entities, EF Core DbContext, all business services (used by API *and* workers)
├── infra/                docker-compose.yml (Postgres, API, workers, web, Mailpit) + Dockerfiles
├── scripts/              run-dev.ps1, export-openapi.ps1
└── tests/                PoDesk.Tests    Integration tests: workflow, RBAC/SoD, concurrency, idempotency, matching, outbox, SLA
```

> `packages/domain` is an addition to the requested layout: the API and the workers both need the same business services (SLA escalation writes audit rows and notifications with exactly the same code the API uses), so they live in one shared library instead of being duplicated.

---

## 1. Quick start

Prerequisites: .NET 9 SDK (and Docker if you want the Postgres stack).

### A. Local, zero infrastructure (SQLite)

```powershell
cd Procurement\po-approval-desk
.\scripts\run-dev.ps1        # API :5200, worker, web UI :5100 — data in .\data
```

Or run the pieces yourself: `dotnet run --project apps/api`, `dotnet run --project workers`, `dotnet run --project apps/web`.
Open **http://localhost:5100**. Demo data is seeded automatically (`Seed:Demo=true`).

### B. Docker (PostgreSQL + real SMTP sink)

```powershell
docker compose -f infra/docker-compose.yml up --build
```

| Service | URL |
|---|---|
| Web UI | http://localhost:5100 |
| REST API | http://localhost:5200 (OpenAPI: `/openapi/v1.json`) |
| Mailpit (all notification emails) | http://localhost:8025 |
| PostgreSQL | localhost:5432 (`podesk` / `podesk`) |

### Demo users (password for all: `Passw0rd!`, domain `@podesk.local`)

| Login | Role(s) | Notes |
|---|---|---|
| `ram.requester` | requester | Engineering (cost center `ENG-001`) |
| `sita.requester` | requester | Operations (`OPS-001`) |
| `hari.dept` / `gita.dept` | dept_approver | Engineering / Operations |
| `fiona.finance`, `faisal.finance` | finance_approver | two people so four-eyes payment works |
| `pooja.procurement`, `prakash.procurement` | procurement_officer | |
| `ishan.it` | it_reviewer | IT / Security category reviews |
| `anil.auditor` | auditor | read-only everywhere + audit log |
| `admin` | admin | configuration only — **cannot approve transactions** |
| `himal.vendor`, `everest.vendor`, `annapurna.vendor` | vendor_user | vendor portal (own data only) |

Seeded: 2 departments, 2 cost centers with budgets (ENG NPR 5,000,000 / OPS NPR 2,000,000), 3 approved vendors with contracted catalog prices, USD/EUR/INR FX rates, and the approval rules described below.

### A 2-minute walk-through
1. `ram.requester` → *Requisitions → New*: pick catalog items (chairs + paper ≥ NPR 100,000) → **Submit**. The budget is reserved immediately.
2. `hari.dept` → *Approvals*: approve (stage 1); `fiona.finance` approves (stage 2).
3. `pooja.procurement` → issue a **PO** to the vendor (or run an RFQ first). `himal.vendor` **acknowledges** it.
4. `ram.requester` → **record a partial goods receipt** (with a rejected quantity).
5. `himal.vendor` → submit an **invoice**. Within tolerance → auto-matched; outside → *Discrepancy queue*.
6. `fiona.finance` → **Ready to pay**; `faisal.finance` → **Release payment** (four-eyes). The PO and PR close automatically when everything is received, invoiced and paid.
7. `anil.auditor` → *Audit log*: every step with actor, IP/request id and JSON diff.

---

## 2. Architecture

```
 Browser (SPA) ──HTTP/JSON──▶  PoDesk.Api ─────────┐
                                  │  middleware: RequestContext → Idempotency → ErrorMapping
                                  │  endpoint filter: DataAnnotations validation (Contracts)
                                  ▼
                           PoDesk.Domain services  (one UnitOfWork = one DB transaction + retry)
                           ┌──────────────────────────────────────────────────────┐
                           │ Requisition · Approval · Budget · Vendor · RFQ · PO  │
                           │ Receipt · Invoice(3-way match) · Admin               │
                           │ AuditWriter · Notifier(outbox) · Sequence · Settings │
                           └──────────────┬───────────────────────────────────────┘
                                          ▼
                       EF Core ──▶ PostgreSQL (prod)  /  SQLite (local & tests)
                                          ▲
 PoDesk.Workers ─ OutboxDispatcher ───────┤  claims rows (optimistic), sends e-mail, writes in-app notifications
                  SLA / RFQ jobs ─────────┘  reminders, escalations, RFQ close — same Domain services
```

### Components used

| Concern | Component |
|---|---|
| Runtime | .NET 9, ASP.NET Core minimal APIs, `BackgroundService` workers |
| Persistence | EF Core 9 — **Npgsql** (PostgreSQL) and **SQLite**, selected by `Database:Provider` |
| Auth | JWT bearer (HS256), PBKDF2-SHA256 password hashing (100k iterations) |
| Validation | DataAnnotations + custom `[NepalTaxId]`, `[Currency]`, recursive validator in `Contracts` |
| Concurrency | `Version` optimistic token on every aggregate, `UnitOfWork` retry loop, optional `SELECT … FOR UPDATE` on PostgreSQL |
| Idempotency | `Idempotency-Key` middleware backed by a unique `(scope,key)` index |
| Audit | Append-only `AuditEntries` (ORM guard + DB triggers), JSON before/after/diff |
| Notifications | Transactional outbox → e-mail (file / SMTP) + in-app |
| PDF | Dependency-free PDF writer (Helvetica) + printable HTML view |
| API docs | `Microsoft.AspNetCore.OpenApi` → `/openapi/v1.json` (export script → `packages/contracts/openapi`) |
| Tests | xUnit + `WebApplicationFactory` + `FakeTimeProvider` (real API, throw-away DB, controllable clock) |
| Containers | Docker Compose: Postgres 16, API, workers, web, Mailpit |

---

## 3. Modules and how they work

### 3.1 Organisation, roles and RBAC
Departments → cost centers → budgets; users have one or more roles plus an optional department, vendor link and **approval limit (NPR)**.

| Role | Can do |
|---|---|
| `requester` | Create/edit/submit/cancel **own** requisitions (own department's cost centers only); record goods receipts; see only own data |
| `dept_approver` | Approve requisitions of **their department** (also raises requisitions) |
| `it_reviewer` | Category reviews (IT / Security) |
| `finance_approver` | Finance approval steps, vendor onboarding approval, bank-change review, budgets, FX, tolerance settings, **ready-to-pay** and **release payment** |
| `procurement_officer` | Register vendors & catalog, RFQs, award, issue/cancel/close POs, change orders, cancel backorders, resolve invoice exceptions, bank-change request/review |
| `vendor_user` | Vendor portal: own RFQs/quotes, acknowledge POs, submit invoices, request bank changes — **only their own vendor's data** |
| `auditor` | Read-only everywhere, audit log, outbox monitor |
| `admin` | Users, departments, cost centers, rules, settings, budgets — *configuration only*, no transactional approvals |

`it_reviewer` and `admin` extend the required role set (category overrides need a reviewer, and someone must administer the system without being able to approve spend).
Roles are enforced **in the domain services** (`ActorContext.RequireRole`), not only in the UI.

**Separation of duties** (all enforced on the server, all tested):
* a user can never approve/reject/request-changes on their **own** requisition or change order;
* one person cannot approve **two steps** of the same request (even if they hold both roles);
* vendor registrant ≠ vendor approver; bank-change requester ≠ reviewers; the two bank approvers must differ;
* PO issuer ≠ requisition requester; RFQ awarder ≠ requester;
* invoice resolver ≠ invoice submitter; **ready-to-pay** ≠ submitter / overrider / PR requester / PO issuer; **release payment** ≠ whoever prepared it (four-eyes).

### 3.2 Vendors and catalog
* Registration (procurement) with **Nepal PAN (9 digits)** and optional **VAT number (9 digits)** validation, unique PAN, bank details.
* Status machine `pending → approved ⇄ suspended`. Approval needs a finance approver who is not the registrant. Suspended vendors cannot receive POs/RFQ invites, submit invoices or be paid.
* **Bank detail changes need dual approval**: two distinct reviewers (finance / procurement), neither the requester. The change is applied only after the second approval, and written to the audit log as `vendor.bank_details_edit` with a before/after diff. Account numbers are masked for roles that don't need them.
* Contracted catalog items (SKU, price, currency, validity window); requisition lines can reference a catalog item and inherit its price.

### 3.3 Purchase requisition (PR)
Lines (catalog or free text, goods or service), cost center, category, justification, attachments (≤ 2 MB), needed-by date.
**Edits are allowed only in `draft` / `changes_requested`**; an `expectedVersion` guards against stale edits (409 `stale_version`).

```
draft ─▶ submitted ─▶ approved ─▶ po_issued ─▶ partially_received ─▶ closed
  │          ├─▶ rejected                │ └──────────────▶ closed
  │          ├─▶ changes_requested ─▶ submitted (new approval round)
  └▶ cancelled ◀┘ (also from approved / changes_requested)
```
On **submit** the FX rate is **locked** (multi-currency: NPR, USD, EUR, INR, GBP; base NPR), the budget is reserved, and the approval chain is built.

### 3.4 Dynamic approval engine
Configurable **approval rules** (`/approval-rules`): amount tier (NPR, `[min, max)`), optional department, optional category, approver role, **stage**, SLA hours.
Every active rule matching the PR produces one step:
* steps sharing a **stage** run **in parallel**; ascending stages run as a **sequential chain**;
* duplicates (same stage + role) collapse; no match → default department approval.

Seeded rules: dept approval (all amounts, stage 1) · IT / Security category → `it_reviewer` (stage 1, parallel with dept) · ≥ NPR 100,000 → finance (stage 2) · ≥ NPR 500,000 → procurement review (stage 2, parallel with finance).

* **Scoping** — `dept_approver` steps are scoped to the requisition's department; per-user **approval limits** are honoured.
* **Delegation** — an approver can delegate to a colleague for a date range; the delegate sees the steps in their inbox and decides on their behalf (`onBehalfOf` is recorded). SoD still applies.
* **SLA timers** (worker): a reminder at 75% of the SLA window, then **escalation** when overdue — the step is opened to an escalation role (e.g. finance for dept steps), the SLA window restarts, and approvers/admins/requester are notified (up to 3 levels).
* Rejecting or requesting changes cancels all other open steps; the outcome is routed to the PR / change order in the same transaction.

### 3.5 Budget reservation (encumbrance)
`Allocated` vs `Reserved` (held for submitted/approved PRs) vs `Committed` (issued POs); `Available = Allocated − Reserved − Committed`. Budgets track **net (ex-VAT) NPR**, since VAT is recoverable input tax.

| Event | Effect |
|---|---|
| PR submit | atomic **reserve** (409 `insufficient_budget` if not enough) |
| PR reject / changes requested / cancel | **release** the hold |
| PO issued | hold → **commitment** at the PO subtotal (releases surplus, checks any extra) |
| Change order | within tolerance: commit/release the delta immediately; above: reserve the delta until approved |
| Backorder cancelled / PO cancelled / PO closed with open lines | release the corresponding commitment |

Every reservation is also a ledger row (`BudgetReservation`) so counters can be reconciled.

### 3.6 RFQ and quote comparison (sealed bidding)
Procurement invites approved vendors against an approved PR with a deadline. **Quotes are sealed until the deadline**: the buying side gets `403 rfq_sealed` for quote list/comparison; vendors only ever see their own quote and can resubmit until the deadline. After the deadline (status becomes `closed`, lazily and via the worker) the **comparison** shows price, tax, total, delivery days and warranty side by side with *lowest price / fastest / longest warranty* flags and a weighted score (60% price, 25% delivery, 15% warranty). The winning quote is **awarded** (`rfq_not_closed` before the deadline) and becomes the PO.

### 3.7 Purchase order, PDF and change orders
* A PO is created from an approved PR (direct, using catalog/estimated prices) or from the **awarded quote**. It must stay within a tolerance of the approved PR amount (`po.over_pr_tolerance_pct`, default 5%). One PO per PR.
* Numbered `PO-YYYY-NNNNNN`; **vendor acknowledgment** moves `issued → acknowledged`; goods can only be received after that.
* **Printable**: `GET /purchase-orders/{id}/pdf` (real PDF) and `/print` (HTML).
* **Versioned change orders** (`v1, v2, …`; every version is a stored snapshot). A change order edits line quantities/prices. If it raises the committed value by more than `po.change_order_tolerance_pct` (5%) it **re-triggers approval** through the same rule engine (budget delta reserved meanwhile); otherwise (or if it reduces the order) it applies immediately. The vendor must re-acknowledge the new version. Quantities cannot drop below received + cancelled.

```
issued ─▶ acknowledged ─▶ partially_received ─▶ fully_received ─▶ closed
   └──────────┴─▶ cancelled                └──────────────▶ closed (force-close cancels backorders)
```

### 3.7b Goods receipt (GRN) and service acceptance
Receipts record **accepted** and **rejected** quantities (reject reason mandatory) per line; services use the same flow as *acceptance*. Open balance = ordered − accepted − cancelled; rejected goods stay open for redelivery. Over-receipt is refused (`over_receipt`). Procurement can **cancel a backorder** (releasing its budget). The PO becomes `fully_received` when every open balance is zero.

### 3.8 Three-way matching and invoices
Vendor (or procurement on their behalf) submits an invoice against a PO; the system matches **PO vs GRN vs invoice** per line:

| Check | Rule |
|---|---|
| Item | invoice line must reference a PO line (else `item_not_on_po`) |
| Quantity | billed ≤ accepted-and-not-yet-billed (`match.qty_tolerance_pct`, default 0%) |
| Unit price | variance ≤ `match.price_tolerance_pct` (default **±1%**) |
| Tax | rate must equal the PO's (e.g. **13% VAT**) |
| Total | declared total vs computed within `match.tax_tolerance_abs` (default 1.00) |
| Currency | must equal the PO currency |
| **Duplicates** | unique `(vendor, normalised invoice number)` — case/space-insensitive — enforced by a DB unique index (409 `duplicate_invoice`) |

Inside tolerance → **`matched`** automatically. Otherwise → **`exception`** with itemised discrepancies, listed in the **discrepancy queue**. Exceptions can be **re-matched** (e.g. after a late GRN), **overridden** (reason mandatory, audited as `invoice.tolerance_override`) or **rejected** (billed quantity is released). Billed quantities are tracked on the PO line under its version token, so two concurrent invoices can't bill the same receipt twice.

```
submitted ─▶ matched ─▶ ready_to_pay ─▶ paid        submitted ─▶ exception ─▶ matched | rejected
```
`ready_to_pay` and `release payment` are separate finance actions by different people. When a PO is fully received, fully invoiced and everything is paid, **the PO and PR close automatically**.

---

## 4. The hard engineering problems

### 4.1 Explicit state machines
`PoDesk.Contracts/StateMachines.cs` holds table-driven machines (PR, PO, RFQ, invoice, vendor, approval step, change order, reservation, bank change). Domain code calls `StateMachines.X.Ensure(from, to)`; illegal moves throw `InvalidStateTransitionException` → **HTTP 409 `invalid_state_transition`** listing the allowed targets. `GET /api/v1/meta` publishes the tables and the UI renders them.

### 4.2 Concurrency and idempotency
* **Optimistic version column** on every aggregate; `PoDbContext.SaveChangesAsync` bumps it and EF puts it in the `WHERE`. A stale write raises `DbUpdateConcurrencyException`.
* **`UnitOfWork.RunAsync`** wraps each command in one transaction and **retries the whole command** on concurrency conflicts, SQLite busy/snapshot errors and PostgreSQL serialization/deadlock errors. On retry the command re-reads fresh state, so e.g. the 4th of 10 simultaneous submits sees the budget already consumed and fails cleanly with `insufficient_budget`.
* **PostgreSQL pessimistic locking**: budget rows are additionally locked with `SELECT … FOR UPDATE` (`PoDbContext.LockRowAsync`).
* Proven by tests: 10 parallel PR submissions vs a 100,000 budget → exactly 3 succeed and `Reserved == 90,000`; 5 parallel GRNs never over-receive; double-click *Approve* records one decision (same actor → idempotent 200; a rival approver → 409); two parallel invoices can't bill the same received quantity.
* **`Idempotency-Key`** header on any `POST`: first request executes and stores its response; retries replay it (`Idempotent-Replayed: true`); a concurrent duplicate gets `409 request_in_progress`; the same key with a different body gets `422 idempotency_key_reuse`. 5xx responses are not stored so clients can retry.

### 4.3 Immutable audit log
Every approval, rejection, vendor/bank edit, tolerance override, setting change, PO revision, budget movement and status change appends an `AuditEntry` with **actor id/email/roles, timestamp, client IP, request id (`X-Request-Id`), reason, before JSON, after JSON and a field-level diff**. It is written **in the same transaction** as the change. Immutability is enforced twice: `SaveChanges` refuses to modify/delete audit rows, and **database triggers** (SQLite and PostgreSQL) abort `UPDATE`/`DELETE`.

### 4.4 Outbox pattern
Notifications are *rows* (`OutboxMessages`, one per recipient per channel) inserted in the **same transaction** as the status change, so a rolled-back approval can never notify anyone (tested: a failed submit leaves zero outbox and audit rows). `OutboxDispatcher` (worker) claims rows with an optimistic version check (safe with many workers), sends e-mail (file or SMTP) / creates the in-app notification (idempotent via a unique `OutboxMessageId`), retries with exponential backoff and **dead-letters after 5 attempts** (visible at `GET /outbox`).

---

## 5. API overview (`/api/v1`)

Errors are RFC 7807 problem documents with a stable `code` (`insufficient_budget`, `sod_self_approval`, `rfq_sealed`, `invalid_state_transition`, `duplicate_invoice`, …). Validation failures are `400 validation_failed`.

| Area | Endpoints |
|---|---|
| Auth / meta | `POST /auth/login`, `GET /auth/me`, `GET /meta`, `GET /health`, `GET /dashboard` |
| Organisation | `/departments`, `/cost-centers`, `/budgets`, `/fx-rates`, `/users`, `/delegations`, `/settings`, `/approval-rules` |
| Vendors | `/vendors` (+ `approve`, `suspend`, `reinstate`, `bank-changes`, `catalog`), `/bank-changes/{id}/approve|reject`, `/catalog` |
| Requisitions | `/requisitions` (+ `submit`, `cancel`, `attachments`) |
| Approvals | `GET /approvals/inbox`, `GET /approvals/steps`, `POST /approvals/steps/{id}/approve|reject|request-changes` |
| RFQ | `/rfqs` (+ `quotes`, `comparison`, `award`, `cancel`) |
| Purchase orders | `/purchase-orders` (+ `pdf`, `print`, `acknowledge`, `cancel`, `close`, `versions`, `change-orders`, `receipts`, `cancel-backorder`) |
| Invoices | `/invoices` (+ `discrepancy-queue`, `rematch`, `resolve`, `ready-to-pay`, `release-payment`) |
| Operations | `GET /audit`, `/notifications`, `GET /outbox` |

The OpenAPI document is served at `/openapi/v1.json`; `scripts/export-openapi.ps1` writes it to `packages/contracts/openapi/openapi.v1.json` so it can be versioned alongside the shared DTOs.

---

## 6. Configuration

| Key | Default | Meaning |
|---|---|---|
| `Database:Provider` | `Sqlite` | `Sqlite` or `Postgres` |
| `ConnectionStrings:Default` | `Data Source=../../data/podesk.db` | connection string |
| `Jwt:Key` / `Issuer` / `Audience` / `ExpiryMinutes` | dev key / `podesk` / `podesk-clients` / `480` | **set `Jwt__Key` in real deployments** (≥ 32 chars) |
| `Seed:Demo` | `true` in dev config | seed demo org/users/vendors |
| `Email:Mode` | `file` | `file` writes `.json` mails to `Email:Directory`; `smtp` uses `Host/Port/User/Password/UseSsl/From` |
| `Cors:Origins` | `http://localhost:5100` | allowed web origins |
| `Workers:SlaIntervalSeconds` | `60` | SLA / RFQ job interval |
| `Api:BaseUrl` (web) | `http://localhost:5200` | exposed to the SPA via `/config.js` |

Business tolerances are **runtime settings** (`GET/PUT /settings`, audited): price/quantity/tax match tolerances, default VAT (13%), change-order tolerance (5%), PO-over-PR tolerance (5%), SLA reminder fraction (0.75).

---

## 7. Tests

```powershell
dotnet test tests/PoDesk.Tests.csproj
```
32 integration tests boot the **real API** on a throw-away database with a `FakeTimeProvider` (so deadlines and SLAs can be advanced) and drive it over HTTP:

* `WorkflowTests` — full P2P lifecycle with partial GRNs, two invoices and auto-close; budget release on reject/cancel; changes-requested rounds; locked FX.
* `ControlsTests` — RBAC, every separation-of-duties rule, out-of-order transitions, Nepal PAN validation, dual-approved bank changes, audit content + immutability, delegation, parallel category approvals.
* `ConcurrencyTests` — no budget overspend under 10 parallel submits, double-approve, concurrent GRNs/invoices, idempotency replay and parallel keys.
* `MatchingTests` — tolerance, duplicates, quantity/tax/total/item discrepancies, re-match after late GRN, override/reject.
* `SourcingTests` — sealed RFQ → comparison → award → PO + PDF; change-order versions/tolerance/approval; PO cancel releases budget.
* `WorkerTests` — outbox delivery after commit (exactly once), rollback leaves no side effects, dead-lettering, SLA reminder/escalation.

To run the suite against PostgreSQL set `PODESK_TEST_PG` to a server connection string (e.g. `Host=localhost;Username=postgres;Password=postgres`); each test class then gets its own database.

---

## 8. Design notes and limits

* **Money**: `decimal` everywhere, 2-dp rounding per line (away from zero), stored as `numeric(18,4)` on PostgreSQL. SQLite stores decimals as text, so queries never compare/aggregate decimals in SQL (done in memory).
* **Time**: all timestamps are UTC and flow through `TimeProvider` (testable clock).
* **Schema**: created with `EnsureCreated` for simplicity; swap to EF migrations for production schema evolution.
* **Single PO per PR** and one RFQ per PR keeps the lifecycle linear; splitting orders across vendors would be a natural extension.
* **Attachments** are stored in the database (≤ 2 MB) — move to object storage for scale.
* **JWT** tokens are not revocable before expiry (deactivate users + short lifetimes); there is no refresh-token flow.
