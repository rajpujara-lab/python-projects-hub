"""Aircraft seat layouts, seat generation and seat-map building."""

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Flight, FlightSeat
from .pricing import CABIN_MODIFIERS, EXTRA_LEGROOM_MODIFIER

# cabin -> (row range, column groups separated by aisles)
LAYOUTS: dict[str, dict] = {
    "NARROWBODY": {
        "BUSINESS": {"rows": range(1, 3), "groups": [["A", "C"], ["D", "F"]]},
        "PREMIUM_ECONOMY": {"rows": range(3, 5), "groups": [["A", "C"], ["D", "F"]]},
        "ECONOMY": {"rows": range(5, 26), "groups": [["A", "B", "C"], ["D", "E", "F"]]},
        "legroom_rows": {5, 14},
    },
    "WIDEBODY": {
        "BUSINESS": {"rows": range(1, 4), "groups": [["A", "C"], ["D", "G"], ["H", "K"]]},
        "PREMIUM_ECONOMY": {"rows": range(4, 7), "groups": [["A", "B"], ["D", "E", "F", "G"], ["J", "K"]]},
        "ECONOMY": {"rows": range(7, 21), "groups": [["A", "B", "C"], ["D", "E", "F", "G"], ["H", "J", "K"]]},
        "legroom_rows": {7, 16},
    },
    "TURBOPROP": {
        "ECONOMY": {"rows": range(1, 9), "groups": [["A", "B"], ["C", "D"]]},
        "legroom_rows": {1},
    },
}


def cabin_groups(layout: str) -> dict[str, list[list[str]]]:
    return {c: spec["groups"] for c, spec in LAYOUTS[layout].items() if c != "legroom_rows"}


def build_seat_rows(flight_id: int, layout: str) -> list[dict]:
    spec = LAYOUTS[layout]
    rows: list[dict] = []
    for cabin, cabin_spec in spec.items():
        if cabin == "legroom_rows":
            continue
        for row in cabin_spec["rows"]:
            legroom = row in spec["legroom_rows"] and cabin == "ECONOMY"
            modifier = CABIN_MODIFIERS[cabin] + (EXTRA_LEGROOM_MODIFIER if legroom else Decimal(0))
            for group in cabin_spec["groups"]:
                for col in group:
                    rows.append(
                        {
                            "flight_id": flight_id,
                            "seat_number": f"{row}{col}",
                            "cabin_class": cabin,
                            "price_modifier": modifier,
                            "is_extra_legroom": legroom,
                            "is_booked": False,
                        }
                    )
    return rows


async def generate_seats(db: AsyncSession, flight_id: int, layout: str) -> int:
    rows = build_seat_rows(flight_id, layout)
    await db.execute(insert(FlightSeat), rows)
    return len(rows)


def _seat_status(seat: FlightSeat, user_id: int | None, now: datetime) -> str:
    if seat.is_booked:
        return "OCCUPIED"
    if seat.locked_until and seat.locked_until > now:
        return "MINE" if seat.locked_by_user_id == user_id else "HELD"
    return "AVAILABLE"


async def build_seat_map(db: AsyncSession, flight: Flight, user_id: int | None) -> dict:
    now = datetime.now(timezone.utc)
    seats = (
        await db.scalars(select(FlightSeat).where(FlightSeat.flight_id == flight.id))
    ).all()
    rows: dict[int, dict] = {}
    for s in seats:
        row_no = int("".join(ch for ch in s.seat_number if ch.isdigit()))
        col = "".join(ch for ch in s.seat_number if ch.isalpha())
        row = rows.setdefault(row_no, {"row": row_no, "cabin_class": s.cabin_class, "seats": []})
        row["seats"].append(
            {
                "id": s.id,
                "seat_number": s.seat_number,
                "column": col,
                "cabin_class": s.cabin_class,
                "status": _seat_status(s, user_id, now),
                "is_extra_legroom": s.is_extra_legroom,
                "price_modifier": float(s.price_modifier),
            }
        )
    ordered = [rows[k] for k in sorted(rows)]
    for r in ordered:
        r["seats"].sort(key=lambda x: x["column"])
    return {"flight_id": flight.id, "layout": flight.layout, "cabin_layouts": cabin_groups(flight.layout), "rows": ordered}
