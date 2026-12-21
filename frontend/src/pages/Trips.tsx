import { CalendarClock, Hotel, Plane, Plus } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { btnPrimary, card, Empty, ErrorBox, Spinner, StatusBadge } from "../components/ui";
import { api } from "../lib/api";
import { localDate } from "../lib/format";
import type { TripSummary } from "../lib/types";

export default function Trips() {
  const [trips, setTrips] = useState<TripSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const nav = useNavigate();

  useEffect(() => {
    api.get<TripSummary[]>("/api/trips").then(setTrips).catch((e: Error) => setError(e.message));
  }, []);

  async function create() {
    const title = window.prompt("Name your trip", "My new trip");
    if (!title || title.trim().length < 2) return;
    try {
      const t = await api.post<TripSummary>("/api/trips", { title: title.trim() });
      nav(`/trips/${t.id}`);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  if (error) return <ErrorBox message={error} />;
  if (!trips) return <Spinner />;
  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-extrabold">My trips</h1>
        <button onClick={create} className={btnPrimary}>
          <Plus className="h-4 w-4" /> New trip
        </button>
      </div>
      {trips.length === 0 ? (
        <Empty title="No trips yet">
          <Link to="/" className="font-semibold text-sky-700 hover:underline">
            Book your first flight
          </Link>{" "}
          or{" "}
          <Link to="/hotels" className="font-semibold text-sky-700 hover:underline">
            hotel
          </Link>
          .
        </Empty>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {trips.map((t) => (
            <Link key={t.id} to={`/trips/${t.id}`} className={`${card} block p-4 transition hover:border-sky-400`}>
              <div className="flex items-start justify-between gap-2">
                <h2 className="text-lg font-bold">{t.title}</h2>
                <StatusBadge status={t.status} />
              </div>
              {t.start_local && (
                <p className="mt-1 flex items-center gap-1 text-sm text-slate-600">
                  <CalendarClock className="h-4 w-4" /> {localDate(t.start_local)} → {t.end_local ? localDate(t.end_local) : ""}
                </p>
              )}
              <p className="mt-2 flex gap-4 text-sm text-slate-500">
                <span className="flex items-center gap-1">
                  <Plane className="h-4 w-4" /> {t.flight_count} flight{t.flight_count !== 1 ? "s" : ""}
                </span>
                <span className="flex items-center gap-1">
                  <Hotel className="h-4 w-4" /> {t.hotel_count} stay{t.hotel_count !== 1 ? "s" : ""}
                </span>
                {t.is_shared && <span className="text-sky-700">Shared</span>}
              </p>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
