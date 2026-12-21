import { ArrowLeftRight, Plus, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { useBooking } from "../context/BookingContext";
import { addDays, today } from "../lib/format";
import type { Cabin, TripType } from "../lib/types";
import { AirportInput } from "./AirportInput";
import { btnPrimary, card, Field, inputCls } from "./ui";

export interface FlightQuery {
  origin?: string;
  destination?: string;
  departure_date?: string;
  return_date?: string;
  trip_type?: TripType;
  passengers?: number;
  cabin_class?: Cabin;
}

interface Leg {
  origin: string;
  destination: string;
  date: string;
}

export const encodeLegs = (legs: Leg[]) => legs.map((l) => `${l.origin}|${l.destination}|${l.date}`).join(",");
export const decodeLegs = (s: string | null): Leg[] =>
  (s ?? "")
    .split(",")
    .filter(Boolean)
    .map((p) => {
      const [origin, destination, date] = p.split("|");
      return { origin, destination, date };
    });

export default function FlightSearchForm({ initial = {}, initialLegs }: { initial?: FlightQuery; initialLegs?: Leg[] }) {
  const nav = useNavigate();
  const { update, reset } = useBooking();
  const [tripType, setTripType] = useState<TripType>(initial.trip_type ?? "ONE_WAY");
  const [origin, setOrigin] = useState(initial.origin ?? "KTM");
  const [destination, setDestination] = useState(initial.destination ?? "DEL");
  const [departure, setDeparture] = useState(initial.departure_date ?? addDays(today(), 7));
  const [ret, setRet] = useState(initial.return_date ?? addDays(today(), 12));
  const [passengers, setPassengers] = useState(initial.passengers ?? 1);
  const [cabin, setCabin] = useState<Cabin>(initial.cabin_class ?? "ECONOMY");
  const [legs, setLegs] = useState<Leg[]>(
    initialLegs?.length
      ? initialLegs
      : [
          { origin: "KTM", destination: "DEL", date: addDays(today(), 7) },
          { origin: "DEL", destination: "DXB", date: addDays(today(), 10) },
        ],
  );
  const [error, setError] = useState<string | null>(null);

  const setLeg = (i: number, patch: Partial<Leg>) => setLegs((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)));

  function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    reset();
    update({ tripType, cabin, passengers });
    if (tripType === "MULTI_CITY") {
      if (legs.some((l) => l.origin.length !== 3 || l.destination.length !== 3 || l.origin === l.destination)) {
        return setError("Each leg needs two different 3-letter airport codes.");
      }
      const q = new URLSearchParams({ legs: encodeLegs(legs), passengers: String(passengers), cabin_class: cabin });
      return nav(`/flights/multi?${q}`);
    }
    if (origin.length !== 3 || destination.length !== 3) return setError("Enter 3-letter IATA airport codes.");
    if (origin === destination) return setError("Origin and destination must be different.");
    if (tripType === "ROUND_TRIP" && ret < departure) return setError("Return date must be on or after the departure date.");
    const q = new URLSearchParams({
      origin,
      destination,
      departure_date: departure,
      trip_type: tripType,
      passengers: String(passengers),
      cabin_class: cabin,
    });
    if (tripType === "ROUND_TRIP") q.set("return_date", ret);
    nav(`/flights?${q}`);
  }

  return (
    <form onSubmit={submit} className={`${card} space-y-4 p-4 sm:p-5`} aria-label="Flight search">
      <div className="flex flex-wrap gap-2" role="tablist">
        {(["ONE_WAY", "ROUND_TRIP", "MULTI_CITY"] as TripType[]).map((t) => (
          <button
            type="button"
            key={t}
            role="tab"
            aria-selected={tripType === t}
            onClick={() => setTripType(t)}
            className={`rounded-full px-4 py-1.5 text-sm font-semibold ${tripType === t ? "bg-sky-700 text-white" : "bg-slate-100 text-slate-600 hover:bg-slate-200"}`}
          >
            {t === "ONE_WAY" ? "One way" : t === "ROUND_TRIP" ? "Round trip" : "Multi-city"}
          </button>
        ))}
      </div>

      {tripType !== "MULTI_CITY" ? (
        <div className="grid items-end gap-3 md:grid-cols-[1fr_auto_1fr_1fr_1fr]">
          <AirportInput id="origin" label="From" value={origin} onChange={setOrigin} />
          <button
            type="button"
            aria-label="Swap airports"
            onClick={() => {
              setOrigin(destination);
              setDestination(origin);
            }}
            className="mb-5 hidden rounded-full border border-slate-300 p-2 text-slate-500 hover:bg-slate-50 md:block"
          >
            <ArrowLeftRight className="h-4 w-4" />
          </button>
          <AirportInput id="destination" label="To" value={destination} onChange={setDestination} />
          <Field label="Departure">
            <input type="date" required min={today()} value={departure} onChange={(e) => setDeparture(e.target.value)} className={inputCls} />
          </Field>
          {tripType === "ROUND_TRIP" && (
            <Field label="Return">
              <input type="date" required min={departure} value={ret} onChange={(e) => setRet(e.target.value)} className={inputCls} />
            </Field>
          )}
        </div>
      ) : (
        <div className="space-y-3">
          {legs.map((l, i) => (
            <div key={i} className="grid items-end gap-3 sm:grid-cols-[1fr_1fr_1fr_auto]">
              <AirportInput id={`leg-o-${i}`} label={`Leg ${i + 1} from`} value={l.origin} onChange={(v) => setLeg(i, { origin: v })} />
              <AirportInput id={`leg-d-${i}`} label="To" value={l.destination} onChange={(v) => setLeg(i, { destination: v })} />
              <Field label="Date">
                <input type="date" required min={i ? legs[i - 1].date : today()} value={l.date} onChange={(e) => setLeg(i, { date: e.target.value })} className={inputCls} />
              </Field>
              <button
                type="button"
                disabled={legs.length <= 2}
                onClick={() => setLegs((ls) => ls.filter((_, j) => j !== i))}
                aria-label={`Remove leg ${i + 1}`}
                className="mb-5 rounded-lg p-2 text-slate-500 hover:bg-slate-100 disabled:opacity-30"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          ))}
          {legs.length < 5 && (
            <button
              type="button"
              onClick={() => setLegs((ls) => [...ls, { origin: ls[ls.length - 1].destination, destination: "", date: ls[ls.length - 1].date }])}
              className="inline-flex items-center gap-1 text-sm font-semibold text-sky-700 hover:underline"
            >
              <Plus className="h-4 w-4" /> Add another flight
            </button>
          )}
        </div>
      )}

      <div className="flex flex-wrap items-end gap-3">
        <Field label="Passengers">
          <select value={passengers} onChange={(e) => setPassengers(Number(e.target.value))} className={inputCls}>
            {Array.from({ length: 9 }, (_, i) => i + 1).map((n) => (
              <option key={n} value={n}>
                {n} {n === 1 ? "traveller" : "travellers"}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Cabin">
          <select value={cabin} onChange={(e) => setCabin(e.target.value as Cabin)} className={inputCls}>
            <option value="ECONOMY">Economy</option>
            <option value="PREMIUM_ECONOMY">Premium economy</option>
            <option value="BUSINESS">Business</option>
          </select>
        </Field>
        <button className={`${btnPrimary} ml-auto px-8 py-2.5`}>Search flights</button>
      </div>
      {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
    </form>
  );
}
