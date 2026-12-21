import { BedDouble, Pencil, Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { btnPrimary, btnSecondary, card, ErrorBox, Field, inputCls, Modal, Spinner, Stars } from "../../components/ui";
import { api } from "../../lib/api";
import { money } from "../../lib/format";
import type { Hotel, RoomOffer } from "../../lib/types";

interface HotelForm {
  id?: number;
  name: string;
  city: string;
  country: string;
  address: string;
  star_rating: number;
  amenities: string;
  timezone: string;
  description: string;
  tax_rate_pct: number;
  free_cancellation_hours: number;
  is_active: boolean;
}
interface RoomForm {
  id?: number;
  hotel_id: number;
  room_type: string;
  price_per_night: number;
  total_inventory: number;
  max_guests: number;
  bed_type: string;
  description: string;
}

export default function HotelsAdmin() {
  const [hotels, setHotels] = useState<Hotel[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hotelForm, setHotelForm] = useState<HotelForm | null>(null);
  const [roomForm, setRoomForm] = useState<RoomForm | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => api.get<Hotel[]>("/api/admin/hotels").then(setHotels).catch((e: Error) => setError(e.message)), []);
  useEffect(() => {
    void load();
  }, [load]);

  const newHotel = (): HotelForm => ({ name: "", city: "", country: "", address: "", star_rating: 3, amenities: "WiFi, Breakfast included", timezone: "Asia/Kathmandu", description: "", tax_rate_pct: 13, free_cancellation_hours: 48, is_active: true });
  const editHotel = (h: Hotel): HotelForm => ({ id: h.id, name: h.name, city: h.city, country: h.country, address: h.address, star_rating: h.star_rating, amenities: h.amenities.join(", "), timezone: h.timezone, description: h.description, tax_rate_pct: Math.round(h.tax_rate * 1000) / 10, free_cancellation_hours: h.free_cancellation_hours, is_active: h.is_active ?? true });

  async function saveHotel(e: FormEvent) {
    e.preventDefault();
    if (!hotelForm) return;
    setBusy(true);
    setError(null);
    const body = {
      name: hotelForm.name,
      city: hotelForm.city,
      country: hotelForm.country,
      address: hotelForm.address,
      star_rating: hotelForm.star_rating,
      amenities_json: hotelForm.amenities.split(",").map((a) => a.trim()).filter(Boolean),
      timezone: hotelForm.timezone,
      description: hotelForm.description,
      tax_rate: hotelForm.tax_rate_pct / 100,
      free_cancellation_hours: hotelForm.free_cancellation_hours,
      is_active: hotelForm.is_active,
    };
    try {
      if (hotelForm.id) await api.put(`/api/admin/hotels/${hotelForm.id}`, body);
      else await api.post("/api/admin/hotels", body);
      setHotelForm(null);
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function saveRoom(e: FormEvent) {
    e.preventDefault();
    if (!roomForm) return;
    setBusy(true);
    setError(null);
    const { id, hotel_id, ...body } = roomForm;
    try {
      if (id) await api.put(`/api/admin/rooms/${id}`, body);
      else await api.post(`/api/admin/hotels/${hotel_id}/rooms`, body);
      setRoomForm(null);
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function del(path: string, label: string) {
    if (!window.confirm(`Delete ${label}?`)) return;
    setError(null);
    try {
      await api.del(path);
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  if (!hotels) return <Spinner />;
  const hf = hotelForm;
  const setH = (patch: Partial<HotelForm>) => setHotelForm((f) => (f ? { ...f, ...patch } : f));
  const setR = (patch: Partial<RoomForm>) => setRoomForm((f) => (f ? { ...f, ...patch } : f));

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-bold">Hotels ({hotels.length})</h2>
        <button onClick={() => { setError(null); setHotelForm(newHotel()); }} className={btnPrimary}>
          <Plus className="h-4 w-4" /> New hotel
        </button>
      </div>
      {!hotelForm && !roomForm && <ErrorBox message={error} />}
      <div className="grid gap-4 lg:grid-cols-2">
        {hotels.map((h) => (
          <article key={h.id} className={`${card} p-4 ${h.is_active === false ? "opacity-60" : ""}`}>
            <div className="flex items-start justify-between gap-2">
              <div>
                <h3 className="font-bold">
                  {h.name} {h.is_active === false && <span className="text-xs font-normal text-rose-600">(inactive)</span>}
                </h3>
                <Stars n={h.star_rating} />
                <p className="text-xs text-slate-500">
                  {h.city}, {h.country} · tax {Math.round(h.tax_rate * 100)}%
                </p>
              </div>
              <div className="flex">
                <button aria-label={`Edit ${h.name}`} onClick={() => { setError(null); setHotelForm(editHotel(h)); }} className="rounded-full p-1.5 text-slate-500 hover:bg-slate-100">
                  <Pencil className="h-4 w-4" />
                </button>
                <button aria-label={`Delete ${h.name}`} onClick={() => del(`/api/admin/hotels/${h.id}`, h.name)} className="rounded-full p-1.5 text-slate-500 hover:bg-rose-50 hover:text-rose-600">
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            </div>
            <ul className="mt-3 divide-y text-sm">
              {h.rooms.map((r: RoomOffer) => (
                <li key={r.id} className="flex items-center justify-between gap-2 py-1.5">
                  <span className="flex items-center gap-2">
                    <BedDouble className="h-4 w-4 text-slate-400" /> {r.room_type}
                    <span className="text-xs text-slate-500">
                      ×{r.total_inventory} · {r.max_guests} guests
                    </span>
                  </span>
                  <span className="flex items-center gap-1">
                    <span className="font-semibold">{money(r.price_per_night, "USD")}</span>
                    <button aria-label={`Edit room ${r.room_type}`} onClick={() => { setError(null); setRoomForm({ id: r.id, hotel_id: h.id, room_type: r.room_type, price_per_night: r.price_per_night, total_inventory: r.total_inventory, max_guests: r.max_guests, bed_type: r.bed_type, description: r.description }); }} className="rounded-full p-1 text-slate-500 hover:bg-slate-100">
                      <Pencil className="h-3.5 w-3.5" />
                    </button>
                    <button aria-label={`Delete room ${r.room_type}`} onClick={() => del(`/api/admin/rooms/${r.id}`, r.room_type)} className="rounded-full p-1 text-slate-500 hover:bg-rose-50 hover:text-rose-600">
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </span>
                </li>
              ))}
            </ul>
            <button onClick={() => { setError(null); setRoomForm({ hotel_id: h.id, room_type: "", price_per_night: 60, total_inventory: 5, max_guests: 2, bed_type: "Queen", description: "" }); }} className="mt-2 text-sm font-semibold text-sky-700 hover:underline">
              + Add room type
            </button>
          </article>
        ))}
      </div>

      {hf && (
        <Modal title={hf.id ? "Edit hotel" : "New hotel"} onClose={() => setHotelForm(null)}>
          <form onSubmit={saveHotel} className="space-y-3">
            <ErrorBox message={error} />
            <div className="grid grid-cols-2 gap-3">
              <Field label="Name"><input required value={hf.name} onChange={(e) => setH({ name: e.target.value })} className={inputCls} /></Field>
              <Field label="Stars">
                <select value={hf.star_rating} onChange={(e) => setH({ star_rating: Number(e.target.value) })} className={inputCls}>
                  {[1, 2, 3, 4, 5].map((n) => <option key={n}>{n}</option>)}
                </select>
              </Field>
              <Field label="City"><input required value={hf.city} onChange={(e) => setH({ city: e.target.value })} className={inputCls} /></Field>
              <Field label="Country"><input value={hf.country} onChange={(e) => setH({ country: e.target.value })} className={inputCls} /></Field>
              <Field label="Address"><input required value={hf.address} onChange={(e) => setH({ address: e.target.value })} className={inputCls} /></Field>
              <Field label="Time zone"><input value={hf.timezone} onChange={(e) => setH({ timezone: e.target.value })} className={inputCls} /></Field>
              <Field label="Tax rate (%)"><input type="number" min={0} max={100} step="0.5" value={hf.tax_rate_pct} onChange={(e) => setH({ tax_rate_pct: Number(e.target.value) })} className={inputCls} /></Field>
              <Field label="Free cancellation (hours)"><input type="number" min={0} value={hf.free_cancellation_hours} onChange={(e) => setH({ free_cancellation_hours: Number(e.target.value) })} className={inputCls} /></Field>
            </div>
            <Field label="Amenities (comma separated)"><input value={hf.amenities} onChange={(e) => setH({ amenities: e.target.value })} className={inputCls} /></Field>
            <Field label="Description"><textarea rows={2} value={hf.description} onChange={(e) => setH({ description: e.target.value })} className={inputCls} /></Field>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={hf.is_active} onChange={(e) => setH({ is_active: e.target.checked })} /> Active (bookable)</label>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setHotelForm(null)} className={btnSecondary}>Cancel</button>
              <button disabled={busy} className={btnPrimary}>{busy ? "Saving..." : "Save hotel"}</button>
            </div>
          </form>
        </Modal>
      )}

      {roomForm && (
        <Modal title={roomForm.id ? "Edit room type" : "New room type"} onClose={() => setRoomForm(null)}>
          <form onSubmit={saveRoom} className="space-y-3">
            <ErrorBox message={error} />
            <div className="grid grid-cols-2 gap-3">
              <Field label="Room type"><input required value={roomForm.room_type} onChange={(e) => setR({ room_type: e.target.value })} className={inputCls} /></Field>
              <Field label="Bed type"><input value={roomForm.bed_type} onChange={(e) => setR({ bed_type: e.target.value })} className={inputCls} /></Field>
              <Field label="Nightly rate (USD)"><input type="number" required min={1} step="0.01" value={roomForm.price_per_night} onChange={(e) => setR({ price_per_night: Number(e.target.value) })} className={inputCls} /></Field>
              <Field label="Rooms in inventory"><input type="number" required min={1} value={roomForm.total_inventory} onChange={(e) => setR({ total_inventory: Number(e.target.value) })} className={inputCls} /></Field>
              <Field label="Max guests"><input type="number" required min={1} max={12} value={roomForm.max_guests} onChange={(e) => setR({ max_guests: Number(e.target.value) })} className={inputCls} /></Field>
            </div>
            <Field label="Description"><input value={roomForm.description} onChange={(e) => setR({ description: e.target.value })} className={inputCls} /></Field>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setRoomForm(null)} className={btnSecondary}>Cancel</button>
              <button disabled={busy} className={btnPrimary}>{busy ? "Saving..." : "Save room"}</button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
