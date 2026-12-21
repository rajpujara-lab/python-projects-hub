import { AlertTriangle, CalendarDays, Check, Copy, Download, FileText, Link2, Pencil, Plane, Plus, Share2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import SeatMap from "../components/SeatMap";
import Timeline from "../components/Timeline";
import { btnDanger, btnPrimary, btnSecondary, card, ErrorBox, Modal, Spinner, StatusBadge, SuccessBox } from "../components/ui";
import { api } from "../lib/api";
import { cabinLabel, clock, localDate, money } from "../lib/format";
import type { BookedPassenger, FlightBooking, HotelBooking, RefundQuote, SeatMapData, TripDetail as Trip } from "../lib/types";

type Tab = "timeline" | "bookings";

export default function TripDetail() {
  const { id } = useParams();
  const [sp] = useSearchParams();
  const [trip, setTrip] = useState<Trip | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("timeline");
  const [copied, setCopied] = useState(false);
  const [cancelTarget, setCancelTarget] = useState<{ kind: "flights" | "hotels"; id: number; label: string } | null>(null);
  const [seatTarget, setSeatTarget] = useState<{ booking: FlightBooking; flightId: number; pax: BookedPassenger } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setTrip(await api.get<Trip>(`/api/trips/${id}`));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [id]);

  useEffect(() => {
    void load();
    const t = setInterval(load, 10000); // status simulator updates show up without a reload
    return () => clearInterval(t);
  }, [load]);

  if (error && !trip) return <ErrorBox message={error} />;
  if (!trip) return <Spinner />;

  const shareUrl = trip.share_token ? `${window.location.origin}/shared/${trip.share_token}` : "";

  async function rename() {
    const title = window.prompt("Trip name", trip!.title);
    if (title && title.trim().length >= 2) {
      await api.patch(`/api/trips/${id}`, { title: title.trim() }).then(load).catch((e: Error) => setError(e.message));
    }
  }

  async function share(enabled: boolean, regenerate = false) {
    try {
      await api.post(`/api/trips/${id}/share`, { enabled, regenerate });
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function copy() {
    await navigator.clipboard.writeText(shareUrl);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  const dl = (path: string, name: string) => api.download(path, name).catch((e: Error) => setError(e.message));

  return (
    <div className="space-y-5">
      {sp.get("booked") === "1" && (
        <SuccessBox>
          <p className="font-semibold">Payment successful — your booking is confirmed!</p>
          <p>Download your e-ticket or hotel voucher from the Bookings tab. We'll alert you here if your flight status changes.</p>
        </SuccessBox>
      )}
      {notice && <SuccessBox>{notice}</SuccessBox>}
      <ErrorBox message={error} />

      <header className={`${card} space-y-3 p-5`}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-2xl font-extrabold">{trip.title}</h1>
              <button onClick={rename} aria-label="Rename trip" className="rounded-full p-1.5 text-slate-500 hover:bg-slate-100">
                <Pencil className="h-4 w-4" />
              </button>
              <StatusBadge status={trip.status} />
            </div>
            {trip.start_local && (
              <p className="mt-1 text-sm text-slate-600">
                {localDate(trip.start_local)} → {trip.end_local ? localDate(trip.end_local) : ""} · {trip.flight_count} flight{trip.flight_count !== 1 ? "s" : ""} · {trip.hotel_count} stay{trip.hotel_count !== 1 ? "s" : ""}
              </p>
            )}
          </div>
          <div className="flex flex-wrap gap-2">
            <button onClick={() => dl(`/api/trips/${id}/calendar.ics`, `trip-${id}.ics`)} className={btnSecondary}>
              <CalendarDays className="h-4 w-4" /> Add to calendar (.ics)
            </button>
            <Link to={`/hotels?trip=${id}`} className={btnSecondary}>
              <Plus className="h-4 w-4" /> Add hotel
            </Link>
          </div>
        </div>

        <div className="rounded-xl bg-slate-50 p-3 text-sm">
          <div className="flex flex-wrap items-center gap-3">
            <span className="flex items-center gap-2 font-semibold">
              <Share2 className="h-4 w-4 text-sky-700" /> Share read-only itinerary
            </span>
            <label className="relative inline-flex cursor-pointer items-center">
              <input type="checkbox" role="switch" aria-label="Enable share link" checked={trip.is_shared} onChange={(e) => share(e.target.checked)} className="peer sr-only" />
              <span className="h-6 w-11 rounded-full bg-slate-300 transition peer-checked:bg-sky-600 peer-focus-visible:ring-2 peer-focus-visible:ring-sky-300" />
              <span className="absolute left-0.5 top-0.5 h-5 w-5 rounded-full bg-white transition peer-checked:translate-x-5" />
            </label>
          </div>
          {trip.is_shared && (
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <Link2 className="h-4 w-4 text-slate-500" />
              <input readOnly value={shareUrl} onFocus={(e) => e.target.select()} aria-label="Share link" className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-2 py-1 font-mono text-xs" />
              <button onClick={copy} className={btnSecondary}>
                {copied ? <Check className="h-4 w-4 text-emerald-600" /> : <Copy className="h-4 w-4" />} {copied ? "Copied" : "Copy"}
              </button>
              <button onClick={() => window.confirm("Generate a new link? The old link will stop working.") && share(true, true)} className="text-xs font-semibold text-slate-500 hover:text-rose-600">
                Revoke & regenerate
              </button>
            </div>
          )}
        </div>
      </header>

      {trip.alerts.length > 0 && (
        <section aria-label="Flight alerts" className="space-y-2">
          {trip.alerts.map((a) => (
            <div key={a.flight_id} className="flex items-center gap-2 rounded-xl border border-amber-300 bg-amber-50 px-4 py-2 text-sm text-amber-900">
              <AlertTriangle className="h-4 w-4 shrink-0" /> {a.message}
            </div>
          ))}
        </section>
      )}

      <div className="flex gap-2" role="tablist">
        {(["timeline", "bookings"] as Tab[]).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)} className={`rounded-full px-5 py-1.5 text-sm font-semibold capitalize ${tab === t ? "bg-sky-700 text-white" : "bg-white text-slate-700 ring-1 ring-slate-200"}`}>
            {t}
          </button>
        ))}
      </div>

      {tab === "timeline" ? (
        <Timeline events={trip.timeline} />
      ) : (
        <div className="space-y-4">
          {trip.flight_bookings.map((b) => (
            <FlightBookingCard
              key={b.id}
              b={b}
              onDownload={() => dl(`/api/bookings/flights/${b.id}/eticket.pdf`, `eticket-${b.pnr}.pdf`)}
              onCancel={() => setCancelTarget({ kind: "flights", id: b.id, label: `flight booking ${b.pnr}` })}
              onSeat={(flightId, pax) => setSeatTarget({ booking: b, flightId, pax })}
            />
          ))}
          {trip.hotel_bookings.map((b) => (
            <HotelBookingCard
              key={b.id}
              b={b}
              onDownload={() => dl(`/api/bookings/hotels/${b.id}/voucher.pdf`, `voucher-${b.confirmation_code}.pdf`)}
              onCancel={() => setCancelTarget({ kind: "hotels", id: b.id, label: `${b.hotel.name} (${b.confirmation_code})` })}
            />
          ))}
          {trip.flight_bookings.length + trip.hotel_bookings.length === 0 && <p className="text-sm text-slate-500">No bookings yet.</p>}
        </div>
      )}

      {cancelTarget && (
        <CancelModal
          target={cancelTarget}
          onClose={() => setCancelTarget(null)}
          onDone={(msg) => {
            setCancelTarget(null);
            setNotice(msg);
            void load();
          }}
        />
      )}
      {seatTarget && (
        <SeatChangeModal
          target={seatTarget}
          onClose={() => setSeatTarget(null)}
          onDone={() => {
            setSeatTarget(null);
            setNotice("Seat changed.");
            void load();
          }}
        />
      )}
    </div>
  );
}

function FlightBookingCard({ b, onDownload, onCancel, onSeat }: { b: FlightBooking; onDownload: () => void; onCancel: () => void; onSeat: (flightId: number, p: BookedPassenger) => void }) {
  const cancelled = b.status === "CANCELLED";
  return (
    <article className={`${card} p-4 ${cancelled ? "opacity-70" : ""}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-3">
          <Plane className="h-5 w-5 text-sky-700" />
          <div>
            <p className="text-xs uppercase text-slate-500">Booking reference (PNR)</p>
            <p className="font-mono text-2xl font-extrabold tracking-widest">{b.pnr}</p>
          </div>
          <StatusBadge status={b.status} />
        </div>
        <div className="text-right text-sm">
          <p className="font-bold">{money(b.total_amount, b.currency)}</p>
          {cancelled && <p className="text-emerald-700">Refunded {money(b.refund_amount, b.currency)}</p>}
        </div>
      </div>
      <div className="mt-3 space-y-3">
        {b.segments.map((s) => (
          <div key={s.flight.id} className="rounded-xl border border-slate-200 p-3 text-sm">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
              <span className="font-bold">
                {s.flight.origin.code} → {s.flight.destination.code}
              </span>
              <span>{s.flight.airline.name} {s.flight.flight_number}</span>
              <span className="text-slate-600">
                {localDate(s.flight.departure_local)} {clock(s.flight.estimated_departure_local)} → {clock(s.flight.estimated_arrival_local)}
              </span>
              <StatusBadge status={s.flight.status} delay={s.flight.delay_minutes} />
              {s.flight.gate && <span className="text-xs text-slate-500">Gate {s.flight.gate}</span>}
            </div>
            <table className="mt-2 w-full text-left text-xs">
              <thead className="text-slate-500">
                <tr>
                  <th className="py-1">Passenger</th>
                  <th>Seat</th>
                  <th>Cabin</th>
                  <th>E-ticket no.</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {s.passengers.map((p) => (
                  <tr key={p.row_id} className="border-t">
                    <td className="py-1 font-medium">{p.full_name}</td>
                    <td className="font-mono font-bold">{p.seat_number}</td>
                    <td>{cabinLabel(p.cabin_class)}</td>
                    <td className="font-mono">{p.ticket_number}</td>
                    <td className="text-right">
                      {!cancelled && (
                        <button onClick={() => onSeat(s.flight.id, p)} className="font-semibold text-sky-700 hover:underline">
                          Change seat
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <button onClick={onDownload} className={btnPrimary}>
          <Download className="h-4 w-4" /> E-ticket (PDF)
        </button>
        {!cancelled && (
          <button onClick={onCancel} className={btnSecondary}>
            Cancel booking
          </button>
        )}
      </div>
    </article>
  );
}

function HotelBookingCard({ b, onDownload, onCancel }: { b: HotelBooking; onDownload: () => void; onCancel: () => void }) {
  const cancelled = b.status === "CANCELLED";
  return (
    <article className={`${card} p-4 ${cancelled ? "opacity-70" : ""}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="flex items-center gap-2">
            <h3 className="text-lg font-bold">{b.hotel.name}</h3>
            <StatusBadge status={b.status} />
          </div>
          <p className="text-sm text-slate-600">
            {b.hotel.address}, {b.hotel.city}
          </p>
          <p className="mt-1 text-sm">
            {b.rooms_count} × {b.room.room_type} · {localDate(b.check_in + "T00:00")} → {localDate(b.check_out + "T00:00")} ({b.nights} night{b.nights > 1 ? "s" : ""}) · {b.guests} guest{b.guests > 1 ? "s" : ""}
          </p>
          <p className="text-xs text-slate-500">
            Confirmation <span className="font-mono font-bold">{b.confirmation_code}</span> · {b.guest_name}
          </p>
        </div>
        <div className="text-right text-sm">
          <p className="font-bold">{money(b.total_amount, b.currency)}</p>
          {cancelled && <p className="text-emerald-700">Refunded {money(b.refund_amount, b.currency)}</p>}
        </div>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <button onClick={onDownload} className={btnPrimary}>
          <FileText className="h-4 w-4" /> Voucher (PDF)
        </button>
        {!cancelled && (
          <button onClick={onCancel} className={btnSecondary}>
            Cancel booking
          </button>
        )}
      </div>
    </article>
  );
}

function CancelModal({ target, onClose, onDone }: { target: { kind: "flights" | "hotels"; id: number; label: string }; onClose: () => void; onDone: (msg: string) => void }) {
  const [quote, setQuote] = useState<RefundQuote | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.get<RefundQuote>(`/api/bookings/${target.kind}/${target.id}/cancel-quote`).then(setQuote).catch((e: Error) => setError(e.message));
  }, [target]);

  async function confirm() {
    setBusy(true);
    try {
      const r = await api.post<{ refund: RefundQuote }>(`/api/bookings/${target.kind}/${target.id}/cancel`);
      onDone(`Cancelled. Refund of ${money(r.refund.refund_amount, r.refund.currency)} is on its way.`);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <Modal title={`Cancel ${target.label}?`} onClose={onClose}>
      <div className="space-y-3 text-sm">
        <ErrorBox message={error} />
        {!quote && !error && <Spinner />}
        {quote && (
          <div className="rounded-xl bg-slate-50 p-3">
            <p className="text-slate-600">{quote.rule}</p>
            <p className="mt-2 flex justify-between">
              <span>Cancellation fee</span>
              <span className="font-semibold">{money(quote.fee, quote.currency)}</span>
            </p>
            <p className="flex justify-between text-lg font-extrabold text-emerald-700">
              <span>Refund ({quote.refundable_percent}%)</span>
              <span>{money(quote.refund_amount, quote.currency)}</span>
            </p>
          </div>
        )}
        <div className="flex justify-end gap-2">
          <button onClick={onClose} className={btnSecondary}>
            Keep booking
          </button>
          <button disabled={!quote || busy} onClick={confirm} className={btnDanger}>
            {busy ? "Cancelling..." : "Confirm cancellation"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

function SeatChangeModal({ target, onClose, onDone }: { target: { booking: FlightBooking; flightId: number; pax: BookedPassenger }; onClose: () => void; onDone: () => void }) {
  const [map, setMap] = useState<SeatMapData | null>(null);
  const [choice, setChoice] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.get<SeatMapData>(`/api/flights/${target.flightId}/seats`).then(setMap).catch((e: Error) => setError(e.message));
  }, [target]);

  async function save() {
    if (!choice) return;
    setBusy(true);
    try {
      await api.post(`/api/bookings/flights/${target.booking.id}/change-seat`, { passenger_row_id: target.pax.row_id, seat_id: choice });
      onDone();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <Modal title={`Change seat for ${target.pax.full_name}`} onClose={onClose} wide>
      <p className="mb-3 text-sm text-slate-600">
        Current seat <span className="font-mono font-bold">{target.pax.seat_number}</span>. You can move to another seat in the same cabin and fare class.
      </p>
      <ErrorBox message={error} />
      {!map ? (
        <Spinner />
      ) : (
        <div className="max-h-[60vh] overflow-y-auto">
          <SeatMap
            data={map}
            selected={[choice]}
            active={0}
            cabin={target.pax.cabin_class}
            currentSeatId={target.pax.seat_id}
            onPick={(seatId, already) => setChoice(already ? null : seatId)}
          />
        </div>
      )}
      <div className="mt-4 flex justify-end gap-2">
        <button onClick={onClose} className={btnSecondary}>
          Close
        </button>
        <button disabled={!choice || busy} onClick={save} className={btnPrimary}>
          {busy ? "Saving..." : "Confirm new seat"}
        </button>
      </div>
    </Modal>
  );
}
