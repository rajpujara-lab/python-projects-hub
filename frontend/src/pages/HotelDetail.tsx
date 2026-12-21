import { MapPin } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import RoomSelector from "../components/RoomSelector";
import { card, ErrorBox, Field, gradientFor, inputCls, Spinner, Stars } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { useBooking } from "../context/BookingContext";
import { api, qs } from "../lib/api";
import { addDays, localDate, today } from "../lib/format";
import type { CheckoutSession, Hotel, RoomOffer, TripSummary } from "../lib/types";

export default function HotelDetail() {
  const { id } = useParams();
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const { user } = useAuth();
  const { currency, draft, update } = useBooking();
  const checkIn = sp.get("check_in") ?? addDays(today(), 7);
  const checkOut = sp.get("check_out") ?? addDays(today(), 10);
  const rooms = Number(sp.get("rooms") ?? 1);
  const guests = Number(sp.get("guests") ?? 2);
  const bundle = sp.get("bundle") === "1";

  const [hotel, setHotel] = useState<Hotel | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [trips, setTrips] = useState<TripSummary[]>([]);
  const [tripId, setTripId] = useState<string>(sp.get("trip") ?? "");
  const [guestName, setGuestName] = useState(user?.full_name ?? "");

  useEffect(() => {
    api
      .get<Hotel>(`/api/hotels/${id}?${qs({ check_in: checkIn, check_out: checkOut, rooms, guests, currency })}`)
      .then(setHotel)
      .catch((e: Error) => setError(e.message));
  }, [id, checkIn, checkOut, rooms, guests, currency]);

  useEffect(() => {
    if (user && !bundle) api.get<TripSummary[]>("/api/trips").then(setTrips).catch(() => undefined);
    if (user && !guestName) setGuestName(user.full_name);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, bundle]);

  async function reserve(room: RoomOffer) {
    if (!hotel) return;
    if (bundle) {
      update({ hotel: { hotel, room, check_in: checkIn, check_out: checkOut, rooms, guests } });
      return nav("/book?step=review");
    }
    if (!user) return nav("/login", { state: { from: `/hotels/${id}?${sp.toString()}` } });
    setBusy(true);
    setError(null);
    try {
      const session = await api.post<CheckoutSession>("/api/checkout/hold", {
        currency,
        trip_id: tripId ? Number(tripId) : null,
        hotel: { room_id: room.id, check_in: checkIn, check_out: checkOut, rooms_count: rooms, guests, guest_name: guestName || null },
      });
      update({ legs: [], hotel: null });
      nav(`/checkout/${session.id}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (!hotel && !error) return <Spinner />;
  if (!hotel) return <ErrorBox message={error} />;
  const nights = (new Date(checkOut).getTime() - new Date(checkIn).getTime()) / 86400000;

  return (
    <div className="space-y-5">
      <div className={`flex min-h-40 items-end rounded-3xl bg-gradient-to-br ${gradientFor(hotel.id)} p-6 text-white`}>
        <div>
          <Stars n={hotel.star_rating} />
          <h1 className="text-3xl font-extrabold">{hotel.name}</h1>
          <p className="flex items-center gap-1 text-sm opacity-90">
            <MapPin className="h-4 w-4" /> {hotel.address}, {hotel.city}
          </p>
        </div>
      </div>
      <div className="grid gap-5 lg:grid-cols-[1fr_300px]">
        <div className="space-y-4">
          <p className="text-slate-700">{hotel.description}</p>
          <div className="flex flex-wrap gap-2">
            {hotel.amenities.map((a) => (
              <span key={a} className="rounded-full bg-white px-3 py-1 text-xs font-medium text-slate-700 ring-1 ring-slate-200">
                {a}
              </span>
            ))}
          </div>
          <h2 className="text-lg font-bold">
            Rooms · {localDate(checkIn + "T00:00")} → {localDate(checkOut + "T00:00")} ({nights} night{nights > 1 ? "s" : ""}, {rooms} room{rooms > 1 ? "s" : ""}, {guests} guest{guests > 1 ? "s" : ""})
          </h2>
          <ErrorBox message={error} />
          <RoomSelector hotel={hotel} rooms={hotel.rooms} currency={currency} busy={busy} onSelect={reserve} actionLabel={bundle ? "Add to my trip" : "Reserve & continue"} />
        </div>
        {!bundle && user && (
          <aside className={`${card} h-fit space-y-3 p-4`}>
            <h3 className="font-bold">Booking options</h3>
            <Field label="Guest name">
              <input value={guestName} onChange={(e) => setGuestName(e.target.value)} className={inputCls} />
            </Field>
            <Field label="Link to a trip" hint="Attach this stay to an existing trip / PNR, or leave standalone.">
              <select value={tripId} onChange={(e) => setTripId(e.target.value)} className={inputCls}>
                <option value="">Standalone (new trip)</option>
                {trips.map((t) => (
                  <option key={t.id!} value={t.id!}>
                    {t.title}
                  </option>
                ))}
              </select>
            </Field>
          </aside>
        )}
        {bundle && draft.legs.length === 0 && <p className="text-sm text-rose-700">No flights in your draft; this stay will be booked on its own.</p>}
      </div>
    </div>
  );
}
