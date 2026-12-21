from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

Currency = Literal["USD", "NPR", "EUR"]
CabinLiteral = Literal["ECONOMY", "PREMIUM_ECONOMY", "BUSINESS"]
TripType = Literal["ONE_WAY", "ROUND_TRIP", "MULTI_CITY"]
FlightStatusLiteral = Literal["ON_TIME", "DELAYED", "BOARDING", "GATE_CHANGED", "CANCELLED"]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---- auth ----------------------------------------------------------------
class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=2, max_length=150)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class RefreshIn(BaseModel):
    refresh_token: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class UserOut(ORM):
    id: int
    email: EmailStr
    role: str
    full_name: str
    created_at: datetime


# ---- traveler vault -------------------------------------------------------
class TravelerIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    passport_no: str | None = Field(default=None, max_length=30)
    dob: date | None = None
    nationality: str | None = Field(default=None, max_length=60)
    frequent_flyer_no: str | None = Field(default=None, max_length=40)
    preferences_json: dict = Field(default_factory=dict)  # {"meal": "VEGETARIAN", "seat": "WINDOW"}
    is_primary: bool = False

    @field_validator("dob")
    @classmethod
    def dob_in_past(cls, v: date | None) -> date | None:
        if v and v >= date.today():
            raise ValueError("Date of birth must be in the past")
        return v


class TravelerOut(TravelerIn, ORM):
    id: int


# ---- reference data -------------------------------------------------------
class AirportIn(BaseModel):
    code: str = Field(min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    name: str
    city: str
    country: str
    timezone: str

    @field_validator("timezone")
    @classmethod
    def valid_tz(cls, v: str) -> str:
        from zoneinfo import ZoneInfo

        try:
            ZoneInfo(v)
        except Exception as exc:  # noqa: BLE001
            raise ValueError("Unknown IANA timezone") from exc
        return v


class AirportOut(AirportIn, ORM):
    pass


class AirlineIn(BaseModel):
    code: str = Field(min_length=2, max_length=3)
    name: str
    country: str


class AirlineOut(AirlineIn, ORM):
    pass


class FlightIn(BaseModel):
    flight_number: str = Field(min_length=2, max_length=10)
    airline_code: str
    origin_code: str = Field(min_length=3, max_length=3)
    dest_code: str = Field(min_length=3, max_length=3)
    departure_time: datetime
    arrival_time: datetime
    base_price: Decimal = Field(gt=0)
    gate: str | None = None
    aircraft: str = "Airbus A320"
    layout: Literal["NARROWBODY", "WIDEBODY", "TURBOPROP"] = "NARROWBODY"

    @model_validator(mode="after")
    def check(self):
        if self.origin_code.upper() == self.dest_code.upper():
            raise ValueError("Origin and destination must differ")
        if self.arrival_time <= self.departure_time:
            raise ValueError("Arrival must be after departure")
        if self.departure_time.tzinfo is None or self.arrival_time.tzinfo is None:
            raise ValueError("Times must include a UTC offset (e.g. 2026-01-01T10:00:00Z)")
        return self


class FlightUpdate(BaseModel):
    flight_number: str | None = None
    airline_code: str | None = None
    departure_time: datetime | None = None
    arrival_time: datetime | None = None
    base_price: Decimal | None = Field(default=None, gt=0)
    gate: str | None = None
    aircraft: str | None = None


class HotelRoomIn(BaseModel):
    room_type: str
    price_per_night: Decimal = Field(gt=0)
    total_inventory: int = Field(ge=1, le=1000)
    max_guests: int = Field(ge=1, le=12)
    bed_type: str = "Queen"
    description: str = ""


class HotelRoomOut(HotelRoomIn, ORM):
    id: int
    hotel_id: int


class HotelIn(BaseModel):
    name: str
    city: str
    country: str = ""
    address: str
    star_rating: int = Field(ge=1, le=5)
    amenities_json: list[str] = Field(default_factory=list)
    timezone: str = "UTC"
    description: str = ""
    image_url: str | None = None
    tax_rate: Decimal = Field(default=Decimal("0.13"), ge=0, le=1)
    free_cancellation_hours: int = Field(default=48, ge=0)
    is_active: bool = True


class HotelOut(HotelIn, ORM):
    id: int
    rooms: list[HotelRoomOut] = []


# ---- checkout -------------------------------------------------------------
class PassengerIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    passport_no: str | None = Field(default=None, max_length=30)
    dob: date | None = None
    nationality: str | None = None
    frequent_flyer_no: str | None = None


class SegmentSeatsIn(BaseModel):
    flight_id: int
    seat_ids: list[int] = Field(min_length=1)  # one seat per passenger, same order as passengers


class HotelHoldIn(BaseModel):
    room_id: int
    check_in: date
    check_out: date
    rooms_count: int = Field(default=1, ge=1, le=10)
    guests: int = Field(default=1, ge=1, le=40)
    guest_name: str | None = None

    @model_validator(mode="after")
    def dates(self):
        if self.check_out <= self.check_in:
            raise ValueError("Check-out must be after check-in")
        if self.check_in < date.today():
            raise ValueError("Check-in cannot be in the past")
        if (self.check_out - self.check_in).days > 60:
            raise ValueError("Maximum stay is 60 nights")
        return self


class HoldIn(BaseModel):
    currency: Currency = "USD"
    passengers: list[PassengerIn] = Field(default_factory=list, max_length=9)
    segments: list[SegmentSeatsIn] = Field(default_factory=list)
    hotel: HotelHoldIn | None = None
    trip_id: int | None = None  # attach to an existing trip
    pnr: str | None = None  # ... or attach a hotel to the trip of an existing PNR
    trip_title: str | None = None

    @model_validator(mode="after")
    def non_empty(self):
        if not self.segments and not self.hotel:
            raise ValueError("Select at least one flight or one hotel room")
        if self.segments and not self.passengers:
            raise ValueError("Passenger details are required for flights")
        for seg in self.segments:
            if len(seg.seat_ids) != len(self.passengers):
                raise ValueError("Each flight needs exactly one seat per passenger")
        return self


class PaymentIn(BaseModel):
    idempotency_key: str = Field(min_length=8, max_length=100)
    method: Literal["CARD", "WALLET"] = "CARD"
    card_number: str | None = None
    card_expiry: str | None = Field(default=None, pattern=r"^(0[1-9]|1[0-2])/\d{2}$")
    card_cvc: str | None = Field(default=None, pattern=r"^\d{3,4}$")
    card_holder: str | None = None
    wallet_provider: Literal["ESEWA", "KHALTI", "PAYPAL", "APPLE_PAY"] | None = None
    wallet_id: str | None = None

    @model_validator(mode="after")
    def method_fields(self):
        if self.method == "CARD":
            digits = (self.card_number or "").replace(" ", "")
            if not (digits.isdigit() and 12 <= len(digits) <= 19):
                raise ValueError("A valid card number is required")
            if not self.card_expiry or not self.card_cvc:
                raise ValueError("Card expiry and CVC are required")
        else:
            if not self.wallet_provider or not self.wallet_id:
                raise ValueError("Wallet provider and wallet id are required")
        return self


class SeatChangeIn(BaseModel):
    passenger_row_id: int
    seat_id: int


# ---- admin ----------------------------------------------------------------
class FlightStatusIn(BaseModel):
    status: FlightStatusLiteral
    delay_minutes: int | None = Field(default=None, ge=0, le=1440)
    gate: str | None = Field(default=None, max_length=10)


class TripCreateIn(BaseModel):
    title: str = Field(min_length=2, max_length=150)


class TripUpdateIn(BaseModel):
    title: str = Field(min_length=2, max_length=150)


class ShareIn(BaseModel):
    enabled: bool = True
    regenerate: bool = False
