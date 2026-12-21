import { BedDouble, Plane, Receipt, Users, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { card, ErrorBox, Spinner, StatusBadge } from "../../components/ui";
import { api } from "../../lib/api";
import { money } from "../../lib/format";
import type { Metrics } from "../../lib/types";

function Stat({ icon, label, value, sub }: { icon: React.ReactNode; label: string; value: string; sub?: string }) {
  return (
    <div className={`${card} flex items-center gap-3 p-4`}>
      <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-sky-50 text-sky-700">{icon}</span>
      <div>
        <p className="text-xs text-slate-500">{label}</p>
        <p className="text-xl font-extrabold">{value}</p>
        {sub && <p className="text-xs text-slate-500">{sub}</p>}
      </div>
    </div>
  );
}

function Bar({ pct, tone = "bg-sky-600" }: { pct: number; tone?: string }) {
  return (
    <div className="h-2 overflow-hidden rounded-full bg-slate-100" role="progressbar" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100}>
      <div className={`h-full ${tone}`} style={{ width: `${Math.min(100, pct)}%` }} />
    </div>
  );
}

export default function Overview() {
  const [m, setM] = useState<Metrics | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const load = () => api.get<Metrics>("/api/admin/metrics").then(setM).catch((e: Error) => setError(e.message));
    void load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, []);
  if (error) return <ErrorBox message={error} />;
  if (!m) return <Spinner />;

  const rev = m.revenue;
  const maxDay = Math.max(1, ...m.bookings_by_day.map((d) => d.flights + d.hotels));
  const totalRev = Math.max(1, rev.flights + rev.hotels);

  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Stat icon={<Receipt className="h-5 w-5" />} label="Total confirmed bookings" value={String(m.total_bookings)} sub={`${m.flight_bookings} flight · ${m.hotel_bookings} hotel`} />
        <Stat icon={<Receipt className="h-5 w-5" />} label="Net revenue (USD)" value={money(rev.net, "USD")} sub={`${money(rev.refunded, "USD")} refunded`} />
        <Stat icon={<XCircle className="h-5 w-5" />} label="Cancelled bookings" value={String(m.cancelled_bookings)} />
        <Stat icon={<Users className="h-5 w-5" />} label="Registered users" value={String(m.users)} />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <section className={`${card} space-y-3 p-4`}>
          <h2 className="font-bold">Revenue breakdown (gross, USD)</h2>
          <div>
            <div className="mb-1 flex justify-between text-sm">
              <span className="flex items-center gap-1"><Plane className="h-4 w-4" /> Flights</span>
              <span className="font-semibold">{money(rev.flights, "USD")}</span>
            </div>
            <Bar pct={(rev.flights / totalRev) * 100} />
          </div>
          <div>
            <div className="mb-1 flex justify-between text-sm">
              <span className="flex items-center gap-1"><BedDouble className="h-4 w-4" /> Hotels</span>
              <span className="font-semibold">{money(rev.hotels, "USD")}</span>
            </div>
            <Bar pct={(rev.hotels / totalRev) * 100} tone="bg-emerald-600" />
          </div>
        </section>

        <section className={`${card} space-y-3 p-4`}>
          <h2 className="font-bold">Occupancy</h2>
          <div>
            <div className="mb-1 flex justify-between text-sm">
              <span>Upcoming flight seats booked</span>
              <span className="font-semibold">{m.flight_occupancy_pct}%</span>
            </div>
            <Bar pct={m.flight_occupancy_pct} />
          </div>
          <div>
            <div className="mb-1 flex justify-between text-sm">
              <span>Hotel room-nights booked (next 30 days)</span>
              <span className="font-semibold">{m.hotel_occupancy_pct}%</span>
            </div>
            <Bar pct={m.hotel_occupancy_pct} tone="bg-emerald-600" />
          </div>
          <div className="flex flex-wrap gap-2 pt-1">
            {Object.entries(m.flight_status_counts).map(([s, n]) => (
              <span key={s} className="flex items-center gap-1 text-xs">
                <StatusBadge status={s} /> {n}
              </span>
            ))}
          </div>
        </section>
      </div>

      <section className={`${card} p-4`}>
        <h2 className="mb-3 font-bold">Bookings per day (last 14 days)</h2>
        <div className="flex h-40 items-end gap-1.5" role="img" aria-label="Bookings per day bar chart">
          {m.bookings_by_day.map((d) => (
            <div key={d.date} className="flex flex-1 flex-col items-center justify-end gap-0.5" title={`${d.date}: ${d.flights} flight, ${d.hotels} hotel`}>
              <div className="flex w-full flex-col justify-end" style={{ height: `${((d.flights + d.hotels) / maxDay) * 100}%` }}>
                <div className="w-full rounded-t bg-emerald-500" style={{ flex: d.hotels }} />
                <div className="w-full bg-sky-600" style={{ flex: d.flights }} />
              </div>
              <span className="text-[10px] text-slate-400">{d.date.slice(8)}</span>
            </div>
          ))}
        </div>
        <p className="mt-2 flex gap-4 text-xs text-slate-500">
          <span><span className="mr-1 inline-block h-2 w-2 rounded-full bg-sky-600" />Flights</span>
          <span><span className="mr-1 inline-block h-2 w-2 rounded-full bg-emerald-500" />Hotels</span>
        </p>
      </section>

      <section className={`${card} p-4`}>
        <h2 className="mb-3 font-bold">Hotel occupancy (next 30 days)</h2>
        <ul className="grid gap-x-8 gap-y-2 md:grid-cols-2">
          {m.hotel_occupancy.map((h) => (
            <li key={h.hotel_id}>
              <div className="flex justify-between text-sm">
                <span>
                  {h.name} <span className="text-xs text-slate-400">{h.city}</span>
                </span>
                <span className="font-semibold">{h.occupancy_pct}%</span>
              </div>
              <Bar pct={h.occupancy_pct} tone="bg-emerald-600" />
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
