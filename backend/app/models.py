import enum
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base, UTCDateTime, utcnow


class Role(str, enum.Enum):
    TRAVELER = "TRAVELER"
    ADMIN = "ADMIN"


class CabinClass(str, enum.Enum):
    ECONOMY = "ECONOMY"
    PREMIUM_ECONOMY = "PREMIUM_ECONOMY"
    BUSINESS = "BUSINESS"


class FlightStatus(str, enum.Enum):
    ON_TIME = "ON_TIME"
    DELAYED = "DELAYED"
    BOARDING = "BOARDING"
    GATE_CHANGED = "GATE_CHANGED"
    CANCELLED = "CANCELLED"


class BookingStatus(str, enum.Enum):
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"


class CheckoutStatus(str, enum.Enum):
    HELD = "HELD"
    COMPLETED = "COMPLETED"
    EXPIRED = "EXPIRED"
    RELEASED = "RELEASED"


class PaymentStatus(str, enum.Enum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    PARTIALLY_REFUNDED = "PARTIALLY_REFUNDED"
    REFUNDED = "REFUNDED"


def new_uuid() -> str:
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default=Role.TRAVELER.value)
    full_name: Mapped[str] = mapped_column(String(150))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    profiles: Mapped[list["TravelerProfile"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class TravelerProfile(Base):
    """Traveler Vault entry. A user may keep several (self, family, colleagues)."""

    __tablename__ = "traveler_profiles"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    full_name: Mapped[str] = mapped_column(String(150))
    passport_no: Mapped[str | None] = mapped_column(String(30))
    dob: Mapped[date | None] = mapped_column(Date)
    nationality: Mapped[str | None] = mapped_column(String(60))
    frequent_flyer_no: Mapped[str | None] = mapped_column(String(40))
    preferences_json: Mapped[dict] = mapped_column(JSON, default=dict)  # {"meal": "VEG", "seat": "AISLE"}
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)

    user: Mapped[User] = relationship(back_populates="profiles")


class Airport(Base):
    __tablename__ = "airports"

    code: Mapped[str] = mapped_column(String(3), primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    city: Mapped[str] = mapped_column(String(100), index=True)
    country: Mapped[str] = mapped_column(String(100))
    timezone: Mapped[str] = mapped_column(String(60))


class Airline(Base):
    __tablename__ = "airlines"

    code: Mapped[str] = mapped_column(String(3), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    country: Mapped[str] = mapped_column(String(100))


class Flight(Base):
    __tablename__ = "flights"
    __table_args__ = (Index("ix_flights_route_dep", "origin_code", "dest_code", "departure_time"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    flight_number: Mapped[str] = mapped_column(String(10), index=True)
    airline_code: Mapped[str] = mapped_column(ForeignKey("airlines.code"), index=True)
    origin_code: Mapped[str] = mapped_column(ForeignKey("airports.code"))
    dest_code: Mapped[str] = mapped_column(ForeignKey("airports.code"))
    departure_time: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    arrival_time: Mapped[datetime] = mapped_column(UTCDateTime)
    base_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))  # USD, economy fare
    status: Mapped[str] = mapped_column(String(20), default=FlightStatus.ON_TIME.value)
    gate: Mapped[str | None] = mapped_column(String(10))
    delay_minutes: Mapped[int] = mapped_column(Integer, default=0)
    aircraft: Mapped[str] = mapped_column(String(40), default="Airbus A320")
    layout: Mapped[str] = mapped_column(String(20), default="NARROWBODY")
    status_updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    airline: Mapped[Airline] = relationship(lazy="joined")
    origin: Mapped[Airport] = relationship(foreign_keys=[origin_code], lazy="joined")
    destination: Mapped[Airport] = relationship(foreign_keys=[dest_code], lazy="joined")


class FlightSeat(Base):
    __tablename__ = "flight_seats"
    __table_args__ = (
        UniqueConstraint("flight_id", "seat_number", name="uq_flight_seat"),
        Index("ix_seats_flight_cabin", "flight_id", "cabin_class"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    flight_id: Mapped[int] = mapped_column(ForeignKey("flights.id", ondelete="CASCADE"))
    seat_number: Mapped[str] = mapped_column(String(5))
    cabin_class: Mapped[str] = mapped_column(String(20))
    price_modifier: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)
    is_extra_legroom: Mapped[bool] = mapped_column(Boolean, default=False)
    is_booked: Mapped[bool] = mapped_column(Boolean, default=False)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    locked_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class Hotel(Base):
    __tablename__ = "hotels"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    city: Mapped[str] = mapped_column(String(100), index=True)
    country: Mapped[str] = mapped_column(String(100), default="")
    address: Mapped[str] = mapped_column(String(255))
    star_rating: Mapped[int] = mapped_column(Integer, default=3)
    amenities_json: Mapped[list] = mapped_column(JSON, default=list)
    timezone: Mapped[str] = mapped_column(String(60), default="UTC")
    description: Mapped[str] = mapped_column(Text, default="")
    image_url: Mapped[str | None] = mapped_column(String(500))
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(4, 3), default=Decimal("0.13"))
    free_cancellation_hours: Mapped[int] = mapped_column(Integer, default=48)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    rooms: Mapped[list["HotelRoom"]] = relationship(back_populates="hotel", cascade="all, delete-orphan", lazy="selectin")


class HotelRoom(Base):
    __tablename__ = "hotel_rooms"

    id: Mapped[int] = mapped_column(primary_key=True)
    hotel_id: Mapped[int] = mapped_column(ForeignKey("hotels.id", ondelete="CASCADE"), index=True)
    room_type: Mapped[str] = mapped_column(String(80))
    price_per_night: Mapped[Decimal] = mapped_column(Numeric(12, 2))  # USD
    total_inventory: Mapped[int] = mapped_column(Integer, default=5)
    max_guests: Mapped[int] = mapped_column(Integer, default=2)
    bed_type: Mapped[str] = mapped_column(String(40), default="Queen")
    description: Mapped[str] = mapped_column(String(300), default="")

    hotel: Mapped[Hotel] = relationship(back_populates="rooms")


class Trip(Base):
    __tablename__ = "trips"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(150))
    share_token: Mapped[str] = mapped_column(String(36), unique=True, index=True, default=new_uuid)
    is_shared: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    flight_bookings: Mapped[list["FlightBooking"]] = relationship(back_populates="trip", lazy="selectin")
    hotel_bookings: Mapped[list["HotelBooking"]] = relationship(back_populates="trip", lazy="selectin")


class CheckoutSession(Base):
    """A temporary hold (seats + rooms) created when the user enters checkout."""

    __tablename__ = "checkout_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default=CheckoutStatus.HELD.value, index=True)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict)
    result_json: Mapped[dict | None] = mapped_column(JSON)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), unique=True)
    trip_id: Mapped[int | None] = mapped_column(ForeignKey("trips.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class RoomHold(Base):
    __tablename__ = "room_holds"
    __table_args__ = (Index("ix_room_holds_room_dates", "room_id", "check_in", "check_out"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("checkout_sessions.id", ondelete="CASCADE"), index=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("hotel_rooms.id", ondelete="CASCADE"))
    check_in: Mapped[date] = mapped_column(Date)
    check_out: Mapped[date] = mapped_column(Date)
    rooms_count: Mapped[int] = mapped_column(Integer, default=1)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)


class FlightBooking(Base):
    __tablename__ = "flight_bookings"

    id: Mapped[int] = mapped_column(primary_key=True)
    trip_id: Mapped[int] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    pnr: Mapped[str] = mapped_column(String(6), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default=BookingStatus.CONFIRMED.value)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    refund_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    checkout_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    trip: Mapped[Trip] = relationship(back_populates="flight_bookings")
    passengers: Mapped[list["FlightBookingPassenger"]] = relationship(
        back_populates="booking", cascade="all, delete-orphan", lazy="selectin", order_by="FlightBookingPassenger.id"
    )


class FlightBookingPassenger(Base):
    """One row per passenger per flight segment (each carries its own seat and e-ticket number)."""

    __tablename__ = "flight_booking_passengers"

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("flight_bookings.id", ondelete="CASCADE"), index=True)
    flight_id: Mapped[int] = mapped_column(ForeignKey("flights.id"), index=True)
    full_name: Mapped[str] = mapped_column(String(150))
    passport_no: Mapped[str | None] = mapped_column(String(30))
    dob: Mapped[date | None] = mapped_column(Date)
    nationality: Mapped[str | None] = mapped_column(String(60))
    frequent_flyer_no: Mapped[str | None] = mapped_column(String(40))
    seat_id: Mapped[int] = mapped_column(ForeignKey("flight_seats.id"))
    ticket_number: Mapped[str] = mapped_column(String(20), unique=True)

    booking: Mapped[FlightBooking] = relationship(back_populates="passengers")
    flight: Mapped[Flight] = relationship(lazy="joined")
    seat: Mapped[FlightSeat] = relationship(lazy="joined")


class HotelBooking(Base):
    __tablename__ = "hotel_bookings"
    __table_args__ = (Index("ix_hotel_bookings_room_dates", "room_id", "check_in", "check_out"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    trip_id: Mapped[int] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    hotel_id: Mapped[int] = mapped_column(ForeignKey("hotels.id"))
    room_id: Mapped[int] = mapped_column(ForeignKey("hotel_rooms.id"))
    check_in: Mapped[date] = mapped_column(Date)
    check_out: Mapped[date] = mapped_column(Date)
    rooms_count: Mapped[int] = mapped_column(Integer, default=1)
    guests: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default=BookingStatus.CONFIRMED.value)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    confirmation_code: Mapped[str] = mapped_column(String(10), unique=True)
    guest_name: Mapped[str] = mapped_column(String(150), default="")
    refund_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    checkout_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    trip: Mapped[Trip] = relationship(back_populates="hotel_bookings")
    hotel: Mapped[Hotel] = relationship(lazy="joined")
    room: Mapped[HotelRoom] = relationship(lazy="joined")


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_type: Mapped[str] = mapped_column(String(20))  # FLIGHT | HOTEL | CHECKOUT (failed attempts)
    booking_id: Mapped[int | None] = mapped_column(Integer, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(25))
    transaction_ref: Mapped[str] = mapped_column(String(40))
    method: Mapped[str] = mapped_column(String(40), default="CARD")
    refunded_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    failure_reason: Mapped[str | None] = mapped_column(String(200))
    checkout_id: Mapped[str | None] = mapped_column(String(36), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    trip_id: Mapped[int | None] = mapped_column(ForeignKey("trips.id", ondelete="SET NULL"))
    flight_id: Mapped[int | None] = mapped_column(ForeignKey("flights.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(30), default="FLIGHT_STATUS")
    title: Mapped[str] = mapped_column(String(150))
    message: Mapped[str] = mapped_column(String(400))
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class FlightStatusEvent(Base):
    __tablename__ = "flight_status_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    flight_id: Mapped[int] = mapped_column(ForeignKey("flights.id", ondelete="CASCADE"), index=True)
    old_status: Mapped[str] = mapped_column(String(20))
    new_status: Mapped[str] = mapped_column(String(20))
    delay_minutes: Mapped[int] = mapped_column(Integer, default=0)
    gate: Mapped[str | None] = mapped_column(String(10))
    source: Mapped[str] = mapped_column(String(20), default="SIMULATOR")  # SIMULATOR | ADMIN
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class TrekDestination(Base):
    """Himalayan trekking destinations, with the gateway airport / hotel city to plan travel around them."""

    __tablename__ = "trek_destinations"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(150))
    region: Mapped[str] = mapped_column(String(80))
    category: Mapped[str] = mapped_column(String(40), default="Trek")
    duration_days: Mapped[int] = mapped_column(Integer)
    difficulty: Mapped[str] = mapped_column(String(30))
    max_altitude_m: Mapped[int] = mapped_column(Integer)
    from_price_usd: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    gateway_airport: Mapped[str] = mapped_column(String(3))
    hotel_city: Mapped[str] = mapped_column(String(100))
    best_season: Mapped[str] = mapped_column(String(80))
    summary: Mapped[str] = mapped_column(Text)
    highlights_json: Mapped[list] = mapped_column(JSON, default=list)
