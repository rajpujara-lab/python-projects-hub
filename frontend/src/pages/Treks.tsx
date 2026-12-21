import { useEffect, useState } from "react";
import { Spinner } from "../components/ui";
import { api } from "../lib/api";
import type { Trek } from "../lib/types";
import { TrekCard } from "./Home";

const CATEGORIES = ["All", "Trek", "Short Trek", "Luxury", "Peak Climbing"];

export default function Treks() {
  const [treks, setTreks] = useState<Trek[] | null>(null);
  const [cat, setCat] = useState("All");
  useEffect(() => {
    api.get<Trek[]>("/api/destinations").then(setTreks).catch(() => setTreks([]));
  }, []);
  if (!treks) return <Spinner />;
  const shown = treks.filter((t) => cat === "All" || t.category === cat);
  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-extrabold">Himalayan trekking destinations</h1>
        <p className="text-sm text-slate-600">
          Plan the travel around your trek: fly to the gateway airport (Kathmandu, Pokhara or Lukla) and book the hotels before and after. Trek packages and prices are indicative.
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        {CATEGORIES.map((c) => (
          <button key={c} onClick={() => setCat(c)} className={`rounded-full px-4 py-1.5 text-sm font-semibold ${cat === c ? "bg-sky-700 text-white" : "bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-50"}`}>
            {c}
          </button>
        ))}
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {shown.map((t) => (
          <TrekCard key={t.id} t={t} />
        ))}
      </div>
    </div>
  );
}
