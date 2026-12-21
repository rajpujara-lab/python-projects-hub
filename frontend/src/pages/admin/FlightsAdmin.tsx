import { Pencil, Plus, Trash2, Zap } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { btnPrimary, btnSecondary, card, ErrorBox, Field, inputCls, Modal, Spinner, StatusBadge } from "../../components/ui";
import { api, qs } from "../../lib/api";
import { clock, localDate, money } from "../../lib/format";
import type { Airline, Airport, Flight } from "../../lib/types";
import { StatusForm } from "./Simulator";

const PAGE = 20;

const toLocalInput = (iso: string) => {
  const d = new Date(iso);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
};

interface FormState {
  id?: number;
  flight_number: string;
  airline_code: string;
  origin_code: string;
  dest_code: string;
  departure_time: string;
  arrival_time: string;
  base_price: string;
  gate: string;
  aircraft: string;
  layout: string;
}

export default function FlightsAdmin() {
  const [items, setItems] = useState<Flight[] | null>(null);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [q, setQ] = useState("");
  const [upcoming, setUpcoming] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState<FormState | null>(null);
  const [statusFor, setStatusFor] = useState<Flight | null>(null);
  const [airports, setAirports] = useState<Airport[]>([]);
  const [airlines, setAirlines] = useState<Airline[]>([]);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const r = await api.get<{ total: number; items: Flight[] }>(`/api/admin/flights?${qs({ q, upcoming_only: upcoming, limit: PAGE, offset })}`);
      setItems(r.items);
      setTotal(r.total);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [q, upcoming, offset]);

  useEffect(() => {
    const t = setTimeout(load, 250);
    return () => clearTimeout(t);
  }, [load]);

  useEffect(() => {
    api.get<Airport[]>("/api/airports").then(setAirports).catch(() => undefined);
    api.get<Airline[]>("/api/airlines").then(setAirlines).catch(() => undefined);
  }, []);

  function openNew() {
    const dep = new Date(Date.now() + 3 * 86400000);
    dep.setMinutes(0, 0, 0);
    const arr = new Date(dep.getTime() + 2 * 3600000);
    setForm({ flight_number: "", airline_code: airlines[0]?.code ?? "", origin_code: "KTM", dest_code: "DEL", departure_time: toLocalInput(dep.toISOString()), arrival_time: toLocalInput(arr.toISOString()), base_price: "150", gate: "", aircraft: "Airbus A320", layout: "NARROWBODY" });
  }

  function openEdit(f: Flight) {
    setForm({ id: f.id, flight_number: f.flight_number, airline_code: f.airline.code, origin_code: f.origin.code, dest_code: f.destination.code, departure_time: toLocalInput(f.departure_time), arrival_time: toLocalInput(f.arrival_time), base_price: String(f.base_price), gate: f.gate ?? "", aircraft: f.aircraft, layout: f.layout });
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    setBusy(true);
    setError(null);
    const common = {
      flight_number: form.flight_number.trim().toUpperCase(),
      airline_code: form.airline_code,
      departure_time: new Date(form.departure_time).toISOString(),
      arrival_time: new Date(form.arrival_time).toISOString(),
      base_price: Number(form.base_price),
      gate: form.gate || null,
      aircraft: form.aircraft,
    };
    try {
      if (form.id) await api.put(`/api/admin/flights/${form.id}`, common);
      else await api.post("/api/admin/flights", { ...common, origin_code: form.origin_code, dest_code: form.dest_code, layout: form.layout });
      setForm(null);
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(f: Flight) {
    if (!window.confirm(`Delete flight ${f.flight_number} on ${localDate(f.departure_local)}?`)) return;
    try {
      await api.del(`/api/admin/flights/${f.id}`);
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const set = (patch: Partial<FormState>) => setForm((f) => (f ? { ...f, ...patch } : f));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Search">
            <input value={q} onChange={(e) => { setOffset(0); setQ(e.target.value); }} placeholder="Flight no. or airport" className={inputCls} />
          </Field>
          <label className="mb-2 flex items-center gap-2 text-sm">
            <input type="checkbox" checked={upcoming} onChange={(e) => { setOffset(0); setUpcoming(e.target.checked); }} /> Upcoming only
          </label>
        </div>
        <button onClick={openNew} className={btnPrimary}>
          <Plus className="h-4 w-4" /> New flight
        </button>
      </div>
      <ErrorBox message={error} />
      {!items ? (
        <Spinner />
      ) : (
        <div className={`${card} overflow-x-auto`}>
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs uppercase text-slate-500">
              <tr>
                <th className="p-3">Flight</th>
                <th>Route</th>
                <th>Departs (local)</th>
                <th>Base fare</th>
                <th>Seats</th>
                <th>Status</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {items.map((f) => (
                <tr key={f.id} className="border-t">
                  <td className="p-3 font-semibold">
                    {f.flight_number}
                    <span className="block text-xs font-normal text-slate-500">{f.aircraft}</span>
                  </td>
                  <td>
                    {f.origin.code} → {f.destination.code}
                  </td>
                  <td>
                    {localDate(f.departure_local)} {clock(f.departure_local)}
                  </td>
                  <td>{money(f.base_price, "USD")}</td>
                  <td>
                    {f.seats_available}/{f.seats_total}
                  </td>
                  <td>
                    <StatusBadge status={f.status} delay={f.delay_minutes} />
                  </td>
                  <td className="whitespace-nowrap p-2 text-right">
                    <button aria-label={`Simulate status for ${f.flight_number}`} title="Change status" onClick={() => setStatusFor(f)} className="rounded-full p-1.5 text-amber-600 hover:bg-amber-50">
                      <Zap className="h-4 w-4" />
                    </button>
                    <button aria-label={`Edit ${f.flight_number}`} onClick={() => openEdit(f)} className="rounded-full p-1.5 text-slate-500 hover:bg-slate-100">
                      <Pencil className="h-4 w-4" />
                    </button>
                    <button aria-label={`Delete ${f.flight_number}`} onClick={() => remove(f)} className="rounded-full p-1.5 text-slate-500 hover:bg-rose-50 hover:text-rose-600">
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </td>
                </tr>
              ))}
              {items.length === 0 && (
                <tr>
                  <td colSpan={7} className="p-6 text-center text-slate-500">
                    No flights found.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          <div className="flex items-center justify-between border-t p-3 text-sm text-slate-600">
            <span>
              {total === 0 ? 0 : offset + 1}–{Math.min(offset + PAGE, total)} of {total}
            </span>
            <div className="flex gap-2">
              <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))} className={btnSecondary}>
                Previous
              </button>
              <button disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)} className={btnSecondary}>
                Next
              </button>
            </div>
          </div>
        </div>
      )}

      {statusFor && (
        <Modal title="Simulate flight status" onClose={() => setStatusFor(null)}>
          <StatusForm flight={statusFor} onDone={() => void load()} />
        </Modal>
      )}

      {form && (
        <Modal title={form.id ? `Edit flight ${form.flight_number}` : "New flight"} onClose={() => setForm(null)}>
          <form onSubmit={save} className="space-y-3">
            <ErrorBox message={error} />
            <div className="grid grid-cols-2 gap-3">
              <Field label="Flight number">
                <input required minLength={2} maxLength={10} value={form.flight_number} onChange={(e) => set({ flight_number: e.target.value })} className={inputCls} />
              </Field>
              <Field label="Airline">
                <select value={form.airline_code} onChange={(e) => set({ airline_code: e.target.value })} className={inputCls}>
                  {airlines.map((a) => (
                    <option key={a.code} value={a.code}>
                      {a.code} · {a.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Origin">
                <select disabled={!!form.id} value={form.origin_code} onChange={(e) => set({ origin_code: e.target.value })} className={inputCls}>
                  {airports.map((a) => (
                    <option key={a.code} value={a.code}>
                      {a.code} · {a.city}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Destination">
                <select disabled={!!form.id} value={form.dest_code} onChange={(e) => set({ dest_code: e.target.value })} className={inputCls}>
                  {airports.map((a) => (
                    <option key={a.code} value={a.code}>
                      {a.code} · {a.city}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Departure (your local time)">
                <input type="datetime-local" required value={form.departure_time} onChange={(e) => set({ departure_time: e.target.value })} className={inputCls} />
              </Field>
              <Field label="Arrival (your local time)">
                <input type="datetime-local" required value={form.arrival_time} onChange={(e) => set({ arrival_time: e.target.value })} className={inputCls} />
              </Field>
              <Field label="Base economy fare (USD)">
                <input type="number" required min={1} step="0.01" value={form.base_price} onChange={(e) => set({ base_price: e.target.value })} className={inputCls} />
              </Field>
              <Field label="Gate">
                <input maxLength={10} value={form.gate} onChange={(e) => set({ gate: e.target.value.toUpperCase() })} className={inputCls} />
              </Field>
              <Field label="Aircraft">
                <input value={form.aircraft} onChange={(e) => set({ aircraft: e.target.value })} className={inputCls} />
              </Field>
              <Field label="Seat layout" hint={form.id ? "Fixed once seats are generated" : "Seat map is generated automatically"}>
                <select disabled={!!form.id} value={form.layout} onChange={(e) => set({ layout: e.target.value })} className={inputCls}>
                  <option value="NARROWBODY">Narrow-body (142 seats, 3 cabins)</option>
                  <option value="WIDEBODY">Wide-body (182 seats, 3 cabins)</option>
                  <option value="TURBOPROP">Turboprop (32 seats, economy)</option>
                </select>
              </Field>
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" className={btnSecondary} onClick={() => setForm(null)}>
                Cancel
              </button>
              <button disabled={busy} className={btnPrimary}>
                {busy ? "Saving..." : "Save flight"}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
