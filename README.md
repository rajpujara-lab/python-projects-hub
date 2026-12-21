# SkyStay — Flights, Hotels & Unified Itinerary Tracking

A full-stack travel booking system: flight search and booking with an interactive seat map, hotel booking with a
date-overlap availability engine, 10-minute inventory holds at checkout, an idempotent mock payment gateway
(USD / NPR / EUR), PDF e-tickets with QR codes, a unified trip timeline in local time zones, live flight-status
alerts, `.ics` export, public share links, and an admin dashboard. A "Himalayan treks" section links each trek to
its gateway airport (Kathmandu, Pokhara, Lukla) and to hotels on the way.

| Layer | Stack |
| --- | --- |
| Backend | Python 3.11+, FastAPI, SQLAlchemy 2 (async), Pydantic v2, Alembic, APScheduler, ReportLab |
| Database | SQLite by default (zero setup) or PostgreSQL (`DATABASE_URL`) |
| Locks | Redis when `REDIS_URL` is reachable, otherwise an in-memory lock manager (automatic fallback) |
| Frontend | React 18 + Vite, TypeScript, Tailwind CSS v4, React Router, lucide-react |

## Demo accounts (created by `seed.py`)

| Role | Email | Password |
| --- | --- | --- |
| Admin | `admin@travel.com` | `Admin@123` |
| Traveler | `user@travel.com` | `User@123` |

The demo traveler already owns a multi-leg trip (Kathmandu → Delhi/Dubai → London and back, plus a London hotel),
with a live "delayed" alert, so the itinerary dashboard is meaningful immediately.

## Run locally (no Docker)

Prerequisites: Python 3.11+, Node.js 20+.

**1. Backend** (http://localhost:8000, docs at `/docs`)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

On first start the app creates the SQLite database (`backend/travel.db`) and runs the seed
(10 airports, 10 airlines, ~890 flights over the next 30 days with generated seat maps, 20 hotels, trek
destinations, both users and the demo trip). To (re)seed manually: `python seed.py` (idempotent) or
`python seed.py --reset` (drops everything first).

**2. Frontend** (http://localhost:5173, `/api` is proxied to port 8000)

```powershell
cd frontend
npm install
npm run dev
```

Optional: copy `backend/.env.example` to `backend/.env` to change the JWT secret, hold duration, Redis, etc.

### Using PostgreSQL / Redis locally

```powershell
# backend/.env
DATABASE_URL=postgresql+asyncpg://user:password@localhost:5432/skystay
REDIS_URL=redis://localhost:6379/0
AUTO_CREATE_TABLES=false

alembic upgrade head      # create the schema
python seed.py            # load demo data
uvicorn app.main:app --port 8000
```

## Run with Docker

```bash
docker compose up --build
```

Starts PostgreSQL, Redis, the backend (runs `alembic upgrade head`, then `seed.py`, then uvicorn) and the frontend
(nginx serving the build and proxying `/api`). Open http://localhost:5173. Set `JWT_SECRET` in your environment for
anything other than local use.

## Tests

```powershell
cd backend
pip install -r requirements-dev.txt
pytest
```

The suite runs against a throw-away seeded SQLite file and covers authentication/RBAC, the traveler vault, search
(connections, filters, round-trip, multi-city), seat locking (including 4 concurrent requests for the same seat),
hold expiry, idempotent payments and decline handling, PNR/ticket generation, PDFs, `.ics`, share links, refunds,
hotel date-overlap rules, the admin status trigger → notifications, admin CRUD and metrics.

Frontend type-check + production build: `cd frontend && npm run build`.

## How the core requirements are implemented

**Authentication & vault** — JWT access (30 min) and refresh (7 day) tokens; `POST /api/auth/register|login|refresh`,
`GET /api/auth/me`. Roles `TRAVELER` / `ADMIN` guard `/api/admin/*`. The Traveler Vault (`/api/travelers`) stores
several profiles (name, DOB, passport, nationality, frequent-flyer number, meal/seat preferences in
`preferences_json`) that auto-fill the passenger forms.

**Flight search** — `GET /api/flights/search` (one-way / round trip) and `POST /api/flights/search/multi`
(multi-city). Results include direct flights and one-stop connections (45 min – 12 h layovers). Filters: price range,
stops, airlines, cabin class, local departure window; sorting by price / duration / departure / arrival. Prices use
simple yield management (days to departure and load factor) and are shown in the chosen currency.

**Seat map** — layouts per aircraft type (narrow-body, wide-body, turboprop) with business / premium / economy cabins
and extra-legroom rows; seats are `AVAILABLE`, `OCCUPIED`, `HELD` (by someone else) or `MINE`.

**Hotels** — `GET /api/hotels/search` and `/api/hotels/{id}`. Availability finds overlapping reservations with
`existing.check_in < requested_check_out AND existing.check_out > requested_check_in` (confirmed bookings **and**
unexpired holds) and then takes the minimum free inventory over the individual nights, so non-overlapping bookings
inside one range are not double-counted. Rates show nights, long-stay discount, taxes and the cancellation policy.
A hotel can be booked standalone, attached to an existing trip, or linked via a PNR.

**Checkout, holds & payment** — `POST /api/checkout/hold` atomically locks the seats (conditional `UPDATE` on
`flight_seats.locked_until / locked_by_user_id`) and rooms (`room_holds`) for 10 minutes, serialised by the lock
manager. A user has one active hold; a scheduler job (every 30 s) and lazy checks release expired holds.
`POST /api/checkout/{id}/pay` is idempotent on `idempotency_key`: replaying a successful request returns the same
booking, a declined key replays the decline, reuse on another checkout is a 409. Test cards: `4242 4242 4242 4242`
succeeds, `…0002` declined, `…9995` insufficient funds; wallets (eSewa/Khalti are NPR-only, PayPal, Apple Pay) fail when
the wallet id contains "fail". Success creates the trip (if needed), a 6-character PNR (no ambiguous characters),
13-digit ticket numbers per passenger and segment, hotel confirmation code and payment records.

**Cancellations & refunds** — flights: ≥72 h before departure 90 %, 24–72 h 50 %, <24 h 0 %, 100 % when the airline
cancelled; hotels: 100 % until the hotel's free-cancellation window before check-in, then the first night is
charged. Quotes are available before confirming (`…/cancel-quote`); seats and rooms return to inventory. Seat changes
within the same cabin/fare are supported.

**Itinerary** — `GET /api/trips/{id}` returns a chronological timeline (departure, arrival, layover duration, hotel
check-in 14:00 / check-out 11:00) in each location's local time with UTC offsets. `GET /api/trips/{id}/calendar.ics`
exports the trip; `POST /api/trips/{id}/share` enables a read-only public link
(`/shared/<uuid>` → `/api/public/trips/<uuid>`), which hides PNRs, ticket numbers and prices and can be revoked by
regenerating the token.

**Live status** — an APScheduler job randomly delays, re-gates, boards or cancels upcoming flights every minute
(`STATUS_SIM_INTERVAL_SECONDS`), and admins can force changes. Every change writes a `flight_status_events` row and
a notification for each affected traveler; the UI polls every 10 s so alerts and timeline updates appear without a
reload.

**Admin** — `/admin`: overview metrics (bookings, revenue by flights/hotels, refunds, seat and hotel occupancy,
bookings per day), flight status simulator, CRUD for airports, airlines, flights (seats are generated automatically),
hotels and room types.

## Project layout

```
BookingSystem/
├── docker-compose.yml
├── backend/
│   ├── app/
│   │   ├── main.py            FastAPI app, scheduler, error handlers
│   │   ├── config.py database.py models.py schemas.py security.py deps.py
│   │   ├── routers/           auth, flights, hotels, checkout, bookings, trips, public, admin
│   │   └── services/          locks, pricing, availability, seatmap, flight_search, checkout,
│   │                          payments, bookings (refunds), itinerary, ics, pdf, status_sim
│   ├── alembic/               migrations (0001 = full schema)
│   ├── seed.py                demo data
│   └── tests/
└── frontend/
    └── src/ (pages, components, context, lib)
```

## Notes & limitations

- Payments are simulated; no real card data is processed or stored.
- Alerts are delivered by polling (10 s), not WebSockets.
- With several API workers and no Redis, the in-memory lock manager only serialises within one process; seat holds
  stay safe regardless (they use an atomic conditional `UPDATE`), but run Redis for multi-worker room holds.
- Currency rates are fixed constants in `backend/app/services/pricing.py`.
- Trek package prices and durations are indicative; this app books the flights and hotels around the treks, not the
  treks themselves.
- The Docker setup was written and validated (`docker compose config`, offline PostgreSQL DDL generation) but could
  not be started on the machine used to build this project because the Docker daemon was not running.
