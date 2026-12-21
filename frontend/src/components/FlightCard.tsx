import { Clock, Plane } from "lucide-react";
import { clock, duration, localDate, money, tzAbbrev, cabinLabel } from "../lib/format";
import type { Itinerary } from "../lib/types";
import { btnPrimary, card, StatusBadge } from "./ui";

export default function FlightCard({
  it,
  passengers,
  onSelect,
  selected,
  actionLabel = "Select",
}: {
  it: Itinerary;
  passengers: number;
  onSelect: () => void;
  selected?: boolean;
  actionLabel?: string;
}) {
  const first = it.segments[0];
  const last = it.segments[it.segments.length - 1];
  return (
    <article className={`${card} p-4 ${selected ? "ring-2 ring-sky-600" : ""}`}>
      <div className="flex flex-wrap items-center gap-4">
        <div className="min-w-0 flex-1 space-y-3">
          <div className="flex items-center gap-4">
            <div className="text-center">
              <p className="text-xl font-bold">{clock(first.estimated_departure_local)}</p>
              <p className="text-xs font-semibold text-slate-600">{first.origin.code}</p>
              <p className="text-[11px] text-slate-400">{tzAbbrev(first.departure_time, first.origin.timezone)}</p>
            </div>
            <div className="flex-1 text-center text-xs text-slate-500">
              <div className="relative flex items-center">
                <span className="h-px flex-1 bg-slate-300" />
                <Plane className="mx-1 h-4 w-4 rotate-45 text-sky-700" />
                <span className="h-px flex-1 bg-slate-300" />
              </div>
              <p className="mt-1 flex items-center justify-center gap-1">
                <Clock className="h-3 w-3" /> {duration(it.duration_minutes)} ·{" "}
                {it.stops === 0 ? "Non-stop" : `${it.stops} stop${it.stops > 1 ? "s" : ""}`}
              </p>
              {it.layovers.map((l) => (
                <p key={l.airport_code} className="text-amber-700">
                  {duration(l.minutes)} layover in {l.city} ({l.airport_code})
                </p>
              ))}
            </div>
            <div className="text-center">
              <p className="text-xl font-bold">{clock(last.estimated_arrival_local)}</p>
              <p className="text-xs font-semibold text-slate-600">{last.destination.code}</p>
              <p className="text-[11px] text-slate-400">{localDate(last.arrival_local)}</p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
            <span>{localDate(first.departure_local)}</span>
            {it.segments.map((s) => (
              <span key={s.id} className="flex items-center gap-1">
                <span className="font-semibold text-slate-700">{s.airline.name}</span> {s.flight_number} · {s.aircraft}
                {s.status !== "ON_TIME" && <StatusBadge status={s.status} delay={s.delay_minutes} />}
              </span>
            ))}
          </div>
        </div>
        <div className="w-full border-t pt-3 text-right sm:w-auto sm:border-l sm:border-t-0 sm:pl-4 sm:pt-0">
          <p className="text-2xl font-extrabold text-slate-900">{money(it.price_per_passenger, it.currency)}</p>
          <p className="text-xs text-slate-500">per traveller · {cabinLabel(it.cabin_class)} · taxes incl.</p>
          {passengers > 1 && <p className="text-xs font-medium text-slate-700">{money(it.total_price, it.currency)} for {passengers}</p>}
          {it.seats_left <= 9 && <p className="text-xs font-semibold text-rose-600">Only {it.seats_left} seats left</p>}
          <button onClick={onSelect} className={`${btnPrimary} mt-2 w-full sm:w-auto`}>
            {selected ? "Selected" : actionLabel}
          </button>
        </div>
      </div>
    </article>
  );
}
