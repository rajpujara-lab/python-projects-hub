import { Compass, Hotel, Mountain, Plane } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import FlightSearchForm from "../components/FlightSearchForm";
import HotelSearchForm from "../components/HotelSearchForm";
import { card, gradientFor } from "../components/ui";
import { api } from "../lib/api";
import { addDays, money, today } from "../lib/format";
import type { Trek } from "../lib/types";
import { useBooking } from "../context/BookingContext";

export function TrekCard({ t }: { t: Trek }) {
  const nav = useNavigate();
  const { currency } = useBooking();
  const rates: Record<string, number> = { USD: 1, EUR: 0.92, NPR: 133.5 };
  const start = addDays(today(), 14);
  const origin = t.gateway_airport === "KTM" ? "DEL" : "KTM";
  return (
    <article className={`${card} flex flex-col overflow-hidden`}>
      <div className={`flex h-28 items-end bg-gradient-to-br ${gradientFor(t.slug)} p-3 text-white`}>
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide opacity-80">{t.category} · {t.region}</p>
          <h3 className="text-lg font-extrabold leading-tight">{t.name}</h3>
        </div>
      </div>
      <div className="flex flex-1 flex-col gap-2 p-4 text-sm">
        <p className="text-slate-600">{t.summary}</p>
        <p className="flex flex-wrap gap-x-3 text-xs text-slate-500">
          <span>{t.duration_days} days</span>
          <span>{t.difficulty}</span>
          <span>up to {t.max_altitude_m.toLocaleString()} m</span>
          <span>{t.best_season}</span>
        </p>
        <ul className="list-inside list-disc text-xs text-slate-600">
          {t.highlights.slice(0, 3).map((h) => (
            <li key={h}>{h}</li>
          ))}
        </ul>
        <p className="mt-auto pt-2 text-xs text-slate-500">
          Trek package from <span className="font-bold text-slate-800">{money(t.from_price_usd * rates[currency], currency)}</span>
        </p>
        <div className="flex flex-wrap gap-2 pt-1">
          <button
            onClick={() => nav(`/flights?origin=${origin}&destination=${t.gateway_airport}&departure_date=${start}&trip_type=ONE_WAY&passengers=1&cabin_class=ECONOMY`)}
            className="inline-flex items-center gap-1 rounded-lg bg-sky-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-800"
          >
            <Plane className="h-3.5 w-3.5" /> Fly {origin} → {t.gateway_airport}
          </button>
          <button
            onClick={() => nav(`/hotels?city=${encodeURIComponent(t.hotel_city)}&check_in=${start}&check_out=${addDays(start, 2)}&rooms=1&guests=2`)}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Hotel className="h-3.5 w-3.5" /> Stay in {t.hotel_city}
          </button>
        </div>
      </div>
    </article>
  );
}

const POPULAR = [
  ["KTM", "DEL", "Kathmandu → Delhi"],
  ["KTM", "DXB", "Kathmandu → Dubai"],
  ["DEL", "LHR", "Delhi → London"],
  ["DXB", "JFK", "Dubai → New York"],
  ["SIN", "NRT", "Singapore → Tokyo"],
  ["KTM", "PKR", "Kathmandu → Pokhara"],
];

export default function Home() {
  const [tab, setTab] = useState<"flights" | "hotels">("flights");
  const [treks, setTreks] = useState<Trek[]>([]);
  useEffect(() => {
    api.get<Trek[]>("/api/destinations").then((t) => setTreks(t.slice(0, 3))).catch(() => undefined);
  }, []);

  return (
    <div className="space-y-10">
      <section className="rounded-3xl bg-gradient-to-br from-sky-800 via-sky-700 to-indigo-800 p-6 text-white sm:p-10">
        <h1 className="max-w-2xl text-3xl font-extrabold sm:text-4xl">Flights, hotels and trips — in one itinerary.</h1>
        <p className="mt-2 max-w-xl text-sky-100">Book a flight, add a stay, and follow every departure, layover and check-in in local time. Live status alerts included.</p>
        <div className="mt-6 flex gap-2">
          {(["flights", "hotels"] as const).map((t) => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={`flex items-center gap-2 rounded-t-xl px-5 py-2 text-sm font-bold ${tab === t ? "bg-white text-sky-800" : "bg-white/15 text-white hover:bg-white/25"}`}
            >
              {t === "flights" ? <Plane className="h-4 w-4" /> : <Hotel className="h-4 w-4" />}
              {t === "flights" ? "Flights" : "Hotels"}
            </button>
          ))}
        </div>
        <div className="-mt-px text-slate-900">{tab === "flights" ? <FlightSearchForm /> : <HotelSearchForm />}</div>
      </section>

      <section>
        <h2 className="mb-3 flex items-center gap-2 text-xl font-extrabold">
          <Compass className="h-5 w-5 text-sky-700" /> Popular routes
        </h2>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {POPULAR.map(([o, d, label]) => (
            <Link
              key={label}
              to={`/flights?origin=${o}&destination=${d}&departure_date=${addDays(today(), 8)}&trip_type=ONE_WAY&passengers=1&cabin_class=ECONOMY`}
              className={`${card} flex items-center justify-between p-4 hover:border-sky-400`}
            >
              <span className="font-semibold">{label}</span>
              <span className="text-xs font-bold text-sky-700">{o} → {d}</span>
            </Link>
          ))}
        </div>
      </section>

      <section>
        <div className="mb-3 flex items-end justify-between">
          <h2 className="flex items-center gap-2 text-xl font-extrabold">
            <Mountain className="h-5 w-5 text-sky-700" /> Trek the Himalayas
          </h2>
          <Link to="/treks" className="text-sm font-semibold text-sky-700 hover:underline">
            All treks →
          </Link>
        </div>
        <div className="grid gap-4 md:grid-cols-3">
          {treks.map((t) => (
            <TrekCard key={t.id} t={t} />
          ))}
        </div>
      </section>
    </div>
  );
}
