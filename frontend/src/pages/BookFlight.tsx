import { ArrowRight, BedDouble, Check, Save, UserRound, Wand2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import SeatMap from "../components/SeatMap";
import { btnPrimary, btnSecondary, card, Empty, ErrorBox, Field, inputCls, Spinner } from "../components/ui";
import { useBooking } from "../context/BookingContext";
import { api } from "../lib/api";
import { addDays, cabinLabel, clock, localDate, money } from "../lib/format";
import type { CheckoutSession, Flight, PassengerInput, SeatMapData, Traveler, TripSummary } from "../lib/types";

const blank = (): PassengerInput => ({ full_name: "", passport_no: "", dob: "", nationality: "", frequent_flyer_no: "" });
type Step = "passengers" | "seats" | "review";

function validatePassenger(p: PassengerInput): string | null {
  if (p.full_name.trim().length < 2) return "Enter the full name as shown on the passport.";
  if (p.passport_no.trim().length < 5) return "A passport number (at least 5 characters) is required.";
  if (!p.dob) return "Date of birth is required.";
  if (p.dob >= new Date().toISOString().slice(0, 10)) return "Date of birth must be in the past.";
  if (!p.nationality.trim()) return "Nationality is required.";
  return null;
}

export default function BookFlight() {
  const nav = useNavigate();
  const [sp] = useSearchParams();
  const { draft, update, currency } = useBooking();
  const segments: Flight[] = useMemo(() => draft.legs.flatMap((l) => l.segments), [draft.legs]);
  const n = draft.passengers;

  const [step, setStep] = useState<Step>((sp.get("step") as Step) || "passengers");
  const [passengers, setPassengers] = useState<PassengerInput[]>(() => Array.from({ length: n }, (_, i) => draft.passengerInfo[i] ?? blank()));
  const [seats, setSeats] = useState<(number | null)[][]>(() => segments.map((_, s) => Array.from({ length: n }, (_, i) => draft.seats[s]?.[i] ?? null)));
  const [vault, setVault] = useState<Traveler[]>([]);
  const [trips, setTrips] = useState<TripSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [segIdx, setSegIdx] = useState(0);
  const [activePax, setActivePax] = useState(0);
  const [maps, setMaps] = useState<Record<number, SeatMapData>>({});
  const [mapLoading, setMapLoading] = useState(false);

  useEffect(() => {
    api.get<Traveler[]>("/api/travelers").then(setVault).catch(() => undefined);
    api.get<TripSummary[]>("/api/trips").then(setTrips).catch(() => undefined);
  }, []);

  useEffect(() => {
    update({ passengerInfo: passengers, seats });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [passengers, seats]);

  const flight = segments[segIdx];
  useEffect(() => {
    if (step !== "seats" || !flight) return;
    let live = true;
    setMapLoading(true);
    api
      .get<SeatMapData>(`/api/flights/${flight.id}/seats`)
      .then((m) => live && setMaps((c) => ({ ...c, [flight.id]: m })))
      .catch((e: Error) => live && setError(e.message))
      .finally(() => live && setMapLoading(false));
    return () => {
      live = false;
    };
  }, [step, flight?.id]);

  useEffect(() => {
    if (step !== "review") return;
    segments.forEach((s) => {
      if (!maps[s.id]) {
        api
          .get<SeatMapData>(`/api/flights/${s.id}/seats`)
          .then((m) => setMaps((c) => ({ ...c, [s.id]: m })))
          .catch(() => undefined);
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step]);

  if (segments.length === 0) {
    return (
      <Empty title="No flights selected">
        <Link to="/" className="font-semibold text-sky-700 hover:underline">
          Search for flights
        </Link>{" "}
        or <Link to="/hotels" className="font-semibold text-sky-700 hover:underline">book a hotel</Link>.
      </Empty>
    );
  }

  const setPax = (i: number, patch: Partial<PassengerInput>) => setPassengers((ps) => ps.map((p, j) => (j === i ? { ...p, ...patch } : p)));
  const fillFromVault = (i: number, id: string) => {
    const t = vault.find((v) => String(v.id) === id);
    if (t)
      setPax(i, {
        full_name: t.full_name,
        passport_no: t.passport_no ?? "",
        dob: t.dob ?? "",
        nationality: t.nationality ?? "",
        frequent_flyer_no: t.frequent_flyer_no ?? "",
      });
  };

  async function saveToVault(i: number) {
    const p = passengers[i];
    try {
      const saved = await api.post<Traveler>("/api/travelers", {
        full_name: p.full_name,
        passport_no: p.passport_no || null,
        dob: p.dob || null,
        nationality: p.nationality || null,
        frequent_flyer_no: p.frequent_flyer_no || null,
        preferences_json: {},
        is_primary: false,
      });
      setVault((v) => [...v, saved]);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function toSeats() {
    for (let i = 0; i < passengers.length; i++) {
      const err = validatePassenger(passengers[i]);
      if (err) return setError(`Passenger ${i + 1}: ${err}`);
    }
    setError(null);
    setStep("seats");
  }

  function pickSeat(seatId: number, already: boolean) {
    setSeats((all) => {
      const next = all.map((r) => [...r]);
      const row = next[segIdx];
      if (already) {
        const who = row.indexOf(seatId);
        if (who >= 0) {
          row[who] = null;
          setActivePax(who);
        }
        return next;
      }
      row[activePax] = seatId;
      const nextEmpty = row.findIndex((s) => s === null);
      if (nextEmpty >= 0) setActivePax(nextEmpty);
      return next;
    });
  }

  function autoAssign() {
    const map = maps[flight.id];
    if (!map) return;
    const free = map.rows.flatMap((r) => r.seats).filter((s) => s.status !== "OCCUPIED" && s.status !== "HELD" && s.cabin_class === draft.cabin);
    const taken = new Set(seats[segIdx].filter(Boolean));
    const pool = free.filter((s) => !taken.has(s.id));
    setSeats((all) => {
      const next = all.map((r) => [...r]);
      next[segIdx] = next[segIdx].map((s) => s ?? pool.shift()?.id ?? null);
      return next;
    });
  }

  const seatsDone = seats.every((row) => row.every(Boolean));
  const seatLabel = (fid: number, seatId: number | null) =>
    seatId ? maps[fid]?.rows.flatMap((r) => r.seats).find((s) => s.id === seatId)?.seat_number ?? `#${seatId}` : "—";

  function suggestStay() {
    const first = draft.legs[0];
    const lastSeg = first.segments[first.segments.length - 1];
    const checkIn = lastSeg.arrival_local.slice(0, 10);
    const nextLeg = draft.legs[1];
    const checkOut = nextLeg ? nextLeg.segments[0].departure_local.slice(0, 10) : addDays(checkIn, 3);
    return { city: lastSeg.destination.city, checkIn, checkOut: checkOut > checkIn ? checkOut : addDays(checkIn, 1) };
  }

  async function hold() {
    setBusy(true);
    setError(null);
    try {
      const session = await api.post<CheckoutSession>("/api/checkout/hold", {
        currency,
        passengers: passengers.map((p) => ({
          full_name: p.full_name.trim(),
          passport_no: p.passport_no.trim(),
          dob: p.dob,
          nationality: p.nationality.trim(),
          frequent_flyer_no: p.frequent_flyer_no.trim() || null,
        })),
        segments: segments.map((s, i) => ({ flight_id: s.id, seat_ids: seats[i] })),
        hotel: draft.hotel
          ? {
              room_id: draft.hotel.room.id,
              check_in: draft.hotel.check_in,
              check_out: draft.hotel.check_out,
              rooms_count: draft.hotel.rooms,
              guests: draft.hotel.guests,
              guest_name: passengers[0]?.full_name,
            }
          : null,
        trip_id: draft.tripId,
      });
      nav(`/checkout/${session.id}`);
    } catch (e) {
      const msg = (e as Error).message;
      setError(msg);
      if (/seat/i.test(msg)) {
        setMaps({});
        setSeats(segments.map(() => Array.from({ length: n }, () => null)));
        setStep("seats");
      }
    } finally {
      setBusy(false);
    }
  }

  const stepIdx = ["passengers", "seats", "review"].indexOf(step);
  return (
    <div className="mx-auto max-w-5xl space-y-5">
      <ol className="flex items-center gap-2 text-sm font-semibold" aria-label="Booking steps">
        {["Passengers", "Seats", "Review & hold"].map((label, i) => (
          <li key={label} className="flex items-center gap-2">
            <span className={`flex h-7 w-7 items-center justify-center rounded-full text-xs ${i < stepIdx ? "bg-emerald-600 text-white" : i === stepIdx ? "bg-sky-700 text-white" : "bg-slate-200 text-slate-600"}`}>
              {i < stepIdx ? <Check className="h-4 w-4" /> : i + 1}
            </span>
            <span className={i === stepIdx ? "text-slate-900" : "text-slate-500"}>{label}</span>
            {i < 2 && <ArrowRight className="h-4 w-4 text-slate-300" />}
          </li>
        ))}
      </ol>

      <div className={`${card} divide-y`}>
        {draft.legs.map((l, i) => (
          <div key={l.id} className="flex flex-wrap items-center gap-x-6 gap-y-1 p-3 text-sm">
            <span className="font-bold">{draft.legs.length > 1 ? `Flight ${i + 1}` : "Your flight"}</span>
            <span>{localDate(l.segments[0].departure_local)}</span>
            <span className="font-semibold">
              {l.segments[0].origin.code} {clock(l.segments[0].estimated_departure_local)} → {l.segments[l.segments.length - 1].destination.code} {clock(l.segments[l.segments.length - 1].estimated_arrival_local)}
            </span>
            <span className="text-slate-500">{l.stops === 0 ? "Non-stop" : `${l.stops} stop`} · {cabinLabel(l.cabin_class)}</span>
            <span className="ml-auto font-semibold">{money(l.total_price, l.currency)}</span>
          </div>
        ))}
      </div>

      <ErrorBox message={error} />

      {step === "passengers" && (
        <div className="space-y-4">
          {passengers.map((p, i) => (
            <fieldset key={i} className={`${card} space-y-3 p-4`}>
              <legend className="sr-only">Passenger {i + 1}</legend>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="flex items-center gap-2 font-bold">
                  <UserRound className="h-4 w-4 text-sky-700" /> Passenger {i + 1}
                </h2>
                {vault.length > 0 && (
                  <select aria-label={`Autofill passenger ${i + 1} from vault`} defaultValue="" onChange={(e) => fillFromVault(i, e.target.value)} className={`${inputCls} w-auto`}>
                    <option value="" disabled>
                      Autofill from Traveler Vault…
                    </option>
                    {vault.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.full_name}
                      </option>
                    ))}
                  </select>
                )}
              </div>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                <Field label="Full name (as on passport)">
                  <input value={p.full_name} onChange={(e) => setPax(i, { full_name: e.target.value })} className={inputCls} />
                </Field>
                <Field label="Date of birth">
                  <input type="date" value={p.dob} onChange={(e) => setPax(i, { dob: e.target.value })} className={inputCls} />
                </Field>
                <Field label="Passport number">
                  <input value={p.passport_no} onChange={(e) => setPax(i, { passport_no: e.target.value.toUpperCase() })} className={inputCls} />
                </Field>
                <Field label="Nationality">
                  <input value={p.nationality} onChange={(e) => setPax(i, { nationality: e.target.value })} className={inputCls} />
                </Field>
                <Field label="Frequent flyer no. (optional)">
                  <input value={p.frequent_flyer_no} onChange={(e) => setPax(i, { frequent_flyer_no: e.target.value })} className={inputCls} />
                </Field>
              </div>
              <button type="button" onClick={() => saveToVault(i)} disabled={!p.full_name} className="inline-flex items-center gap-1 text-xs font-semibold text-sky-700 hover:underline disabled:opacity-40">
                <Save className="h-3.5 w-3.5" /> Save to Traveler Vault
              </button>
            </fieldset>
          ))}
          <div className="flex justify-end">
            <button onClick={toSeats} className={btnPrimary}>
              Continue to seat selection
            </button>
          </div>
        </div>
      )}

      {step === "seats" && flight && (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-2">
            {segments.map((s, i) => (
              <button key={s.id} onClick={() => { setSegIdx(i); setActivePax(0); }} className={`rounded-full px-4 py-1.5 text-sm font-semibold ${i === segIdx ? "bg-sky-700 text-white" : "bg-white text-slate-700 ring-1 ring-slate-200"}`}>
                {seats[i]?.every(Boolean) ? "✓ " : ""}
                {s.origin.code} → {s.destination.code} · {s.flight_number}
              </button>
            ))}
          </div>
          <div className="grid gap-4 lg:grid-cols-[280px_1fr]">
            <div className={`${card} h-fit space-y-3 p-4`}>
              <h2 className="font-bold">Choose seats for</h2>
              {passengers.map((p, i) => (
                <button key={i} onClick={() => setActivePax(i)} className={`flex w-full items-center justify-between rounded-lg border px-3 py-2 text-left text-sm ${activePax === i ? "border-sky-600 bg-sky-50" : "border-slate-200"}`} aria-pressed={activePax === i}>
                  <span>
                    <span className="mr-2 inline-flex h-5 w-5 items-center justify-center rounded-full bg-emerald-500 text-[11px] font-bold text-white">{i + 1}</span>
                    {p.full_name || `Passenger ${i + 1}`}
                  </span>
                  <span className="font-mono font-bold">{seatLabel(flight.id, seats[segIdx]?.[i] ?? null)}</span>
                </button>
              ))}
              <button onClick={autoAssign} className={`${btnSecondary} w-full`}>
                <Wand2 className="h-4 w-4" /> Auto-assign remaining
              </button>
              <p className="text-xs text-slate-500">
                {flight.airline.name} {flight.flight_number} · {flight.aircraft}. Only {cabinLabel(draft.cabin)} seats are selectable. Extra-legroom seats cost 15% more.
              </p>
            </div>
            {mapLoading || !maps[flight.id] ? <Spinner label="Loading seat map..." /> : <SeatMap data={maps[flight.id]} selected={seats[segIdx]} active={activePax} onPick={pickSeat} cabin={draft.cabin} />}
          </div>
          <div className="flex justify-between">
            <button onClick={() => setStep("passengers")} className={btnSecondary}>
              Back
            </button>
            <button
              disabled={!seatsDone}
              onClick={() => {
                setError(null);
                setStep("review");
              }}
              className={btnPrimary}
            >
              {seatsDone ? "Review booking" : "Select a seat for every passenger on every flight"}
            </button>
          </div>
        </div>
      )}

      {step === "review" && (
        <div className="space-y-4">
          <div className={`${card} space-y-3 p-4`}>
            <h2 className="font-bold">Passengers & seats</h2>
            {segments.map((s, i) => (
              <div key={s.id} className="text-sm">
                <p className="font-semibold">
                  {s.flight_number} · {s.origin.code} → {s.destination.code} · {localDate(s.departure_local)}
                </p>
                <ul className="ml-4 list-disc text-slate-600">
                  {passengers.map((p, j) => (
                    <li key={j}>
                      {p.full_name} — seat <span className="font-mono font-bold">{seatLabel(s.id, seats[i][j])}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
            <button onClick={() => setStep("seats")} className="text-sm font-semibold text-sky-700 hover:underline">
              Change seats
            </button>
          </div>

          <div className={`${card} space-y-3 p-4`}>
            <h2 className="flex items-center gap-2 font-bold">
              <BedDouble className="h-4 w-4 text-sky-700" /> Hotel (optional)
            </h2>
            {draft.hotel ? (
              <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                <div>
                  <p className="font-semibold">{draft.hotel.hotel.name}</p>
                  <p className="text-slate-600">
                    {draft.hotel.room.room_type} · {localDate(draft.hotel.check_in + "T00:00")} → {localDate(draft.hotel.check_out + "T00:00")}
                  </p>
                  {draft.hotel.room.quote && <p className="font-semibold">{money(draft.hotel.room.quote.total, draft.hotel.room.quote.currency)}</p>}
                </div>
                <button onClick={() => update({ hotel: null })} className={btnSecondary}>
                  Remove hotel
                </button>
              </div>
            ) : (
              (() => {
                const s = suggestStay();
                return (
                  <Link
                    to={`/hotels?city=${encodeURIComponent(s.city)}&check_in=${s.checkIn}&check_out=${s.checkOut}&rooms=1&guests=${n}&bundle=1`}
                    className={btnSecondary}
                  >
                    Add a stay in {s.city} ({localDate(s.checkIn + "T00:00")} → {localDate(s.checkOut + "T00:00")})
                  </Link>
                );
              })()
            )}
          </div>

          {trips.length > 0 && (
            <div className={`${card} p-4`}>
              <Field label="Add to an existing trip (optional)">
                <select value={draft.tripId ?? ""} onChange={(e) => update({ tripId: e.target.value ? Number(e.target.value) : null })} className={inputCls}>
                  <option value="">Create a new trip</option>
                  {trips.map((t) => (
                    <option key={t.id!} value={t.id!}>
                      {t.title}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-slate-600">Continuing locks your seats{draft.hotel ? " and room" : ""} for 10 minutes while you pay.</p>
            <button onClick={hold} disabled={busy} className={btnPrimary}>
              {busy ? "Holding..." : "Hold & continue to payment"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
