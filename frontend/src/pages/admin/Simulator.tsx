import { Dices, Zap } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { btnPrimary, btnSecondary, card, ErrorBox, Field, inputCls, StatusBadge, SuccessBox } from "../../components/ui";
import { api, qs } from "../../lib/api";
import { clock, localDate } from "../../lib/format";
import type { Flight, FlightStatus } from "../../lib/types";

const STATUSES: FlightStatus[] = ["ON_TIME", "DELAYED", "BOARDING", "GATE_CHANGED", "CANCELLED"];

export function StatusForm({ flight, onDone }: { flight: Flight; onDone: (f: Flight) => void }) {
  const [status, setStatus] = useState<FlightStatus>("DELAYED");
  const [delay, setDelay] = useState(45);
  const [gate, setGate] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setOk(null);
    try {
      const f = await api.post<Flight>(`/api/admin/flights/${flight.id}/status`, {
        status,
        delay_minutes: status === "DELAYED" ? delay : null,
        gate: gate || null,
      });
      setOk(`${f.flight_number} is now ${f.status.replace("_", " ")}. Affected travelers were notified.`);
      onDone(f);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-bold">{flight.flight_number}</span>
        <span>
          {flight.origin.code} → {flight.destination.code}
        </span>
        <span className="text-slate-500">
          {localDate(flight.departure_local)} {clock(flight.departure_local)}
        </span>
        <StatusBadge status={flight.status} delay={flight.delay_minutes} />
        {flight.gate && <span className="text-xs text-slate-500">Gate {flight.gate}</span>}
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="New status">
          <select value={status} onChange={(e) => setStatus(e.target.value as FlightStatus)} className={inputCls}>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {s.replace("_", " ")}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Delay (minutes)">
          <input type="number" min={5} max={1440} disabled={status !== "DELAYED"} value={delay} onChange={(e) => setDelay(Number(e.target.value))} className={inputCls} />
        </Field>
        <Field label="Gate" hint="Blank = auto-pick on gate change">
          <input value={gate} maxLength={10} onChange={(e) => setGate(e.target.value.toUpperCase())} className={inputCls} />
        </Field>
      </div>
      <ErrorBox message={error} />
      {ok && <SuccessBox>{ok}</SuccessBox>}
      <button disabled={busy} className={btnPrimary}>
        <Zap className="h-4 w-4" /> {busy ? "Applying..." : "Apply status change"}
      </button>
    </form>
  );
}

export default function Simulator() {
  const [q, setQ] = useState("");
  const [bookedOnly, setBookedOnly] = useState(true);
  const [flights, setFlights] = useState<Flight[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [log, setLog] = useState<{ flight_number: string; status: string; delay_minutes: number; gate: string | null }[] | null>(null);
  const [running, setRunning] = useState(false);

  useEffect(() => {
    const t = setTimeout(() => {
      api
        .get<{ items: Flight[] }>(`/api/admin/flights?${qs({ q, booked_only: bookedOnly, limit: 30 })}`)
        .then((r) => {
          setFlights(r.items);
          setSelectedId((cur) => (cur && r.items.some((f) => f.id === cur) ? cur : r.items[0]?.id ?? null));
        })
        .catch((e: Error) => setError(e.message));
    }, 250);
    return () => clearTimeout(t);
  }, [q, bookedOnly]);

  const selected = flights.find((f) => f.id === selectedId);

  async function tick() {
    setRunning(true);
    setError(null);
    try {
      const r = await api.post<{ changes: typeof log }>("/api/admin/simulate?count=3");
      setLog(r.changes);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="grid gap-5 lg:grid-cols-[1fr_360px]">
      <section className={`${card} space-y-4 p-4`}>
        <h2 className="text-lg font-bold">Trigger a status change</h2>
        <p className="text-sm text-slate-600">Changes are pushed to every traveler with a confirmed booking on the flight and show up on their itinerary timeline and alert bell within seconds.</p>
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Find flight">
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Flight no. or airport, e.g. AI212 / KTM" className={inputCls} />
          </Field>
          <label className="mb-2 flex items-center gap-2 text-sm">
            <input type="checkbox" checked={bookedOnly} onChange={(e) => setBookedOnly(e.target.checked)} /> Only flights with bookings
          </label>
        </div>
        <ErrorBox message={error} />
        <Field label="Flight">
          <select value={selectedId ?? ""} onChange={(e) => setSelectedId(Number(e.target.value))} className={inputCls} size={Math.min(8, Math.max(3, flights.length))}>
            {flights.map((f) => (
              <option key={f.id} value={f.id}>
                {f.flight_number} · {f.origin.code}→{f.destination.code} · {localDate(f.departure_local)} {clock(f.departure_local)} · {f.status.replace("_", " ")}
              </option>
            ))}
          </select>
        </Field>
        {flights.length === 0 && <p className="text-sm text-slate-500">No flights match. Untick "Only flights with bookings" to see the whole schedule.</p>}
        {selected && (
          <div className="rounded-xl bg-slate-50 p-3">
            <StatusForm key={selected.id} flight={selected} onDone={(f) => setFlights((l) => l.map((x) => (x.id === f.id ? { ...x, ...f } : x)))} />
          </div>
        )}
      </section>

      <section className={`${card} h-fit space-y-3 p-4`}>
        <h2 className="flex items-center gap-2 text-lg font-bold">
          <Dices className="h-5 w-5" /> Background simulator
        </h2>
        <p className="text-sm text-slate-600">A scheduler job randomly delays, re-gates, boards or cancels upcoming flights every minute. Run a tick on demand:</p>
        <button onClick={tick} disabled={running} className={btnSecondary}>
          {running ? "Running..." : "Run simulation tick now"}
        </button>
        {log && (
          <ul className="space-y-1 text-sm">
            {log.length === 0 && <li className="text-slate-500">No flights changed.</li>}
            {log.map((c, i) => (
              <li key={i} className="flex items-center gap-2">
                <span className="font-semibold">{c.flight_number}</span> <StatusBadge status={c.status} delay={c.delay_minutes} />
                {c.gate && <span className="text-xs text-slate-500">gate {c.gate}</span>}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
