import { BedDouble, Users } from "lucide-react";
import { money } from "../lib/format";
import type { Currency, Hotel, RoomOffer } from "../lib/types";
import { btnPrimary, card } from "./ui";

export default function RoomSelector({
  hotel,
  rooms,
  currency,
  onSelect,
  busy,
  actionLabel = "Reserve",
}: {
  hotel: Hotel;
  rooms: RoomOffer[];
  currency: Currency;
  onSelect: (room: RoomOffer) => void;
  busy?: boolean;
  actionLabel?: string;
}) {
  return (
    <div className="space-y-3">
      {rooms.map((r) => {
        const q = r.quote;
        const available = r.available ?? r.total_inventory;
        const disabled = busy || (r.available !== undefined && (available <= 0 || r.fits_party === false));
        return (
          <div key={r.id} className={`${card} flex flex-wrap items-center gap-4 p-4`}>
            <div className="min-w-0 flex-1">
              <h4 className="flex items-center gap-2 font-bold text-slate-900">
                <BedDouble className="h-4 w-4 text-sky-700" /> {r.room_type}
              </h4>
              <p className="text-sm text-slate-600">{r.description}</p>
              <p className="mt-1 flex flex-wrap gap-x-4 text-xs text-slate-500">
                <span>{r.bed_type} bed</span>
                <span className="flex items-center gap-1">
                  <Users className="h-3 w-3" /> up to {r.max_guests} guests
                </span>
                {r.available !== undefined && (
                  <span className={available <= 2 ? "font-semibold text-rose-600" : ""}>
                    {available <= 0 ? "Sold out for these dates" : `${available} room${available > 1 ? "s" : ""} left`}
                  </span>
                )}
                {r.fits_party === false && available > 0 && <span className="text-rose-600">Too small for your party</span>}
              </p>
              <p className="mt-1 text-xs text-emerald-700">{hotel.cancellation_policy}</p>
            </div>
            <div className="text-right">
              {q ? (
                <>
                  <p className="text-xs text-slate-500">
                    {money(q.nightly_rate, currency)} × {q.nights} night{q.nights > 1 ? "s" : ""} × {q.rooms} room{q.rooms > 1 ? "s" : ""}
                  </p>
                  {q.discount > 0 && <p className="text-xs text-emerald-700">Long-stay discount −{money(q.discount, currency)}</p>}
                  <p className="text-xs text-slate-500">Taxes {money(q.taxes, currency)} ({Math.round(hotel.tax_rate * 100)}%)</p>
                  <p className="text-xl font-extrabold">{money(q.total, currency)}</p>
                </>
              ) : (
                <p className="text-xl font-extrabold">{money(r.price_per_night, "USD")}<span className="text-xs font-normal text-slate-500"> / night</span></p>
              )}
              <button disabled={disabled} onClick={() => onSelect(r)} className={`${btnPrimary} mt-2`}>
                {actionLabel}
              </button>
            </div>
          </div>
        );
      })}
    </div>
  );
}
