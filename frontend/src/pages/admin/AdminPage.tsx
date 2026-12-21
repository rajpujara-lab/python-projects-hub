import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import FlightsAdmin from "./FlightsAdmin";
import HotelsAdmin from "./HotelsAdmin";
import Overview from "./Overview";
import { AirlinesAdmin, AirportsAdmin } from "./RefData";
import Simulator from "./Simulator";

const TABS = [
  ["overview", "Overview"],
  ["simulator", "Flight status simulator"],
  ["flights", "Flights"],
  ["hotels", "Hotels & rooms"],
  ["airports", "Airports"],
  ["airlines", "Airlines"],
] as const;

export default function AdminPage() {
  const [sp, setSp] = useSearchParams();
  const tab = sp.get("tab") ?? "overview";
  const [, force] = useState(0);
  useEffect(() => force((n) => n + 1), [tab]);

  return (
    <div className="space-y-5">
      <h1 className="text-2xl font-extrabold">Admin dashboard</h1>
      <div className="flex flex-wrap gap-2" role="tablist">
        {TABS.map(([key, label]) => (
          <button key={key} role="tab" aria-selected={tab === key} onClick={() => setSp({ tab: key })} className={`rounded-full px-4 py-1.5 text-sm font-semibold ${tab === key ? "bg-sky-700 text-white" : "bg-white text-slate-700 ring-1 ring-slate-200 hover:bg-slate-50"}`}>
            {label}
          </button>
        ))}
      </div>
      {tab === "overview" && <Overview />}
      {tab === "simulator" && <Simulator />}
      {tab === "flights" && <FlightsAdmin />}
      {tab === "hotels" && <HotelsAdmin />}
      {tab === "airports" && <AirportsAdmin />}
      {tab === "airlines" && <AirlinesAdmin />}
    </div>
  );
}
