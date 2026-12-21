import { MapPin } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import HotelSearchForm from "../components/HotelSearchForm";
import { card, Empty, ErrorBox, gradientFor, inputCls, Spinner, Stars } from "../components/ui";
import { useBooking } from "../context/BookingContext";
import { api, qs } from "../lib/api";
import { addDays, localDate, money, today } from "../lib/format";
import type { Hotel, HotelSearchResponse } from "../lib/types";

const AMENITIES = ["WiFi", "Pool", "Spa", "Breakfast included", "Airport shuttle", "Restaurant"];

export default function HotelResults() {
  const [sp] = useSearchParams();
  const { currency } = useBooking();
  const city = sp.get("city");
  const checkIn = sp.get("check_in") ?? addDays(today(), 7);
  const checkOut = sp.get("check_out") ?? addDays(today(), 10);
  const rooms = Number(sp.get("rooms") ?? 1);
  const guests = Number(sp.get("guests") ?? 2);
  const bundle = sp.get("bundle") === "1";
  const trip = sp.get("trip");

  const [minStars, setMinStars] = useState("");
  const [maxPrice, setMaxPrice] = useState("");
  const [sort, setSort] = useState("price");
  const [amenities, setAmenities] = useState<string[]>([]);
  const [data, setData] = useState<HotelSearchResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!city) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    const t = setTimeout(() => {
      api
        .get<HotelSearchResponse>(
          `/api/hotels/search?${qs({ city, check_in: checkIn, check_out: checkOut, rooms, guests, currency, sort, min_stars: minStars, max_price: maxPrice, amenities: amenities.join(",") })}`,
        )
        .then((r) => !cancelled && setData(r))
        .catch((e: Error) => !cancelled && (setError(e.message), setData(null)))
        .finally(() => !cancelled && setLoading(false));
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [city, checkIn, checkOut, rooms, guests, currency, sort, minStars, maxPrice, amenities]);

  const detailQuery = (h: Hotel) =>
    `/hotels/${h.id}?${qs({ check_in: checkIn, check_out: checkOut, rooms, guests, bundle: bundle ? 1 : undefined, trip })}`;

  return (
    <div className="space-y-5">
      <HotelSearchForm initial={{ city: city ?? undefined, check_in: checkIn, check_out: checkOut, rooms, guests, bundle, trip }} />
      {bundle && <p className="rounded-lg bg-sky-50 px-3 py-2 text-sm text-sky-900">Adding a hotel to your flight booking: pick a stay and we'll take you back to review.</p>}
      {!city ? (
        <Empty title="Where are you staying?">Search a city such as Kathmandu, Pokhara, Lukla, Dubai or London.</Empty>
      ) : (
        <div className="grid gap-5 lg:grid-cols-[250px_1fr]">
          <aside className={`${card} space-y-4 p-4 text-sm`} aria-label="Filters">
            <label className="block">
              <span className="mb-1 block font-medium">Sort by</span>
              <select value={sort} onChange={(e) => setSort(e.target.value)} className={inputCls}>
                <option value="price">Lowest price</option>
                <option value="rating">Star rating</option>
                <option value="name">Name</option>
              </select>
            </label>
            <label className="block">
              <span className="mb-1 block font-medium">Minimum stars</span>
              <select value={minStars} onChange={(e) => setMinStars(e.target.value)} className={inputCls}>
                <option value="">Any</option>
                {[2, 3, 4, 5].map((n) => (
                  <option key={n} value={n}>
                    {n}+ stars
                  </option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="mb-1 block font-medium">Max nightly rate ({currency})</span>
              <input type="number" min={0} value={maxPrice} onChange={(e) => setMaxPrice(e.target.value)} className={inputCls} />
            </label>
            <fieldset>
              <legend className="mb-1 font-medium">Amenities</legend>
              {AMENITIES.map((a) => (
                <label key={a} className="flex items-center gap-2 py-0.5">
                  <input type="checkbox" checked={amenities.includes(a)} onChange={() => setAmenities((l) => (l.includes(a) ? l.filter((x) => x !== a) : [...l, a]))} /> {a}
                </label>
              ))}
            </fieldset>
          </aside>
          <section className="space-y-4" aria-live="polite">
            <ErrorBox message={error} />
            {loading && <Spinner label="Checking availability..." />}
            {!loading && data && (
              <>
                <p className="text-sm text-slate-600">
                  {data.results.length} hotel{data.results.length !== 1 ? "s" : ""} in {city} · {localDate(checkIn + "T00:00")} → {localDate(checkOut + "T00:00")} ({data.nights} night{data.nights > 1 ? "s" : ""})
                </p>
                {data.results.length === 0 && <Empty title="No availability">No rooms are free for these dates and party size. Try different dates or another city.</Empty>}
                {data.results.map((h) => (
                  <article key={h.id} className={`${card} flex flex-col overflow-hidden sm:flex-row`}>
                    <div className={`flex h-32 items-end bg-gradient-to-br ${gradientFor(h.id)} p-3 text-white sm:h-auto sm:w-56`}>
                      <span className="text-sm font-semibold opacity-90">{h.city}, {h.country}</span>
                    </div>
                    <div className="flex flex-1 flex-wrap gap-4 p-4">
                      <div className="min-w-0 flex-1">
                        <h2 className="text-lg font-bold">{h.name}</h2>
                        <Stars n={h.star_rating} />
                        <p className="mt-1 flex items-center gap-1 text-xs text-slate-500">
                          <MapPin className="h-3 w-3" /> {h.address}
                        </p>
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {h.amenities.slice(0, 5).map((a) => (
                            <span key={a} className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
                              {a}
                            </span>
                          ))}
                        </div>
                        <p className="mt-2 text-xs text-emerald-700">{h.cancellation_policy}</p>
                      </div>
                      <div className="text-right">
                        <p className="text-xs text-slate-500">from / night</p>
                        <p className="text-2xl font-extrabold">{money(h.from_price_per_night, currency)}</p>
                        <p className="text-xs text-slate-500">{money(h.from_total, currency)} total incl. taxes</p>
                        <Link to={detailQuery(h)} className="mt-2 inline-block rounded-lg bg-sky-700 px-4 py-2 text-sm font-semibold text-white hover:bg-sky-800">
                          View rooms
                        </Link>
                      </div>
                    </div>
                  </article>
                ))}
              </>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
