import { SlidersHorizontal } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import FlightCard from "../components/FlightCard";
import FlightSearchForm, { decodeLegs, type FlightQuery } from "../components/FlightSearchForm";
import { btnPrimary, card, Empty, ErrorBox, inputCls, Spinner } from "../components/ui";
import { useBooking } from "../context/BookingContext";
import { api, qs } from "../lib/api";
import { localDate, money } from "../lib/format";
import type { Airline, Cabin, Itinerary, SearchResponse, TripType } from "../lib/types";

interface Filters {
  min_price: string;
  max_price: string;
  max_stops: string;
  airlines: string[];
  window: string;
  sort: string;
}

const WINDOWS: Record<string, [string, string] | null> = {
  any: null,
  night: ["00:00", "04:59"],
  morning: ["05:00", "11:59"],
  afternoon: ["12:00", "17:59"],
  evening: ["18:00", "23:59"],
};

const DEFAULT_FILTERS: Filters = { min_price: "", max_price: "", max_stops: "", airlines: [], window: "any", sort: "price" };

function FilterPanel({ f, setF, airlines, currency, showWindow }: { f: Filters; setF: (f: Filters) => void; airlines: Airline[]; currency: string; showWindow: boolean }) {
  const toggle = (code: string) => setF({ ...f, airlines: f.airlines.includes(code) ? f.airlines.filter((c) => c !== code) : [...f.airlines, code] });
  return (
    <aside className={`${card} space-y-5 p-4 text-sm`} aria-label="Filters">
      <h2 className="flex items-center gap-2 font-bold">
        <SlidersHorizontal className="h-4 w-4" /> Filters
      </h2>
      <label className="block">
        <span className="mb-1 block font-medium">Sort by</span>
        <select value={f.sort} onChange={(e) => setF({ ...f, sort: e.target.value })} className={inputCls}>
          <option value="price">Cheapest</option>
          <option value="duration">Fastest</option>
          <option value="departure">Earliest departure</option>
          <option value="arrival">Earliest arrival</option>
        </select>
      </label>
      <fieldset>
        <legend className="mb-1 font-medium">Price per traveller ({currency})</legend>
        <div className="flex gap-2">
          <input type="number" min={0} placeholder="Min" value={f.min_price} onChange={(e) => setF({ ...f, min_price: e.target.value })} className={inputCls} aria-label="Minimum price" />
          <input type="number" min={0} placeholder="Max" value={f.max_price} onChange={(e) => setF({ ...f, max_price: e.target.value })} className={inputCls} aria-label="Maximum price" />
        </div>
      </fieldset>
      <fieldset>
        <legend className="mb-1 font-medium">Stops</legend>
        {[
          ["", "Any"],
          ["0", "Non-stop only"],
          ["1", "Up to 1 stop"],
        ].map(([v, label]) => (
          <label key={v} className="flex items-center gap-2 py-0.5">
            <input type="radio" name="stops" checked={f.max_stops === v} onChange={() => setF({ ...f, max_stops: v })} /> {label}
          </label>
        ))}
      </fieldset>
      {showWindow && (
        <fieldset>
          <legend className="mb-1 font-medium">Departure time (local)</legend>
          {Object.keys(WINDOWS).map((w) => (
            <label key={w} className="flex items-center gap-2 py-0.5 capitalize">
              <input type="radio" name="window" checked={f.window === w} onChange={() => setF({ ...f, window: w })} />
              {w === "any" ? "Any time" : `${w} (${WINDOWS[w]![0].slice(0, 5)}–${WINDOWS[w]![1] === "23:59" ? "24:00" : WINDOWS[w]![1].slice(0, 5)})`}
            </label>
          ))}
        </fieldset>
      )}
      <fieldset>
        <legend className="mb-1 font-medium">Airlines</legend>
        <div className="max-h-48 overflow-y-auto">
          {airlines.map((a) => (
            <label key={a.code} className="flex items-center gap-2 py-0.5">
              <input type="checkbox" checked={f.airlines.includes(a.code)} onChange={() => toggle(a.code)} /> {a.name}
            </label>
          ))}
        </div>
      </fieldset>
      <button className="text-xs font-semibold text-sky-700 hover:underline" onClick={() => setF(DEFAULT_FILTERS)}>
        Reset filters
      </button>
    </aside>
  );
}

function filterParams(f: Filters) {
  const w = WINDOWS[f.window];
  return {
    min_price: f.min_price,
    max_price: f.max_price,
    max_stops: f.max_stops,
    airlines: f.airlines.join(","),
    dep_from: w?.[0],
    dep_to: w?.[1],
    sort: f.sort,
  };
}

export default function FlightResults({ multi = false }: { multi?: boolean }) {
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const { currency, update } = useBooking();
  const [filters, setFilters] = useState<Filters>(DEFAULT_FILTERS);
  const [airlines, setAirlines] = useState<Airline[]>([]);
  const [data, setData] = useState<SearchResponse | null>(null);
  const [legsData, setLegsData] = useState<{ origin: string; destination: string; date: string; options: Itinerary[] }[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [picked, setPicked] = useState<(Itinerary | null)[]>([]);
  const [activeLeg, setActiveLeg] = useState(0);

  const passengers = Number(sp.get("passengers") ?? 1);
  const cabin = (sp.get("cabin_class") ?? "ECONOMY") as Cabin;
  const tripType = (multi ? "MULTI_CITY" : sp.get("trip_type") ?? "ONE_WAY") as TripType;
  const query: FlightQuery = {
    origin: sp.get("origin") ?? undefined,
    destination: sp.get("destination") ?? undefined,
    departure_date: sp.get("departure_date") ?? undefined,
    return_date: sp.get("return_date") ?? undefined,
    trip_type: tripType,
    passengers,
    cabin_class: cabin,
  };
  const legs = useMemo(() => decodeLegs(sp.get("legs")), [sp]);

  useEffect(() => {
    api.get<Airline[]>("/api/airlines").then(setAirlines).catch(() => undefined);
  }, []);

  const key = `${sp.toString()}|${currency}|${JSON.stringify(filters)}`;
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    const run = async () => {
      try {
        if (multi) {
          const r = await api.post<{ legs: typeof legsData }>("/api/flights/search/multi", {
            legs: legs.map((l) => ({ origin: l.origin, destination: l.destination, date: l.date })),
            passengers,
            cabin_class: cabin,
            currency,
            max_stops: filters.max_stops === "" ? null : Number(filters.max_stops),
            sort: filters.sort,
          });
          if (!cancelled) {
            setLegsData(r.legs);
            setPicked(r.legs!.map(() => null));
          }
        } else {
          const r = await api.get<SearchResponse>(
            `/api/flights/search?${qs({
              origin: query.origin,
              destination: query.destination,
              departure_date: query.departure_date,
              return_date: tripType === "ROUND_TRIP" ? query.return_date : undefined,
              trip_type: tripType,
              passengers,
              cabin_class: cabin,
              currency,
              ...filterParams(filters),
            })}`,
          );
          if (!cancelled) {
            setData(r);
            setPicked(tripType === "ROUND_TRIP" ? [null, null] : [null]);
            setActiveLeg(0);
          }
        }
      } catch (e) {
        if (!cancelled) setError((e as Error).message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    const t = setTimeout(run, 250);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  function proceed(chosen: Itinerary[]) {
    update({ tripType, cabin, passengers, legs: chosen, hotel: null, tripId: null, seats: [] });
    nav("/book");
  }

  function choose(index: number, it: Itinerary) {
    if (tripType === "ONE_WAY") return proceed([it]);
    const next = [...picked];
    next[index] = it;
    setPicked(next);
    if (index < next.length - 1) setActiveLeg(index + 1);
  }

  const lists: { title: string; items: Itinerary[] }[] = multi
    ? (legsData ?? []).map((l, i) => ({ title: `Flight ${i + 1}: ${l.origin} → ${l.destination} · ${localDate(l.date + "T00:00")}`, items: l.options }))
    : data
      ? [
          { title: `Outbound: ${query.origin} → ${query.destination} · ${localDate((query.departure_date ?? "") + "T00:00")}`, items: data.outbound },
          ...(data.return ? [{ title: `Return: ${query.destination} → ${query.origin} · ${localDate((query.return_date ?? "") + "T00:00")}`, items: data.return }] : []),
        ]
      : [];

  const allPicked = picked.length > 0 && picked.every(Boolean);
  const total = picked.reduce((s, p) => s + (p?.total_price ?? 0), 0);
  const stackLists = multi || tripType === "ROUND_TRIP";

  return (
    <div className="space-y-5">
      <FlightSearchForm initial={query} initialLegs={legs} />
      <div className="grid gap-5 lg:grid-cols-[250px_1fr]">
        <FilterPanel f={filters} setF={setFilters} airlines={airlines} currency={currency} showWindow={!multi} />
        <section aria-live="polite" className="space-y-4">
          <ErrorBox message={error} />
          {loading && <Spinner label="Searching flights..." />}
          {!loading && !error && stackLists && (
            <div className="flex flex-wrap gap-2">
              {lists.map((l, i) => (
                <button key={i} onClick={() => setActiveLeg(i)} className={`rounded-full px-4 py-1.5 text-sm font-semibold ${activeLeg === i ? "bg-sky-700 text-white" : "bg-white text-slate-700 ring-1 ring-slate-200"}`}>
                  {picked[i] ? "✓ " : ""}
                  {l.title.split(":")[0]}
                </button>
              ))}
            </div>
          )}
          {!loading &&
            !error &&
            lists.map((l, i) =>
              stackLists && i !== activeLeg ? null : (
                <div key={i} className="space-y-3">
                  <h2 className="text-lg font-bold">{l.title}</h2>
                  {l.items.length === 0 ? (
                    <Empty title="No flights match">Try other dates, fewer filters or another cabin class. Not all routes fly daily.</Empty>
                  ) : (
                    <>
                      <p className="text-sm text-slate-500">{l.items.length} option{l.items.length > 1 ? "s" : ""}</p>
                      {l.items.map((it) => (
                        <FlightCard
                          key={it.id}
                          it={it}
                          passengers={passengers}
                          selected={picked[i]?.id === it.id}
                          actionLabel={tripType === "ONE_WAY" ? "Select" : "Choose this flight"}
                          onSelect={() => choose(i, it)}
                        />
                      ))}
                    </>
                  )}
                </div>
              ),
            )}
          {stackLists && !loading && (
            <div className="sticky bottom-3 z-20 flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-slate-900 p-4 text-white shadow-xl">
              <div className="text-sm">
                {picked.filter(Boolean).length} of {picked.length} flights chosen
                {allPicked && (
                  <span className="ml-3 text-lg font-extrabold">
                    {money(total, currency)} <span className="text-xs font-normal text-slate-300">for {passengers} traveller{passengers > 1 ? "s" : ""}</span>
                  </span>
                )}
              </div>
              <button disabled={!allPicked} onClick={() => proceed(picked as Itinerary[])} className={btnPrimary}>
                Continue to passengers
              </button>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
