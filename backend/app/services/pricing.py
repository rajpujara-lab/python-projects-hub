from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal

CURRENCIES = {"USD": Decimal("1"), "EUR": Decimal("0.92"), "NPR": Decimal("133.50")}
CABIN_MODIFIERS = {
    "ECONOMY": Decimal("0"),
    "PREMIUM_ECONOMY": Decimal("0.65"),
    "BUSINESS": Decimal("2.20"),
}
EXTRA_LEGROOM_MODIFIER = Decimal("0.15")
FLIGHT_TAX_RATE = Decimal("0.09")  # airport taxes & fees
LONG_STAY_NIGHTS = 7
LONG_STAY_DISCOUNT = Decimal("0.10")


def money(value: Decimal | float | int | str) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def convert(amount_usd: Decimal | float, currency: str) -> Decimal:
    if currency not in CURRENCIES:
        raise ValueError(f"Unsupported currency {currency}")
    return money(Decimal(amount_usd) * CURRENCIES[currency])


def demand_multiplier(departure: datetime, load_factor: float, now: datetime | None = None) -> Decimal:
    """Simple yield-management: closer departures and fuller aircraft cost more."""
    now = now or datetime.now(timezone.utc)
    days = (departure - now).total_seconds() / 86400
    if days <= 2:
        mult = Decimal("1.30")
    elif days <= 7:
        mult = Decimal("1.15")
    elif days <= 14:
        mult = Decimal("1.05")
    elif days > 30:
        mult = Decimal("0.95")
    else:
        mult = Decimal("1.00")
    if load_factor > 0.8:
        mult *= Decimal("1.12")
    elif load_factor > 0.6:
        mult *= Decimal("1.05")
    return mult


def fare_usd(base_price: Decimal, modifier: Decimal, demand: Decimal) -> Decimal:
    return money(Decimal(base_price) * (Decimal(1) + Decimal(modifier)) * demand)


def nights_between(check_in: date, check_out: date) -> int:
    return (check_out - check_in).days


def hotel_quote_usd(price_per_night: Decimal, nights: int, rooms: int, tax_rate: Decimal) -> dict:
    subtotal = Decimal(price_per_night) * nights * rooms
    discount = money(subtotal * LONG_STAY_DISCOUNT) if nights >= LONG_STAY_NIGHTS else Decimal("0.00")
    taxable = subtotal - discount
    tax = money(taxable * Decimal(tax_rate))
    return {
        "nightly_rate": money(price_per_night),
        "nights": nights,
        "rooms": rooms,
        "subtotal": money(subtotal),
        "discount": discount,
        "taxes": tax,
        "total": money(taxable + tax),
    }
