import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select, update

from app.database import SessionLocal
from app.models import CheckoutSession, FlightSeat, Hotel, HotelRoom
from app.services import checkout as checkout_svc

from .conftest import login

GOOD_CARD = {"method": "CARD", "card_number": "4242 4242 4242 4242", "card_expiry": "12/39", "card_cvc": "123"}
PAX = [{"full_name": "Test Passenger", "passport_no": "X1234567", "dob": "1990-01-01", "nationality": "Nepali"}]


async def new_user(client):
    email = f"u{uuid.uuid4().hex[:8]}@example.com"
    r = await client.post("/api/auth/register", json={"email": email, "password": "Password1!", "full_name": "Test User"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def find_direct(client, origin="KTM", dest="DEL", start=4, cabin="ECONOMY", pax=1):
    for d in range(start, start + 12):
        day = (date.today() + timedelta(days=d)).isoformat()
        r = await client.get(
            "/api/flights/search",
            params={"origin": origin, "destination": dest, "departure_date": day, "max_stops": 0, "cabin_class": cabin, "passengers": pax},
        )
        assert r.status_code == 200, r.text
        if r.json()["outbound"]:
            return r.json()["outbound"][0]["segments"][0], day
    raise AssertionError("no flight found")


async def free_seats(client, flight_id, headers, n=1, cabin="ECONOMY"):
    r = await client.get(f"/api/flights/{flight_id}/seats", headers=headers)
    assert r.status_code == 200
    seats = [s for row in r.json()["rows"] for s in row["seats"] if s["status"] == "AVAILABLE" and s["cabin_class"] == cabin]
    assert len(seats) >= n
    return seats[:n]


def pay_body(key=None, **over):
    return {"idempotency_key": key or uuid.uuid4().hex, **GOOD_CARD, **over}


# ------------------------------------------------------------------------- auth
async def test_auth_flow_and_rbac(client, demo_h):
    r = await client.post("/api/auth/login", json={"email": "user@travel.com", "password": "User@123"})
    tokens = r.json()
    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert me.json()["email"] == "user@travel.com" and me.json()["role"] == "TRAVELER"

    ref = await client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert ref.status_code == 200
    # access token can't be used as refresh token
    assert (await client.post("/api/auth/refresh", json={"refresh_token": tokens["access_token"]})).status_code == 401
    assert (await client.post("/api/auth/login", json={"email": "user@travel.com", "password": "bad"})).status_code == 401
    assert (await client.get("/api/admin/metrics", headers=demo_h)).status_code == 403
    assert (await client.get("/api/admin/metrics")).status_code == 401


async def test_traveler_vault(client):
    h = await new_user(client)
    created = await client.post(
        "/api/travelers",
        headers=h,
        json={"full_name": "Ram Shrestha", "passport_no": "P555", "dob": "1985-03-02", "nationality": "Nepali",
              "frequent_flyer_no": "FF1", "preferences_json": {"meal": "VEG"}, "is_primary": True},
    )
    assert created.status_code == 201
    items = (await client.get("/api/travelers", headers=h)).json()
    assert [p["full_name"] for p in items][0] == "Ram Shrestha"  # new primary sorts first
    assert sum(p["is_primary"] for p in items) == 1
    assert (await client.delete(f"/api/travelers/{created.json()['id']}", headers=h)).status_code == 204


# ------------------------------------------------------------------------- search
async def test_search_filters_and_connections(client):
    day = (date.today() + timedelta(days=6)).isoformat()
    r = await client.get("/api/flights/search", params={"origin": "KTM", "destination": "LHR", "departure_date": day})
    results = r.json()["outbound"]
    assert results and all(i["stops"] == 1 for i in results)
    assert all(i["layovers"][0]["minutes"] >= 45 for i in results)
    direct = await client.get("/api/flights/search", params={"origin": "KTM", "destination": "LHR", "departure_date": day, "max_stops": 0})
    assert direct.json()["outbound"] == []

    biz = await client.get("/api/flights/search", params={"origin": "KTM", "destination": "DEL", "departure_date": day, "cabin_class": "BUSINESS"})
    eco = await client.get("/api/flights/search", params={"origin": "KTM", "destination": "DEL", "departure_date": day})
    assert biz.json()["outbound"][0]["price_per_passenger"] > eco.json()["outbound"][0]["price_per_passenger"]

    rt = await client.get(
        "/api/flights/search",
        params={"origin": "KTM", "destination": "DEL", "departure_date": day, "return_date": (date.today() + timedelta(days=9)).isoformat(), "trip_type": "ROUND_TRIP"},
    )
    assert rt.json()["return"]
    assert (await client.get("/api/flights/search", params={"origin": "KTM", "destination": "KTM", "departure_date": day})).status_code == 422

    multi = await client.post(
        "/api/flights/search/multi",
        json={"legs": [{"origin": "KTM", "destination": "DEL", "date": day}, {"origin": "DEL", "destination": "DXB", "date": (date.today() + timedelta(days=8)).isoformat()}]},
    )
    assert multi.status_code == 200 and all(leg["options"] for leg in multi.json()["legs"])


async def test_seat_map_layout(client):
    flight, _ = await find_direct(client)
    m = (await client.get(f"/api/flights/{flight['id']}/seats")).json()
    statuses = {s["status"] for row in m["rows"] for s in row["seats"]}
    assert "AVAILABLE" in statuses
    assert any(s["is_extra_legroom"] for row in m["rows"] for s in row["seats"])
    assert set(m["cabin_layouts"]) == {"BUSINESS", "PREMIUM_ECONOMY", "ECONOMY"}


# ------------------------------------------------------------------------- locking
async def test_seat_lock_blocks_second_user_and_expiry_releases(client):
    a, b = await new_user(client), await new_user(client)
    flight, _ = await find_direct(client, start=5)
    seat = (await free_seats(client, flight["id"], a))[0]
    body = {"currency": "USD", "passengers": PAX, "segments": [{"flight_id": flight["id"], "seat_ids": [seat["id"]]}]}

    first = await client.post("/api/checkout/hold", headers=a, json=body)
    assert first.status_code == 201
    assert 590 <= first.json()["seconds_remaining"] <= 600

    second = await client.post("/api/checkout/hold", headers=b, json=body)
    assert second.status_code == 409

    seen_by_b = (await client.get(f"/api/flights/{flight['id']}/seats", headers=b)).json()
    assert next(s for r in seen_by_b["rows"] for s in r["seats"] if s["id"] == seat["id"])["status"] == "HELD"
    seen_by_a = (await client.get(f"/api/flights/{flight['id']}/seats", headers=a)).json()
    assert next(s for r in seen_by_a["rows"] for s in r["seats"] if s["id"] == seat["id"])["status"] == "MINE"

    # simulate the 10 minutes elapsing, then let the sweeper run
    async with SessionLocal() as db:
        await db.execute(update(CheckoutSession).where(CheckoutSession.id == first.json()["id"]).values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
        await db.execute(update(FlightSeat).where(FlightSeat.id == seat["id"]).values(locked_until=datetime.now(timezone.utc) - timedelta(seconds=1)))
        await db.commit()
        assert await checkout_svc.expire_stale(db) >= 1

    assert (await client.post(f"/api/checkout/{first.json()['id']}/pay", headers=a, json=pay_body())).status_code == 410
    assert (await client.post("/api/checkout/hold", headers=b, json=body)).status_code == 201


async def test_concurrent_holds_on_same_seat_only_one_wins(client):
    import asyncio

    users = [await new_user(client) for _ in range(4)]
    flight, _ = await find_direct(client, start=8)
    seat = (await free_seats(client, flight["id"], users[0]))[0]
    body = {"passengers": PAX, "segments": [{"flight_id": flight["id"], "seat_ids": [seat["id"]]}]}
    results = await asyncio.gather(*(client.post("/api/checkout/hold", headers=h, json=body) for h in users))
    assert sorted(r.status_code for r in results) == [201, 409, 409, 409]


async def test_user_only_keeps_one_active_hold(client):
    h = await new_user(client)
    flight, _ = await find_direct(client, start=6)
    s1, s2 = await free_seats(client, flight["id"], h, 2)
    mk = lambda s: {"passengers": PAX, "segments": [{"flight_id": flight["id"], "seat_ids": [s["id"]]}]}  # noqa: E731
    first = (await client.post("/api/checkout/hold", headers=h, json=mk(s1))).json()
    second = await client.post("/api/checkout/hold", headers=h, json=mk(s2))
    assert second.status_code == 201
    assert (await client.get(f"/api/checkout/{first['id']}", headers=h)).json()["status"] == "RELEASED"
    other = await new_user(client)
    assert (await client.post("/api/checkout/hold", headers=other, json=mk(s1))).status_code == 201  # s1 was freed


# ------------------------------------------------------------------------- checkout, payments, booking
async def test_full_booking_flow_idempotency_pdf_ics_cancel(client):
    h = await new_user(client)
    flight, day = await find_direct(client, start=10)
    seat = (await free_seats(client, flight["id"], h))[0]
    async with SessionLocal() as db:
        room_id = await db.scalar(select(HotelRoom.id).join(Hotel).where(Hotel.city == "Delhi", HotelRoom.room_type == "Deluxe King"))
    ci = date.fromisoformat(day)
    hold = await client.post(
        "/api/checkout/hold",
        headers=h,
        json={
            "currency": "NPR",
            "passengers": PAX,
            "segments": [{"flight_id": flight["id"], "seat_ids": [seat["id"]]}],
            "hotel": {"room_id": room_id, "check_in": ci.isoformat(), "check_out": (ci + timedelta(days=3)).isoformat(), "rooms_count": 1, "guests": 2},
        },
    )
    assert hold.status_code == 201, hold.text
    session = hold.json()
    assert session["currency"] == "NPR" and session["pricing"]["hotel"]["nights"] == 3
    assert abs(session["total_amount"] - (session["pricing"]["flights_total"] + session["pricing"]["hotel_total"])) < 0.02

    # declined card -> 402, seats stay held; the failure is replayed for the same key
    bad_key = uuid.uuid4().hex
    bad = await client.post(f"/api/checkout/{session['id']}/pay", headers=h, json=pay_body(bad_key, card_number="4000000000000002"))
    assert bad.status_code == 402 and "declined" in bad.json()["detail"]
    assert (await client.post(f"/api/checkout/{session['id']}/pay", headers=h, json=pay_body(bad_key))).status_code == 402
    assert (await client.get(f"/api/checkout/{session['id']}", headers=h)).json()["status"] == "HELD"
    # eSewa is NPR-only; wallet in NPR works
    ok_key = uuid.uuid4().hex
    wallet = {"idempotency_key": ok_key, "method": "WALLET", "wallet_provider": "ESEWA", "wallet_id": "9800000000"}
    paid = await client.post(f"/api/checkout/{session['id']}/pay", headers=h, json=wallet)
    assert paid.status_code == 200, paid.text
    result = paid.json()
    assert len(result["pnr"]) == 6 and result["pnr"].isalnum() and result["confirmation_code"].startswith("HB")

    # idempotent replay returns the same booking, no double charge
    again = await client.post(f"/api/checkout/{session['id']}/pay", headers=h, json=wallet)
    assert again.status_code == 200 and again.json()["pnr"] == result["pnr"] and again.json()["idempotent_replay"]
    assert (await client.post(f"/api/checkout/{session['id']}/pay", headers=h, json=pay_body())).status_code == 409

    bookings = (await client.get("/api/bookings", headers=h)).json()
    assert len(bookings["flights"]) == 1 and len(bookings["hotels"]) == 1
    fb, hb = bookings["flights"][0], bookings["hotels"][0]
    assert len(fb["segments"][0]["passengers"][0]["ticket_number"]) == 13

    pdf = await client.get(f"/api/bookings/flights/{fb['id']}/eticket.pdf", headers=h)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    voucher = await client.get(f"/api/bookings/hotels/{hb['id']}/voucher.pdf", headers=h)
    assert voucher.content.startswith(b"%PDF")
    assert (await client.get(f"/api/bookings/flights/{fb['id']}/eticket.pdf", headers=await new_user(client))).status_code == 404

    trip = (await client.get(f"/api/trips/{result['trip_id']}", headers=h)).json()
    kinds = [e["kind"] for e in trip["timeline"]]
    assert kinds.count("FLIGHT_DEPARTURE") == 1 and "HOTEL_CHECK_IN" in kinds and "HOTEL_CHECK_OUT" in kinds
    assert all(e["local_time"][-6:] != "Z" for e in trip["timeline"])  # local offsets, not UTC
    ics = await client.get(f"/api/trips/{trip['id']}/calendar.ics", headers=h)
    assert ics.text.startswith("BEGIN:VCALENDAR") and ics.text.count("BEGIN:VEVENT") == 2

    # share link: private by default, public read-only once enabled, no PNR leak
    token = trip["share_token"]
    assert (await client.get(f"/api/public/trips/{token}")).status_code == 404
    await client.post(f"/api/trips/{trip['id']}/share", headers=h, json={"enabled": True})
    public = await client.get(f"/api/public/trips/{token}")
    assert public.status_code == 200 and result["pnr"] not in public.text and result["confirmation_code"] not in public.text
    assert (await client.get(f"/api/public/trips/{token}/calendar.ics")).status_code == 200
    await client.post(f"/api/trips/{trip['id']}/share", headers=h, json={"enabled": True, "regenerate": True})
    assert (await client.get(f"/api/public/trips/{token}")).status_code == 404

    # cancellation: >72h => 90% flight refund, >48h => 100% hotel refund; inventory returns
    fq = (await client.get(f"/api/bookings/flights/{fb['id']}/cancel-quote", headers=h)).json()
    assert fq["refundable_percent"] == 90 and abs(fq["refund_amount"] - fb["total_amount"] * 0.9) < 0.02
    hq = (await client.get(f"/api/bookings/hotels/{hb['id']}/cancel-quote", headers=h)).json()
    assert hq["refundable_percent"] == 100
    assert (await client.post(f"/api/bookings/flights/{fb['id']}/cancel", headers=h)).status_code == 200
    assert (await client.post(f"/api/bookings/hotels/{hb['id']}/cancel", headers=h)).status_code == 200
    assert (await client.post(f"/api/bookings/flights/{fb['id']}/cancel", headers=h)).status_code == 409
    seats = (await client.get(f"/api/flights/{flight['id']}/seats")).json()
    assert next(s for r in seats["rows"] for s in r["seats"] if s["id"] == seat["id"])["status"] == "AVAILABLE"
    notes = (await client.get("/api/notifications", headers=h)).json()
    assert notes["unread"] >= 3  # booking confirmed + two cancellations


async def test_hotel_availability_overlap_rules(client, admin_h):
    hotel = (await client.post(
        "/api/admin/hotels", headers=admin_h,
        json={"name": "Overlap Test Inn", "city": "Pokhara", "address": "1 Test Rd", "star_rating": 3, "timezone": "Asia/Kathmandu"},
    )).json()
    room = (await client.post(f"/api/admin/hotels/{hotel['id']}/rooms", headers=admin_h, json={"room_type": "Solo", "price_per_night": 30, "total_inventory": 1, "max_guests": 2})).json()

    base = date.today() + timedelta(days=20)
    d = lambda n: (base + timedelta(days=n)).isoformat()  # noqa: E731

    async def hold(h, a, b):
        return await client.post("/api/checkout/hold", headers=h, json={"hotel": {"room_id": room["id"], "check_in": d(a), "check_out": d(b), "guests": 1}})

    async def pay_it(h, r):
        return await client.post(f"/api/checkout/{r.json()['id']}/pay", headers=h, json=pay_body())

    u1, u2 = await new_user(client), await new_user(client)
    r1 = await hold(u1, 0, 5)
    assert r1.status_code == 201
    assert (await hold(u2, 3, 7)).status_code == 409  # overlaps the active hold
    assert (await hold(u2, 5, 7)).status_code == 201  # check_out == check_in does not overlap
    assert (await pay_it(u1, r1)).status_code == 200
    assert (await hold(u2, 4, 6)).status_code == 409  # overlaps the confirmed booking

    search = await client.get("/api/hotels/search", params={"city": "Pokhara", "check_in": d(1), "check_out": d(2)})
    assert "Overlap Test Inn" not in [h["name"] for h in search.json()["results"]]
    search = await client.get("/api/hotels/search", params={"city": "Pokhara", "check_in": d(10), "check_out": d(11)})
    assert "Overlap Test Inn" in [h["name"] for h in search.json()["results"]]


# ------------------------------------------------------------------------- admin, status simulation, seed data
async def test_admin_status_trigger_notifies_demo_traveler(client, admin_h, demo_h):
    trips = (await client.get("/api/trips", headers=demo_h)).json()
    assert trips, "seed should create a demo trip"
    trip = (await client.get(f"/api/trips/{trips[0]['id']}", headers=demo_h)).json()
    assert trip["flight_count"] >= 2 and trip["hotel_count"] == 1
    assert any(e["kind"] == "LAYOVER" for e in trip["timeline"])
    flight_id = trip["timeline"][0]["flight_id"]

    before = (await client.get("/api/notifications", headers=demo_h)).json()["unread"]
    r = await client.post(f"/api/admin/flights/{flight_id}/status", headers=admin_h, json={"status": "GATE_CHANGED", "gate": "Z9"})
    assert r.status_code == 200 and r.json()["gate"] == "Z9"
    after = (await client.get("/api/notifications", headers=demo_h)).json()
    assert after["unread"] == before + 1 and "Z9" in after["items"][0]["message"]

    delayed = await client.post(f"/api/admin/flights/{flight_id}/status", headers=admin_h, json={"status": "DELAYED", "delay_minutes": 90})
    assert delayed.json()["delay_minutes"] == 90
    refreshed = (await client.get(f"/api/trips/{trip['id']}", headers=demo_h)).json()
    assert any(a["flight_id"] == flight_id and a["status"] == "DELAYED" for a in refreshed["alerts"])
    assert (await client.post(f"/api/admin/flights/{flight_id}/status", headers=admin_h, json={"status": "DELAYED"})).status_code == 422

    sim = await client.post("/api/admin/simulate?count=2", headers=admin_h)
    assert sim.status_code == 200


async def test_admin_crud_and_metrics(client, admin_h):
    ap = await client.post("/api/admin/airports", headers=admin_h, json={"code": "bhr", "name": "Bharatpur Airport", "city": "Bharatpur", "country": "Nepal", "timezone": "Asia/Kathmandu"})
    assert ap.status_code == 201 and ap.json()["code"] == "BHR"
    assert (await client.post("/api/admin/airports", headers=admin_h, json={"code": "XXX", "name": "n", "city": "c", "country": "c", "timezone": "Mars/Base"})).status_code == 422
    dep = datetime.now(timezone.utc) + timedelta(days=3)
    fl = await client.post(
        "/api/admin/flights", headers=admin_h,
        json={"flight_number": "U4999", "airline_code": "U4", "origin_code": "KTM", "dest_code": "BHR", "departure_time": dep.isoformat(), "arrival_time": (dep + timedelta(minutes=25)).isoformat(), "base_price": 60, "layout": "TURBOPROP", "aircraft": "ATR 72"},
    )
    assert fl.status_code == 201 and fl.json()["seats_total"] == 32
    assert (await client.delete("/api/admin/airports/BHR", headers=admin_h)).status_code == 409  # still in use
    assert (await client.delete(f"/api/admin/flights/{fl.json()['id']}", headers=admin_h)).status_code == 204
    assert (await client.delete("/api/admin/airports/BHR", headers=admin_h)).status_code == 204

    m = (await client.get("/api/admin/metrics", headers=admin_h)).json()
    assert m["total_bookings"] >= 2 and m["revenue"]["flights"] > 0 and m["revenue"]["hotels"] > 0
    assert 0 < m["flight_occupancy_pct"] < 100 and len(m["bookings_by_day"]) == 14


async def test_seed_content(client):
    airports = (await client.get("/api/airports")).json()
    assert {"KTM", "DEL", "DXB", "DOH", "SIN", "LHR", "JFK", "NRT"} <= {a["code"] for a in airports}
    treks = (await client.get("/api/destinations")).json()
    assert any(t["slug"] == "everest-base-camp-trek" and t["gateway_airport"] == "LUA" for t in treks)
    cities = {c["city"] for c in (await client.get("/api/hotels/cities")).json()}
    assert {"Kathmandu", "Pokhara", "Lukla", "London"} <= cities
    admin = await login(client, "admin@travel.com", "Admin@123")
    flights = (await client.get("/api/admin/flights?limit=1", headers=admin)).json()
    assert flights["total"] >= 30
