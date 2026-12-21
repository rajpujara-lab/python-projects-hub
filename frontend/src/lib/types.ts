export type Currency = "USD" | "NPR" | "EUR";
export type Cabin = "ECONOMY" | "PREMIUM_ECONOMY" | "BUSINESS";
export type TripType = "ONE_WAY" | "ROUND_TRIP" | "MULTI_CITY";
export type FlightStatus = "ON_TIME" | "DELAYED" | "BOARDING" | "GATE_CHANGED" | "CANCELLED";

export interface User {
  id: number;
  email: string;
  full_name: string;
  role: "TRAVELER" | "ADMIN";
}

export interface Traveler {
  id: number;
  full_name: string;
  passport_no: string | null;
  dob: string | null;
  nationality: string | null;
  frequent_flyer_no: string | null;
  preferences_json: { meal?: string; seat?: string };
  is_primary: boolean;
}

export interface Airport {
  code: string;
  name: string;
  city: string;
  country: string;
  timezone: string;
}
export interface Airline {
  code: string;
  name: string;
  country: string;
}

export interface Flight {
  id: number;
  flight_number: string;
  airline: { code: string; name: string };
  origin: Airport;
  destination: Airport;
  departure_time: string;
  arrival_time: string;
  departure_local: string;
  arrival_local: string;
  estimated_departure_local: string;
  estimated_arrival_local: string;
  duration_minutes: number;
  base_price: number;
  status: FlightStatus;
  gate: string | null;
  delay_minutes: number;
  aircraft: string;
  layout: string;
  seats_available?: number;
  seats_total?: number;
}

export interface Itinerary {
  id: string;
  segments: Flight[];
  stops: number;
  layovers: { airport_code: string; city: string; minutes: number }[];
  duration_minutes: number;
  departure_time: string;
  arrival_time: string;
  cabin_class: Cabin;
  currency: Currency;
  price_per_passenger: number;
  total_price: number;
  seats_left: number;
}

export interface SearchResponse {
  trip_type: TripType;
  outbound: Itinerary[];
  return: Itinerary[] | null;
}

export interface SeatInfo {
  id: number;
  seat_number: string;
  column: string;
  cabin_class: Cabin;
  status: "AVAILABLE" | "OCCUPIED" | "HELD" | "MINE";
  is_extra_legroom: boolean;
  price_modifier: number;
}
export interface SeatMapData {
  flight_id: number;
  layout: string;
  cabin_layouts: Record<string, string[][]>;
  rows: { row: number; cabin_class: Cabin; seats: SeatInfo[] }[];
  flight: Flight;
}

export interface RoomOffer {
  id: number;
  hotel_id: number;
  room_type: string;
  price_per_night: number;
  max_guests: number;
  bed_type: string;
  description: string;
  total_inventory: number;
  available?: number;
  fits_party?: boolean;
  quote?: {
    currency: Currency;
    nightly_rate: number;
    nights: number;
    rooms: number;
    subtotal: number;
    discount: number;
    taxes: number;
    total: number;
  };
}

export interface Hotel {
  id: number;
  name: string;
  city: string;
  country: string;
  address: string;
  star_rating: number;
  amenities: string[];
  timezone: string;
  description: string;
  image_url: string | null;
  tax_rate: number;
  free_cancellation_hours: number;
  cancellation_policy: string;
  rooms: RoomOffer[];
  from_price_per_night?: number;
  from_total?: number;
  currency?: Currency;
  is_active?: boolean;
}

export interface HotelSearchResponse {
  check_in: string;
  check_out: string;
  nights: number;
  results: Hotel[];
}

export interface PassengerInput {
  full_name: string;
  passport_no: string;
  dob: string;
  nationality: string;
  frequent_flyer_no: string;
}

export interface CheckoutSession {
  id: string;
  status: "HELD" | "COMPLETED" | "EXPIRED" | "RELEASED";
  currency: Currency;
  total_amount: number;
  expires_at: string;
  seconds_remaining: number;
  passengers: PassengerInput[];
  segments: {
    flight: Flight;
    seats: { seat_id: number; seat_number: string; cabin_class: Cabin; passenger: string; fare: number; is_extra_legroom: boolean }[];
  }[];
  hotel: null | {
    hotel: Hotel;
    room: { id: number; room_type: string; bed_type: string };
    check_in: string;
    check_out: string;
    rooms_count: number;
    guests: number;
  };
  pricing: {
    currency: Currency;
    flight_fares: number;
    flight_taxes: number;
    flights_total: number;
    hotel: null | { nightly_rate: number; nights: number; rooms: number; subtotal: number; discount: number; taxes: number };
    hotel_total: number;
    total: number;
  };
  trip_id: number | null;
  result: null | { trip_id: number; pnr?: string; confirmation_code?: string };
}

export interface TimelineEvent {
  kind: "FLIGHT_DEPARTURE" | "FLIGHT_ARRIVAL" | "LAYOVER" | "HOTEL_CHECK_IN" | "HOTEL_CHECK_OUT";
  at_utc: string;
  local_time: string;
  scheduled_local?: string;
  timezone: string;
  title: string;
  subtitle: string;
  booking_status: "CONFIRMED" | "CANCELLED";
  flight_status?: FlightStatus;
  flight_id?: number;
  gate?: string | null;
  delay_minutes?: number;
  minutes?: number;
  pnr?: string | null;
}

export interface BookedPassenger {
  row_id?: number;
  full_name?: string;
  seat_id?: number;
  seat_number: string;
  cabin_class: Cabin;
  ticket_number?: string;
}
export interface FlightBooking {
  id: number;
  trip_id: number;
  pnr?: string;
  status: "CONFIRMED" | "CANCELLED";
  total_amount?: number;
  currency: Currency;
  refund_amount?: number;
  segments: { flight: Flight; passengers: BookedPassenger[] }[];
}
export interface HotelBooking {
  id: number;
  trip_id: number;
  confirmation_code?: string;
  status: "CONFIRMED" | "CANCELLED";
  hotel: Hotel;
  room: { id: number; room_type: string; bed_type: string };
  check_in: string;
  check_out: string;
  nights: number;
  rooms_count: number;
  guests: number;
  guest_name?: string;
  total_amount?: number;
  currency: Currency;
  refund_amount?: number;
}

export interface TripSummary {
  id: number | null;
  title: string;
  status: "UPCOMING" | "IN_PROGRESS" | "COMPLETED" | "CANCELLED" | "EMPTY";
  start: string | null;
  end: string | null;
  start_local: string | null;
  end_local: string | null;
  flight_count: number;
  hotel_count: number;
  is_shared: boolean;
  share_token?: string;
}
export interface TripDetail extends TripSummary {
  timeline: TimelineEvent[];
  flight_bookings: FlightBooking[];
  hotel_bookings: HotelBooking[];
  alerts: { flight_id: number; status: FlightStatus; message: string }[];
}

export interface Notification {
  id: number;
  trip_id: number | null;
  flight_id: number | null;
  kind: string;
  title: string;
  message: string;
  is_read: boolean;
  created_at: string;
}

export interface RefundQuote {
  refundable_percent: number;
  refund_amount: number;
  fee: number;
  currency: Currency;
  rule: string;
}

export interface Trek {
  id: number;
  slug: string;
  name: string;
  region: string;
  category: string;
  duration_days: number;
  difficulty: string;
  max_altitude_m: number;
  from_price_usd: number;
  gateway_airport: string;
  hotel_city: string;
  best_season: string;
  summary: string;
  highlights: string[];
}

export interface Metrics {
  currency: string;
  total_bookings: number;
  flight_bookings: number;
  hotel_bookings: number;
  cancelled_bookings: number;
  users: number;
  revenue: { flights: number; hotels: number; refunded: number; net: number };
  flight_occupancy_pct: number;
  hotel_occupancy_pct: number;
  hotel_occupancy: { hotel_id: number; name: string; city: string; occupancy_pct: number }[];
  bookings_by_day: { date: string; flights: number; hotels: number }[];
  flight_status_counts: Record<string, number>;
}
