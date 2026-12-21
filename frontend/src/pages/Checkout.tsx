import { CreditCard, Lock, Wallet } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import CheckoutTimer from "../components/CheckoutTimer";
import { btnPrimary, btnSecondary, card, Empty, ErrorBox, Field, inputCls, Spinner } from "../components/ui";
import { useBooking } from "../context/BookingContext";
import { ApiError, api } from "../lib/api";
import { cabinLabel, clock, localDate, money, uuid } from "../lib/format";
import type { CheckoutSession } from "../lib/types";

export default function Checkout() {
  const { id } = useParams();
  const nav = useNavigate();
  const { reset } = useBooking();
  const [session, setSession] = useState<CheckoutSession | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [fatal, setFatal] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [method, setMethod] = useState<"CARD" | "WALLET">("CARD");
  const [card_, setCard] = useState({ number: "4242 4242 4242 4242", expiry: "12/39", cvc: "123", holder: "" });
  const [wallet, setWallet] = useState({ provider: "PAYPAL", id: "" });
  const keyRef = useRef(uuid());

  const load = useCallback(async () => {
    try {
      setSession(await api.get<CheckoutSession>(`/api/checkout/${id}`));
    } catch (e) {
      setFatal((e as Error).message);
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (session && session.currency === "NPR") setWallet((w) => ({ ...w, provider: "ESEWA" }));
  }, [session?.currency]);

  async function pay(e: FormEvent) {
    e.preventDefault();
    if (!session) return;
    setBusy(true);
    setError(null);
    const body =
      method === "CARD"
        ? { idempotency_key: keyRef.current, method, card_number: card_.number, card_expiry: card_.expiry, card_cvc: card_.cvc, card_holder: card_.holder || null }
        : { idempotency_key: keyRef.current, method, wallet_provider: wallet.provider, wallet_id: wallet.id };
    try {
      const r = await api.post<{ trip_id: number }>(`/api/checkout/${session.id}/pay`, body);
      reset();
      nav(`/trips/${r.trip_id}?booked=1`);
    } catch (err) {
      const ae = err as ApiError;
      setError(ae.message);
      if (ae.status === 402) keyRef.current = uuid(); // a declined attempt is final for its key; retry with a fresh one
      if (ae.status === 410 || ae.status === 409) void load();
    } finally {
      setBusy(false);
    }
  }

  async function release() {
    if (!session) return;
    await api.post(`/api/checkout/${session.id}/release`).catch(() => undefined);
    nav("/");
  }

  if (fatal) return <ErrorBox message={fatal} />;
  if (!session) return <Spinner />;

  if (session.status === "COMPLETED") {
    return (
      <Empty title="This booking is already paid">
        <Link to={`/trips/${session.trip_id}`} className="font-semibold text-sky-700 hover:underline">
          View your trip
        </Link>
      </Empty>
    );
  }
  if (session.status !== "HELD") {
    return (
      <Empty title={session.status === "EXPIRED" ? "Your 10-minute hold has expired" : "This checkout was released"}>
        Your seats and rooms were released so others can book them. No payment was taken.
        <div className="mt-4">
          <Link to="/" className={btnPrimary}>
            Search again
          </Link>
        </div>
      </Empty>
    );
  }

  const p = session.pricing;
  const cur = session.currency;
  return (
    <div className="mx-auto grid max-w-5xl gap-5 lg:grid-cols-[1fr_380px]">
      <div className="space-y-4 lg:col-span-2">
        <CheckoutTimer secondsRemaining={session.seconds_remaining} onExpire={load} />
      </div>

      <div className="space-y-4">
        {session.segments.map((s) => (
          <div key={s.flight.id} className={`${card} p-4`}>
            <p className="font-bold">
              {s.flight.airline.name} {s.flight.flight_number} · {s.flight.origin.code} → {s.flight.destination.code}
            </p>
            <p className="text-sm text-slate-600">
              {localDate(s.flight.departure_local)} · {clock(s.flight.departure_local)} → {clock(s.flight.arrival_local)} (local)
            </p>
            <ul className="mt-2 divide-y text-sm">
              {s.seats.map((seat) => (
                <li key={seat.seat_id} className="flex justify-between py-1">
                  <span>
                    {seat.passenger} · seat <span className="font-mono font-bold">{seat.seat_number}</span> ({cabinLabel(seat.cabin_class)}
                    {seat.is_extra_legroom ? ", extra legroom" : ""})
                  </span>
                  <span>{money(seat.fare, cur)}</span>
                </li>
              ))}
            </ul>
          </div>
        ))}
        {session.hotel && (
          <div className={`${card} p-4 text-sm`}>
            <p className="font-bold">{session.hotel.hotel.name}</p>
            <p className="text-slate-600">
              {session.hotel.room.room_type} × {session.hotel.rooms_count} · {localDate(session.hotel.check_in + "T00:00")} → {localDate(session.hotel.check_out + "T00:00")} · {p.hotel?.nights} night(s)
            </p>
            <p className="mt-1 text-xs text-emerald-700">{session.hotel.hotel.cancellation_policy}</p>
          </div>
        )}

        <form onSubmit={pay} className={`${card} space-y-4 p-4`}>
          <h2 className="flex items-center gap-2 font-bold">
            <Lock className="h-4 w-4 text-sky-700" /> Payment (simulated)
          </h2>
          <div className="flex gap-2" role="tablist">
            {(["CARD", "WALLET"] as const).map((m) => (
              <button key={m} type="button" role="tab" aria-selected={method === m} onClick={() => setMethod(m)} className={`flex items-center gap-2 rounded-lg border px-4 py-2 text-sm font-semibold ${method === m ? "border-sky-600 bg-sky-50 text-sky-800" : "border-slate-200 text-slate-600"}`}>
                {m === "CARD" ? <CreditCard className="h-4 w-4" /> : <Wallet className="h-4 w-4" />} {m === "CARD" ? "Card" : "Wallet"}
              </button>
            ))}
          </div>
          {method === "CARD" ? (
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Card number">
                <input inputMode="numeric" autoComplete="cc-number" required value={card_.number} onChange={(e) => setCard({ ...card_, number: e.target.value.replace(/[^\d ]/g, "").slice(0, 23) })} className={inputCls} />
              </Field>
              <Field label="Name on card">
                <input autoComplete="cc-name" value={card_.holder} onChange={(e) => setCard({ ...card_, holder: e.target.value })} className={inputCls} />
              </Field>
              <Field label="Expiry (MM/YY)">
                <input required placeholder="12/39" pattern="(0[1-9]|1[0-2])/\d{2}" autoComplete="cc-exp" value={card_.expiry} onChange={(e) => setCard({ ...card_, expiry: e.target.value })} className={inputCls} />
              </Field>
              <Field label="CVC">
                <input required inputMode="numeric" pattern="\d{3,4}" autoComplete="cc-csc" value={card_.cvc} onChange={(e) => setCard({ ...card_, cvc: e.target.value.replace(/\D/g, "").slice(0, 4) })} className={inputCls} />
              </Field>
              <p className="text-xs text-slate-500 sm:col-span-2">
                Test cards: <code>4242 4242 4242 4242</code> succeeds · <code>4000 0000 0000 0002</code> declined · <code>4000 0000 0000 9995</code> insufficient funds.
              </p>
            </div>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Wallet">
                <select value={wallet.provider} onChange={(e) => setWallet({ ...wallet, provider: e.target.value })} className={inputCls}>
                  <option value="ESEWA">eSewa (NPR only)</option>
                  <option value="KHALTI">Khalti (NPR only)</option>
                  <option value="PAYPAL">PayPal</option>
                  <option value="APPLE_PAY">Apple Pay</option>
                </select>
              </Field>
              <Field label="Wallet ID / phone / email" hint='Use an id containing "fail" to simulate insufficient balance.'>
                <input required value={wallet.id} onChange={(e) => setWallet({ ...wallet, id: e.target.value })} className={inputCls} />
              </Field>
            </div>
          )}
          <ErrorBox message={error} />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <button type="button" onClick={release} className={btnSecondary}>
              Cancel & release hold
            </button>
            <button disabled={busy} className={btnPrimary}>
              {busy ? "Processing..." : `Pay ${money(session.total_amount, cur)}`}
            </button>
          </div>
        </form>
      </div>

      <aside className={`${card} h-fit space-y-2 p-4 text-sm lg:sticky lg:top-20`}>
        <h2 className="font-bold">Price summary</h2>
        {session.segments.length > 0 && (
          <>
            <Row l="Flight fares" r={money(p.flight_fares, cur)} />
            <Row l="Taxes & airport fees" r={money(p.flight_taxes, cur)} />
          </>
        )}
        {p.hotel && (
          <>
            <Row l={`Hotel ${money(p.hotel.nightly_rate, cur)} × ${p.hotel.nights} × ${p.hotel.rooms}`} r={money(p.hotel.subtotal, cur)} />
            {p.hotel.discount > 0 && <Row l="Long-stay discount" r={`−${money(p.hotel.discount, cur)}`} />}
            <Row l="Hotel taxes" r={money(p.hotel.taxes, cur)} />
          </>
        )}
        <div className="flex justify-between border-t pt-2 text-lg font-extrabold">
          <span>Total</span>
          <span>{money(session.total_amount, cur)}</span>
        </div>
      </aside>
    </div>
  );
}

function Row({ l, r }: { l: string; r: string }) {
  return (
    <div className="flex justify-between text-slate-600">
      <span>{l}</span>
      <span className="font-medium text-slate-900">{r}</span>
    </div>
  );
}
