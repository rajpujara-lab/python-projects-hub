import { CalendarDays, Eye, Plane } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import Timeline from "../components/Timeline";
import { card, Empty, Spinner, StatusBadge } from "../components/ui";
import { api } from "../lib/api";
import { localDate } from "../lib/format";
import type { TripDetail } from "../lib/types";

export default function SharedTrip() {
  const { token } = useParams();
  const [trip, setTrip] = useState<TripDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = () => api.get<TripDetail>(`/api/public/trips/${token}`).then(setTrip).catch((e: Error) => setError(e.message));
    void load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, [token]);

  return (
    <div className="min-h-screen bg-slate-100">
      <header className="border-b bg-white">
        <div className="mx-auto flex max-w-3xl items-center justify-between px-4 py-3">
          <Link to="/" className="flex items-center gap-2 font-extrabold text-sky-800">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-sky-700 text-white">
              <Plane className="h-4 w-4" />
            </span>
            SkyStay
          </Link>
          <span className="flex items-center gap-1 text-xs text-slate-500">
            <Eye className="h-3.5 w-3.5" /> Read-only shared itinerary
          </span>
        </div>
      </header>
      <main className="mx-auto max-w-3xl space-y-5 px-4 py-6">
        {error && <Empty title="Itinerary unavailable">{error}</Empty>}
        {!trip && !error && <Spinner />}
        {trip && (
          <>
            <div className={`${card} space-y-2 p-5`}>
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-2xl font-extrabold">{trip.title}</h1>
                <StatusBadge status={trip.status} />
              </div>
              {trip.start_local && (
                <p className="text-sm text-slate-600">
                  {localDate(trip.start_local)} → {trip.end_local ? localDate(trip.end_local) : ""} · {trip.flight_count} flights · {trip.hotel_count} stays
                </p>
              )}
              <a href={`/api/public/trips/${token}/calendar.ics`} className="inline-flex items-center gap-2 text-sm font-semibold text-sky-700 hover:underline">
                <CalendarDays className="h-4 w-4" /> Add to my calendar
              </a>
            </div>
            <Timeline events={trip.timeline} />
          </>
        )}
      </main>
    </div>
  );
}
