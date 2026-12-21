import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { addDays, today } from "../lib/format";
import { btnPrimary, card, Field, inputCls } from "./ui";

export interface HotelQuery {
  city?: string;
  check_in?: string;
  check_out?: string;
  rooms?: number;
  guests?: number;
  bundle?: boolean;
  trip?: string | null;
}

export default function HotelSearchForm({ initial = {} }: { initial?: HotelQuery }) {
  const nav = useNavigate();
  const [city, setCity] = useState(initial.city ?? "Kathmandu");
  const [checkIn, setCheckIn] = useState(initial.check_in ?? addDays(today(), 7));
  const [checkOut, setCheckOut] = useState(initial.check_out ?? addDays(today(), 10));
  const [rooms, setRooms] = useState(initial.rooms ?? 1);
  const [guests, setGuests] = useState(initial.guests ?? 2);
  const [error, setError] = useState<string | null>(null);

  function submit(e: FormEvent) {
    e.preventDefault();
    if (checkOut <= checkIn) return setError("Check-out must be after check-in.");
    if (guests < rooms) return setError("You need at least one guest per room.");
    setError(null);
    const q = new URLSearchParams({ city, check_in: checkIn, check_out: checkOut, rooms: String(rooms), guests: String(guests) });
    if (initial.bundle) q.set("bundle", "1");
    if (initial.trip) q.set("trip", initial.trip);
    nav(`/hotels?${q}`);
  }

  return (
    <form onSubmit={submit} className={`${card} grid items-end gap-3 p-4 sm:grid-cols-2 lg:grid-cols-[1.4fr_1fr_1fr_auto_auto_auto]`} aria-label="Hotel search">
      <Field label="City or airport code">
        <input required minLength={2} value={city} onChange={(e) => setCity(e.target.value)} placeholder="Pokhara" className={inputCls} />
      </Field>
      <Field label="Check-in">
        <input type="date" required min={today()} value={checkIn} onChange={(e) => setCheckIn(e.target.value)} className={inputCls} />
      </Field>
      <Field label="Check-out">
        <input type="date" required min={addDays(checkIn, 1)} value={checkOut} onChange={(e) => setCheckOut(e.target.value)} className={inputCls} />
      </Field>
      <Field label="Rooms">
        <input type="number" min={1} max={10} value={rooms} onChange={(e) => setRooms(Number(e.target.value))} className={`${inputCls} w-20`} />
      </Field>
      <Field label="Guests">
        <input type="number" min={1} max={40} value={guests} onChange={(e) => setGuests(Number(e.target.value))} className={`${inputCls} w-20`} />
      </Field>
      <button className={`${btnPrimary} py-2.5`}>Search hotels</button>
      {error && <p role="alert" className="text-sm text-rose-700 sm:col-span-full">{error}</p>}
    </form>
  );
}
