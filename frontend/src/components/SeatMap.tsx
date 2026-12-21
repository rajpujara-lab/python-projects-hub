import { Fragment } from "react";
import { cabinLabel } from "../lib/format";
import type { Cabin, SeatInfo, SeatMapData } from "../lib/types";

const CABIN_ORDER: Cabin[] = ["BUSINESS", "PREMIUM_ECONOMY", "ECONOMY"];

function seatStyle(s: SeatInfo, picked: boolean, disabled: boolean, current: boolean): string {
  if (picked) return "border-emerald-600 bg-emerald-500 text-white";
  if (current) return "border-sky-700 bg-sky-600 text-white";
  if (s.status === "OCCUPIED") return "cursor-not-allowed border-slate-200 bg-slate-200 text-slate-400";
  if (s.status === "HELD") return "cursor-not-allowed border-amber-300 bg-amber-100 text-amber-600";
  if (disabled) return "cursor-not-allowed border-slate-200 bg-slate-50 text-slate-300";
  return s.is_extra_legroom
    ? "border-violet-500 bg-violet-50 text-violet-800 hover:bg-violet-100"
    : "border-sky-300 bg-white text-slate-700 hover:bg-sky-50";
}

export interface SeatMapProps {
  data: SeatMapData;
  /** seat id chosen for each passenger (null = none yet) */
  selected: (number | null)[];
  active: number;
  /** called with the clicked seat id and whether it was already part of the selection */
  onPick: (seatId: number, alreadyPicked: boolean) => void;
  /** only this cabin is selectable (the cabin the traveller searched for) */
  cabin?: Cabin;
  /** a seat already held by the traveller (seat-change mode) */
  currentSeatId?: number;
  currencyHint?: (modifier: number) => string;
}

export default function SeatMap({ data, selected, active, onPick, cabin, currentSeatId, currencyHint }: SeatMapProps) {
  const cabins = CABIN_ORDER.filter((c) => data.cabin_layouts[c]);
  return (
    <div className="overflow-x-auto">
      <div className="mx-auto w-fit rounded-t-[3rem] border-2 border-slate-300 bg-slate-50 px-6 pb-6 pt-10">
        <div className="mb-4 flex flex-wrap justify-center gap-3 text-xs text-slate-600" aria-label="Seat legend">
          <Legend cls="border-sky-300 bg-white" label="Available" />
          <Legend cls="border-violet-500 bg-violet-50" label="Extra legroom" />
          <Legend cls="border-slate-200 bg-slate-200" label="Occupied" />
          <Legend cls="border-amber-300 bg-amber-100" label="Held by others" />
          <Legend cls="border-emerald-600 bg-emerald-500" label="Your choice" />
        </div>
        {cabins.map((c) => {
          const groups = data.cabin_layouts[c];
          const rows = data.rows.filter((r) => r.cabin_class === c);
          return (
            <section key={c} aria-label={`${cabinLabel(c)} cabin`} className="mb-5">
              <h3 className={`mb-2 text-center text-xs font-bold uppercase tracking-wider ${cabin && c !== cabin ? "text-slate-300" : "text-sky-800"}`}>
                {cabinLabel(c)}
              </h3>
              <div className="flex items-center justify-center gap-1 pb-1 text-[10px] font-semibold text-slate-400">
                <span className="w-6" />
                {groups.map((g, gi) => (
                  <Fragment key={gi}>
                    {gi > 0 && <span className="w-6" />}
                    {g.map((col) => (
                      <span key={col} className="w-8 text-center">
                        {col}
                      </span>
                    ))}
                  </Fragment>
                ))}
              </div>
              {rows.map((row) => (
                <div key={row.row} className="mb-1 flex items-center justify-center gap-1">
                  <span className="w-6 text-right text-[10px] text-slate-400">{row.row}</span>
                  {groups.map((g, gi) => (
                    <Fragment key={gi}>
                      {gi > 0 && <span className="w-6" />}
                      {g.map((col) => {
                        const seat = row.seats.find((s) => s.column === col);
                        if (!seat) return <span key={col} className="w-8" />;
                        const pickedBy = selected.indexOf(seat.id);
                        const picked = pickedBy >= 0;
                        const disabledByCabin = !!cabin && seat.cabin_class !== cabin;
                        const blocked = seat.status === "OCCUPIED" || seat.status === "HELD" || disabledByCabin;
                        const isCurrent = seat.id === currentSeatId;
                        const title = `${seat.seat_number} · ${cabinLabel(seat.cabin_class)}${seat.is_extra_legroom ? " · extra legroom" : ""}${
                          currencyHint ? ` · ${currencyHint(seat.price_modifier)}` : ""
                        } · ${seat.status.toLowerCase()}`;
                        return (
                          <button
                            key={col}
                            type="button"
                            title={title}
                            aria-label={`Seat ${seat.seat_number} ${isCurrent ? "your current seat" : seat.status.toLowerCase()}${picked ? ", selected" : ""}`}
                            aria-pressed={picked}
                            disabled={blocked && !picked}
                            onClick={() => onPick(seat.id, picked)}
                            className={`flex h-8 w-8 items-center justify-center rounded-t-lg rounded-b-sm border text-[10px] font-semibold transition ${seatStyle(
                              seat,
                              picked,
                              disabledByCabin,
                              isCurrent,
                            )}`}
                          >
                            {picked ? pickedBy + 1 : isCurrent ? "•" : seat.status === "OCCUPIED" ? "×" : ""}
                          </button>
                        );
                      })}
                    </Fragment>
                  ))}
                </div>
              ))}
            </section>
          );
        })}
      </div>
    </div>
  );
}

function Legend({ cls, label }: { cls: string; label: string }) {
  return (
    <span className="flex items-center gap-1.5">
      <span className={`inline-block h-4 w-4 rounded-t-md rounded-b-sm border ${cls}`} />
      {label}
    </span>
  );
}
