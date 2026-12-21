import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import type { Cabin, Currency, Hotel, Itinerary, PassengerInput, RoomOffer, TripType } from "../lib/types";

export interface HotelSelection {
  hotel: Hotel;
  room: RoomOffer;
  check_in: string;
  check_out: string;
  rooms: number;
  guests: number;
}

export interface Draft {
  tripType: TripType;
  cabin: Cabin;
  passengers: number;
  legs: Itinerary[];
  hotel: HotelSelection | null;
  tripId: number | null;
  passengerInfo: PassengerInput[];
  /** seats[segmentIndex][passengerIndex] across all legs' segments flattened in order */
  seats: (number | null)[][];
}

const EMPTY: Draft = { tripType: "ONE_WAY", cabin: "ECONOMY", passengers: 1, legs: [], hotel: null, tripId: null, passengerInfo: [], seats: [] };
const DRAFT_KEY = "skystay.draft";

interface BookingState {
  draft: Draft;
  update: (patch: Partial<Draft>) => void;
  reset: () => void;
  currency: Currency;
  setCurrency: (c: Currency) => void;
}

const Ctx = createContext<BookingState | null>(null);

export function BookingProvider({ children }: { children: ReactNode }) {
  const [draft, setDraft] = useState<Draft>(() => {
    try {
      return { ...EMPTY, ...JSON.parse(sessionStorage.getItem(DRAFT_KEY) ?? "{}") };
    } catch {
      return EMPTY;
    }
  });
  const [currency, setCurrencyState] = useState<Currency>(() => (localStorage.getItem("skystay.currency") as Currency) || "USD");

  useEffect(() => {
    sessionStorage.setItem(DRAFT_KEY, JSON.stringify(draft));
  }, [draft]);

  const update = useCallback((patch: Partial<Draft>) => setDraft((d) => ({ ...d, ...patch })), []);
  const reset = useCallback(() => setDraft(EMPTY), []);
  const setCurrency = useCallback((c: Currency) => {
    localStorage.setItem("skystay.currency", c);
    setCurrencyState(c);
  }, []);

  const value = useMemo(() => ({ draft, update, reset, currency, setCurrency }), [draft, update, reset, currency, setCurrency]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useBooking(): BookingState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useBooking outside BookingProvider");
  return v;
}
