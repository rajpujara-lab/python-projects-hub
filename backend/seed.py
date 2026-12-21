"""Database seed: airports, airlines, 30+ days of flights with seat maps, hotels, trek destinations,
an admin, a demo traveler and a pre-built multi-leg trip (flights + hotel).

Run:  python seed.py            (idempotent: does nothing when users already exist)
      python seed.py --reset    (drops all tables first)
"""

import asyncio
import random
import sys
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, insert, select

from app.config import get_settings
from app.database import Base, SessionLocal, create_all, engine
from app.models import (
    Airline,
    Airport,
    Flight,
    FlightSeat,
    Hotel,
    HotelRoom,
    Role,
    TrekDestination,
    TravelerProfile,
    User,
)
from app.security import hash_password
from app.services.seatmap import build_seat_rows

AIRPORTS = [
    ("KTM", "Tribhuvan International Airport", "Kathmandu", "Nepal", "Asia/Kathmandu"),
    ("DEL", "Indira Gandhi International Airport", "Delhi", "India", "Asia/Kolkata"),
    ("DXB", "Dubai International Airport", "Dubai", "United Arab Emirates", "Asia/Dubai"),
    ("DOH", "Hamad International Airport", "Doha", "Qatar", "Asia/Qatar"),
    ("SIN", "Changi Airport", "Singapore", "Singapore", "Asia/Singapore"),
    ("LHR", "Heathrow Airport", "London", "United Kingdom", "Europe/London"),
    ("JFK", "John F. Kennedy International Airport", "New York", "United States", "America/New_York"),
    ("NRT", "Narita International Airport", "Tokyo", "Japan", "Asia/Tokyo"),
    ("PKR", "Pokhara International Airport", "Pokhara", "Nepal", "Asia/Kathmandu"),
    ("LUA", "Tenzing-Hillary Airport (Lukla)", "Lukla", "Nepal", "Asia/Kathmandu"),
]

AIRLINES = [
    ("RA", "Nepal Airlines", "Nepal"),
    ("U4", "Buddha Air", "Nepal"),
    ("YT", "Yeti Airlines", "Nepal"),
    ("9N", "Tara Air", "Nepal"),
    ("AI", "Air India", "India"),
    ("EK", "Emirates", "United Arab Emirates"),
    ("QR", "Qatar Airways", "Qatar"),
    ("SQ", "Singapore Airlines", "Singapore"),
    ("BA", "British Airways", "United Kingdom"),
    ("JL", "Japan Airlines", "Japan"),
]

NB, WB, TP = "NARROWBODY", "WIDEBODY", "TURBOPROP"
# (route, airline, number, local departure, duration minutes, base USD, aircraft, layout, every N days, day offset)
SCHEDULE = [
    ("KTM-DEL", "AI", 212, "08:30", 115, 175, "Airbus A320", NB, 1, 0),
    ("KTM-DEL", "RA", 215, "15:10", 120, 160, "Airbus A320", NB, 2, 1),
    ("DEL-KTM", "AI", 213, "11:15", 125, 175, "Airbus A320", NB, 1, 0),
    ("DEL-KTM", "RA", 216, "18:20", 125, 160, "Airbus A320", NB, 2, 1),
    ("KTM-DXB", "EK", 2503, "03:40", 255, 330, "Boeing 777-300ER", WB, 1, 0),
    ("DXB-KTM", "EK", 2504, "09:05", 255, 330, "Boeing 777-300ER", WB, 1, 0),
    ("KTM-DOH", "QR", 649, "07:45", 280, 360, "Boeing 787-8", WB, 2, 0),
    ("DOH-KTM", "QR", 648, "02:10", 290, 360, "Boeing 787-8", WB, 2, 0),
    ("KTM-SIN", "SQ", 411, "10:20", 335, 410, "Airbus A350-900", WB, 3, 0),
    ("SIN-KTM", "SQ", 412, "00:40", 340, 410, "Airbus A350-900", WB, 3, 1),
    ("KTM-PKR", "U4", 701, "07:00", 30, 75, "ATR 72-500", TP, 1, 0),
    ("KTM-PKR", "YT", 633, "11:15", 30, 82, "ATR 72-500", TP, 2, 0),
    ("PKR-KTM", "U4", 702, "08:15", 30, 75, "ATR 72-500", TP, 1, 0),
    ("PKR-KTM", "YT", 634, "13:00", 30, 82, "ATR 72-500", TP, 2, 1),
    ("KTM-LUA", "9N", 301, "06:15", 35, 190, "DHC-6 Twin Otter", TP, 1, 0),
    ("KTM-LUA", "YT", 311, "07:00", 35, 195, "Dornier 228", TP, 2, 1),
    ("LUA-KTM", "9N", 302, "07:10", 35, 190, "DHC-6 Twin Otter", TP, 1, 0),
    ("LUA-KTM", "YT", 312, "08:05", 35, 195, "Dornier 228", TP, 2, 1),
    ("DEL-DXB", "EK", 517, "14:20", 220, 210, "Boeing 777-300ER", WB, 1, 0),
    ("DXB-DEL", "EK", 512, "09:30", 205, 210, "Boeing 777-300ER", WB, 1, 0),
    ("DEL-LHR", "BA", 142, "13:45", 555, 520, "Boeing 787-9", WB, 1, 0),
    ("LHR-DEL", "BA", 143, "20:30", 520, 520, "Boeing 787-9", WB, 1, 0),
    ("DEL-SIN", "SQ", 403, "08:55", 335, 260, "Airbus A350-900", WB, 2, 0),
    ("SIN-DEL", "SQ", 402, "09:40", 330, 260, "Airbus A350-900", WB, 2, 1),
    ("DXB-LHR", "EK", 1, "08:30", 450, 480, "Airbus A380-800", WB, 1, 0),
    ("DXB-LHR", "BA", 106, "14:00", 460, 455, "Boeing 777-200", WB, 2, 1),
    ("LHR-DXB", "EK", 2, "14:15", 400, 480, "Airbus A380-800", WB, 1, 0),
    ("LHR-DXB", "BA", 107, "21:40", 405, 455, "Boeing 777-200", WB, 2, 1),
    ("DXB-JFK", "EK", 201, "08:30", 840, 780, "Airbus A380-800", WB, 2, 0),
    ("JFK-DXB", "EK", 202, "23:00", 760, 780, "Airbus A380-800", WB, 2, 1),
    ("DOH-JFK", "QR", 701, "07:55", 780, 760, "Boeing 777-300ER", WB, 2, 0),
    ("JFK-DOH", "QR", 702, "18:35", 745, 760, "Boeing 777-300ER", WB, 2, 1),
    ("DOH-LHR", "QR", 11, "07:20", 425, 430, "Airbus A350-1000", WB, 1, 0),
    ("LHR-DOH", "QR", 12, "13:10", 380, 430, "Airbus A350-1000", WB, 1, 0),
    ("DOH-SIN", "QR", 946, "08:40", 450, 360, "Boeing 787-8", WB, 3, 0),
    ("SIN-NRT", "SQ", 12, "09:00", 410, 390, "Airbus A350-900", WB, 2, 0),
    ("NRT-SIN", "JL", 711, "11:00", 440, 390, "Boeing 787-8", WB, 2, 1),
    ("SIN-NRT", "JL", 36, "23:55", 415, 370, "Boeing 737-800", NB, 3, 1),
    ("LHR-JFK", "BA", 175, "10:30", 475, 520, "Boeing 777-200", WB, 1, 0),
    ("JFK-LHR", "BA", 112, "19:00", 420, 520, "Boeing 777-200", WB, 1, 0),
    ("DXB-SIN", "EK", 354, "09:15", 450, 340, "Boeing 777-300ER", WB, 3, 0),
    ("SIN-DXB", "EK", 355, "01:55", 440, 340, "Boeing 777-300ER", WB, 3, 1),
    ("DXB-NRT", "EK", 318, "02:30", 580, 640, "Boeing 777-300ER", WB, 3, 2),
    ("NRT-DXB", "EK", 319, "11:30", 640, 640, "Boeing 777-300ER", WB, 3, 0),
]

# city -> (hotel name, stars, address, amenities, tax, rooms[(type, usd/night, inventory, max guests, bed, desc)])
STD = "Standard"
HOTELS = [
    ("Kathmandu", "Nepal", "Asia/Kathmandu", "Himalaya Grand Kathmandu", 5, "Durbar Marg, Kathmandu 44600", ["WiFi", "Pool", "Spa", "Airport shuttle", "Restaurant", "Gym"], 0.13,
     [("Deluxe Mountain View", 145, 12, 2, "King", "Balcony facing the Himalayan range"), ("Executive Suite", 260, 5, 3, "King", "Separate living area and lounge access"), ("Family Room", 190, 6, 4, "2 Queen", "Spacious room for families")]),
    ("Kathmandu", "Nepal", "Asia/Kathmandu", "Thamel Courtyard Boutique", 3, "Thamel Marg, Kathmandu 44600", ["WiFi", "Breakfast included", "Garden", "Trek gear storage"], 0.13,
     [(STD, 45, 14, 2, "Double", "Cosy room around a quiet courtyard"), ("Superior", 65, 8, 3, "Queen", "Larger room with balcony")]),
    ("Kathmandu", "Nepal", "Asia/Kathmandu", "Boudha Stupa View Hotel", 4, "Boudhanath Road, Kathmandu 44600", ["WiFi", "Rooftop terrace", "Restaurant", "Airport shuttle"], 0.13,
     [("Deluxe Twin", 85, 10, 2, "2 Single", "Twin beds with stupa views"), ("Stupa Suite", 150, 4, 3, "King", "Corner suite overlooking Boudhanath")]),
    ("Pokhara", "Nepal", "Asia/Kathmandu", "Fewa Lakeside Resort", 4, "Lakeside Road, Pokhara 33700", ["WiFi", "Lake view", "Pool", "Restaurant", "Yoga deck"], 0.13,
     [("Lake View Deluxe", 95, 14, 2, "King", "Private balcony over Phewa Lake"), ("Garden Cottage", 70, 8, 3, "Queen", "Cottage in the lush garden")]),
    ("Pokhara", "Nepal", "Asia/Kathmandu", "Annapurna View Lodge", 3, "Sarangkot Road, Pokhara 33700", ["WiFi", "Breakfast included", "Trek briefing desk", "Mountain view"], 0.13,
     [(STD, 38, 12, 2, "Double", "Simple room with Annapurna views"), ("Family Suite", 72, 4, 4, "2 Double", "Two connected rooms")]),
    ("Lukla", "Nepal", "Asia/Kathmandu", "Lukla Summit Lodge", 3, "Main Bazaar, Lukla 56000", ["WiFi (limited)", "Heated dining room", "Trek briefing desk", "Hot showers"], 0.13,
     [("Twin Sherpa Room", 40, 10, 2, "2 Single", "Warm twin room with duvets"), ("Private Double", 55, 6, 2, "Double", "Private bathroom and mountain view")]),
    ("Namche Bazaar", "Nepal", "Asia/Kathmandu", "Namche Sherpa Inn", 3, "Namche Bazaar, Khumbu 56000", ["Bakery cafe", "Heated rooms", "Everest view", "Oxygen on request"], 0.13,
     [("Twin Room", 50, 9, 2, "2 Single", "Acclimatisation stop with Kongde Ri views"), ("Deluxe Everest View", 85, 4, 2, "Double", "Floor-to-ceiling windows facing Thamserku")]),
    ("Delhi", "India", "Asia/Kolkata", "Connaught Palace Suites", 5, "Connaught Place, New Delhi 110001", ["WiFi", "Pool", "Spa", "Restaurant", "Business centre"], 0.12,
     [("Deluxe King", 130, 14, 2, "King", "Elegant room in central Delhi"), ("Palace Suite", 280, 4, 3, "King", "Heritage-style suite with lounge")]),
    ("Delhi", "India", "Asia/Kolkata", "Paharganj Transit Stay", 2, "Main Bazaar Road, Paharganj, New Delhi 110055", ["WiFi", "24h reception", "Near metro"], 0.12,
     [(STD, 28, 16, 2, "Double", "Clean and compact"), ("Triple Room", 40, 6, 3, "3 Single", "Budget room for groups")]),
    ("Dubai", "United Arab Emirates", "Asia/Dubai", "Marina Skyline Hotel", 5, "Dubai Marina Walk, Dubai", ["WiFi", "Infinity pool", "Beach access", "Spa", "Restaurant"], 0.15,
     [("Sea View Room", 210, 18, 2, "King", "High-floor view of the marina"), ("Skyline Suite", 420, 5, 4, "King + Sofa bed", "Panoramic suite")]),
    ("Dubai", "United Arab Emirates", "Asia/Dubai", "Deira Creek Hotel", 3, "Al Rigga Road, Deira, Dubai", ["WiFi", "Breakfast included", "Airport shuttle"], 0.15,
     [(STD, 75, 15, 2, "Queen", "Comfortable city room"), ("Family Room", 110, 6, 4, "2 Queen", "Space for four")]),
    ("Doha", "Qatar", "Asia/Qatar", "Corniche Pearl Hotel", 5, "Al Corniche Street, Doha", ["WiFi", "Pool", "Spa", "Private beach", "Restaurant"], 0.10,
     [("Deluxe Bay View", 185, 14, 2, "King", "Views over Doha Bay"), ("Pearl Suite", 340, 4, 3, "King", "Suite with lounge access")]),
    ("Singapore", "Singapore", "Asia/Singapore", "Marina Bay Residences", 5, "Bayfront Avenue, Singapore", ["WiFi", "Rooftop pool", "Gym", "Spa", "Restaurant"], 0.17,
     [("Deluxe City View", 260, 16, 2, "King", "Skyline views"), ("Bay Suite", 480, 4, 3, "King", "Marina Bay suite")]),
    ("Singapore", "Singapore", "Asia/Singapore", "Little India Pod Inn", 2, "Serangoon Road, Singapore", ["WiFi", "Self check-in", "Near MRT"], 0.17,
     [("Pod Single", 55, 20, 1, "Single", "Compact capsule pod"), ("Queen Room", 95, 8, 2, "Queen", "Small private room")]),
    ("London", "United Kingdom", "Europe/London", "Kensington Gardens Hotel", 4, "Queen's Gate, London SW7", ["WiFi", "Breakfast included", "Restaurant", "Bar"], 0.20,
     [("Classic Double", 190, 14, 2, "Double", "Traditional townhouse room"), ("Executive Suite", 340, 4, 3, "King", "Spacious suite near Hyde Park")]),
    ("London", "United Kingdom", "Europe/London", "Heathrow Airport Lodge", 3, "Bath Road, Hounslow TW6", ["WiFi", "Airport shuttle", "24h reception"], 0.20,
     [(STD, 110, 20, 2, "Queen", "Quiet room near Terminal 5"), ("Family Room", 150, 6, 4, "2 Double", "Family friendly")]),
    ("New York", "United States", "America/New_York", "Midtown Manhattan Suites", 4, "W 44th Street, New York, NY 10036", ["WiFi", "Gym", "Restaurant", "Concierge"], 0.145,
     [("Deluxe Queen", 240, 18, 2, "Queen", "Compact midtown room"), ("One-Bedroom Suite", 410, 5, 4, "King + Sofa bed", "Separate bedroom and living room")]),
    ("New York", "United States", "America/New_York", "Queens Airport Inn", 3, "Rockaway Blvd, Queens, NY 11430", ["WiFi", "Airport shuttle", "Breakfast included"], 0.145,
     [(STD, 130, 16, 2, "Queen", "Near JFK Terminal 4"), ("Double Double", 155, 8, 4, "2 Double", "Two double beds")]),
    ("Tokyo", "Japan", "Asia/Tokyo", "Shinjuku Tower Hotel", 4, "Nishi-Shinjuku, Tokyo", ["WiFi", "Onsen bath", "Restaurant", "Gym"], 0.10,
     [("Deluxe Twin", 170, 16, 2, "2 Single", "City views and onsen access"), ("Tower Suite", 330, 4, 3, "King", "Corner suite")]),
    ("Tokyo", "Japan", "Asia/Tokyo", "Narita Gateway Inn", 3, "Narita-shi, Chiba", ["WiFi", "Airport shuttle", "Breakfast included"], 0.10,
     [(STD, 80, 18, 2, "Double", "Convenient for early flights"), ("Triple Room", 110, 6, 3, "3 Single", "Great for groups")]),
]

TREKS = [
    ("everest-base-camp-trek", "Everest Base Camp Trek", "Khumbu", "Trek", 14, "Challenging", 5364, 1500, "LUA", "Lukla", "Mar-May, Sep-Nov",
     "The classic walk to the foot of the world's highest mountain via Namche Bazaar, Tengboche and Gorak Shep, with sunrise from Kala Patthar.",
     ["Fly Kathmandu-Lukla", "Namche Bazaar & Sherpa culture", "Kala Patthar sunrise (5,545 m)", "Tengboche Monastery"]),
    ("ebc-trek-with-helicopter-return", "Everest Base Camp Trek with Helicopter Return", "Khumbu", "Trek", 12, "Challenging", 5364, 2300, "LUA", "Lukla", "Mar-May, Sep-Nov",
     "Trek up to Everest Base Camp and save the descent days with a scenic helicopter flight back.",
     ["Helicopter return", "Kala Patthar sunrise",      "Namche Bazaar"]),
    ("gokyo-to-everest-base-camp-trek", "Gokyo to Everest Base Camp Trek", "Khumbu", "Trek", 17, "Strenuous", 5357, 1750, "LUA", "Lukla", "Mar-May, Sep-Nov",
     "Combine the turquoise Gokyo Lakes with Everest Base Camp over the Cho La Pass.",
     ["Gokyo Lakes", "Cho La Pass (5,420 m)", "Gokyo Ri viewpoint"]),
    ("everest-base-camp-luxury-trek", "Everest Base Camp Luxury Trek", "Khumbu", "Luxury", 14, "Challenging", 5364, 3150, "LUA", "Lukla", "Mar-May, Sep-Nov",
     "Everest Base Camp with premium lodges, private guides and comfort at every stop.",
     ["Premium lodges", "Private guide & porters",      "Kala Patthar sunrise"]),
    ("annapurna-base-camp-trek", "Annapurna Base Camp Trek", "Annapurna", "Trek", 12, "Moderate", 4130, 980, "PKR", "Pokhara", "Mar-May, Sep-Nov",
     "Walk into the Annapurna Sanctuary, a natural amphitheatre ringed by 7,000-8,000 m peaks.",
     ["Annapurna Sanctuary", "Machhapuchhre views", "Natural hot springs at Jhinu"]),
    ("annapurna-circuit-trek", "Annapurna Circuit Trek", "Annapurna", "Trek", 13, "Challenging", 5416, 1250, "PKR", "Pokhara", "Mar-May, Oct-Nov",
     "Cross the Thorong La Pass on one of the world's great long-distance treks.",
     ["Thorong La Pass (5,416 m)", "Muktinath temple", "Kali Gandaki gorge"]),
    ("ghorepani-poon-hill-trek", "Ghorepani Poon Hill Trek", "Annapurna", "Short Trek", 9, "Easy-Moderate", 3210, 780, "PKR", "Pokhara", "Feb-May, Sep-Dec",
     "A short rhododendron-forest trek to the famous Poon Hill sunrise viewpoint.",
     ["Poon Hill sunrise", "Gurung villages", "Rhododendron forests"]),
    ("annapurna-in-luxury", "Annapurna in Luxury", "Annapurna", "Luxury", 9, "Easy-Moderate", 3210, 2350, "PKR", "Pokhara", "Feb-May, Sep-Dec",
     "A comfort-first journey through the Annapurna foothills with luxury lodges.",
     ["Luxury lodges", "Private guide",      "Poon Hill sunrise"]),
    ("manaslu-circuit-trek", "Manaslu Circuit Trek", "Manaslu", "Trek", 15, "Challenging", 5160, 1500, "KTM", "Kathmandu", "Mar-May, Sep-Nov",
     "A remote, restricted-area circuit around the eighth-highest mountain, crossing Larkya La.",
     ["Larkya La Pass (5,160 m)", "Tibetan-influenced villages", "Fewer crowds"]),
    ("island-peak-climbing", "Island Peak Climbing", "Khumbu", "Peak Climbing", 15, "Strenuous", 6189, 2600, "LUA", "Lukla", "Apr-May, Oct-Nov",
     "Summit Imja Tse (Island Peak), a classic first Himalayan climb combined with the Everest trail.",
     ["6,189 m summit", "Guided technical climb", "Everest region trails"]),
    ("mera-peak-climbing", "Mera Peak Climbing", "Khumbu", "Peak Climbing", 19, "Strenuous", 6476, 2700, "LUA", "Lukla", "Apr-May, Oct-Nov",
     "Nepal's highest trekking peak with five 8,000 m summits in view.",
     ["6,476 m summit", "Hinku valley", "Panoramic Himalayan views"]),
]


def _hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


async def seed_database() -> None:
    rng = random.Random(42)
    async with SessionLocal() as db:
        if await db.scalar(select(func.count(User.id))):
            print("Database already seeded - skipping")
            return

        db.add_all([Airport(code=c, name=n, city=ci, country=co, timezone=tz) for c, n, ci, co, tz in AIRPORTS])
        db.add_all([Airline(code=c, name=n, country=co) for c, n, co in AIRLINES])
        await db.flush()

        # ---- flights for the next 30 days + generated seat maps
        tz_by_code = {a[0]: a[4] for a in AIRPORTS}
        today = date.today()
        flights: list[Flight] = []
        for route, airline, number, dep_local, minutes, base, aircraft, layout, step, offset in SCHEDULE:
            origin, dest = route.split("-")
            for d in range(1, 31):
                if (d + offset) % step:
                    continue
                dep = datetime.combine(today + timedelta(days=d), _hhmm(dep_local), tzinfo=ZoneInfo(tz_by_code[origin]))
                dep_utc = dep.astimezone(timezone.utc)
                flights.append(
                    Flight(
                        flight_number=f"{airline}{number}",
                        airline_code=airline,
                        origin_code=origin,
                        dest_code=dest,
                        departure_time=dep_utc,
                        arrival_time=dep_utc + timedelta(minutes=minutes),
                        base_price=Decimal(str(round(base * rng.uniform(0.92, 1.12), 2))),
                        gate=f"{rng.choice('ABCD')}{rng.randint(1, 24)}",
                        aircraft=aircraft,
                        layout=layout,
                    )
                )
        db.add_all(flights)
        await db.flush()

        seat_rows: list[dict] = []
        for f in flights:
            occupancy = rng.uniform(0.12, 0.7)
            for row in build_seat_rows(f.id, f.layout):
                row["is_booked"] = rng.random() < occupancy
                seat_rows.append(row)
            if len(seat_rows) > 8000:
                await db.execute(insert(FlightSeat), seat_rows)
                seat_rows = []
        if seat_rows:
            await db.execute(insert(FlightSeat), seat_rows)

        # ---- hotels
        for city, country, tz, name, stars, address, amenities, tax, rooms in HOTELS:
            hotel = Hotel(
                name=name, city=city, country=country, address=address, star_rating=stars, amenities_json=amenities,
                timezone=tz, tax_rate=Decimal(str(tax)), free_cancellation_hours=48 if stars >= 4 else 24,
                description=f"{name} offers {'luxury' if stars == 5 else 'comfortable'} accommodation in {city}, {country}.",
            )
            hotel.rooms = [
                HotelRoom(room_type=t, price_per_night=Decimal(str(p)), total_inventory=inv, max_guests=g, bed_type=bed, description=desc)
                for t, p, inv, g, bed, desc in rooms
            ]
            db.add(hotel)

        # ---- trekking destinations
        for slug, name, region, cat, days, diff, alt, price, gw, hcity, season, summary, highlights in TREKS:
            db.add(
                TrekDestination(
                    slug=slug, name=name, region=region, category=cat, duration_days=days, difficulty=diff,
                    max_altitude_m=alt, from_price_usd=Decimal(price), gateway_airport=gw, hotel_city=hcity,
                    best_season=season, summary=summary, highlights_json=highlights,
                )
            )

        # ---- users
        admin = User(email="admin@travel.com", password_hash=hash_password("Admin@123"), full_name="Site Admin", role=Role.ADMIN.value)
        demo = User(email="user@travel.com", password_hash=hash_password("User@123"), full_name="Demo Traveler", role=Role.TRAVELER.value)
        demo.profiles = [
            TravelerProfile(full_name="Demo Traveler", passport_no="P1234567", dob=date(1990, 5, 14), nationality="Nepali",
                            frequent_flyer_no="RA-99887766", preferences_json={"meal": "VEGETARIAN", "seat": "WINDOW"}, is_primary=True),
            TravelerProfile(full_name="Sita Traveler", passport_no="P7654321", dob=date(1992, 11, 2), nationality="Nepali",
                            frequent_flyer_no=None, preferences_json={"meal": "STANDARD", "seat": "AISLE"}),
        ]
        db.add_all([admin, demo])
        await db.commit()
        print(f"Seeded {len(flights)} flights, {len(HOTELS)} hotels, {len(AIRPORTS)} airports")

    await _seed_demo_trip()


async def _seed_demo_trip() -> None:
    """Books Kathmandu -> London (via a connection) and back, plus a London hotel, through the real checkout flow."""
    from app.models import FlightSeat as Seat
    from app.schemas import HoldIn, HotelHoldIn, PassengerIn, PaymentIn, SegmentSeatsIn
    from app.services import checkout as checkout_svc
    from app.services import status_sim
    from app.services.flight_search import search_itineraries

    async with SessionLocal() as db:
        user = await db.scalar(select(User).where(User.email == "user@travel.com"))
        out_day = date.today() + timedelta(days=7)
        out = await search_itineraries(db, "KTM", "LHR", out_day, passengers=2, cabin="ECONOMY", max_stops=1, sort="duration")
        if not out:
            print("Could not find an outbound itinerary for the demo trip")
            return
        outbound = out[0]
        arrival_date = outbound["segments"][-1]["arrival_local"][:10]
        back_day = out_day + timedelta(days=5)
        back = await search_itineraries(db, "LHR", "KTM", back_day, passengers=2, cabin="ECONOMY", max_stops=1, sort="duration")
        if not back:
            print("Could not find a return itinerary for the demo trip")
            return
        inbound = back[0]

        segments = []
        for itin in (outbound, inbound):
            for seg in itin["segments"]:
                seats = (
                    await db.scalars(
                        select(Seat)
                        .where(Seat.flight_id == seg["id"], Seat.cabin_class == "ECONOMY", Seat.is_booked.is_(False), Seat.locked_until.is_(None))
                        .order_by(Seat.id)
                        .limit(2)
                    )
                ).all()
                segments.append(SegmentSeatsIn(flight_id=seg["id"], seat_ids=[s.id for s in seats]))

        hold = await checkout_svc.create_hold(
            db,
            user,
            HoldIn(
                currency="USD",
                trip_title="Kathmandu to London escape",
                passengers=[
                    PassengerIn(full_name="Demo Traveler", passport_no="P1234567", dob=date(1990, 5, 14), nationality="Nepali", frequent_flyer_no="RA-99887766"),
                    PassengerIn(full_name="Sita Traveler", passport_no="P7654321", dob=date(1992, 11, 2), nationality="Nepali"),
                ],
                segments=segments,
                hotel=HotelHoldIn(
                    room_id=(await db.scalar(select(HotelRoom.id).join(Hotel).where(Hotel.name == "Kensington Gardens Hotel", HotelRoom.room_type == "Classic Double"))),
                    check_in=date.fromisoformat(arrival_date),
                    check_out=back_day,
                    rooms_count=1,
                    guests=2,
                    guest_name="Demo Traveler",
                ),
            ),
        )
        result = await checkout_svc.pay(
            db, user, hold.id,
            PaymentIn(idempotency_key="seed-demo-trip-0001", method="CARD", card_number="4242424242424242", card_expiry="12/39", card_cvc="123", card_holder="Demo Traveler"),
        )
        # a live alert on the itinerary dashboard
        first_flight = await db.get(Flight, outbound["segments"][0]["id"])
        await status_sim.apply_status(db, first_flight, "DELAYED", delay_minutes=45, source="SIMULATOR")
        await db.commit()
        print(f"Demo trip created: PNR {result['pnr']} / hotel {result['confirmation_code']}")


async def main(reset: bool) -> None:
    if reset:
        from app import models  # noqa: F401

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
    if get_settings().auto_create_tables or reset:
        await create_all()
    await seed_database()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main("--reset" in sys.argv))
