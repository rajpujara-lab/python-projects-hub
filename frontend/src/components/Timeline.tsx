import { BedDouble, LogIn, LogOut, PlaneLanding, PlaneTakeoff, Hourglass } from "lucide-react";
import { clock, duration, localDate, tzAbbrev } from "../lib/format";
import type { TimelineEvent } from "../lib/types";
import { StatusBadge } from "./ui";

const ICONS = {
  FLIGHT_DEPARTURE: PlaneTakeoff,
  FLIGHT_ARRIVAL: PlaneLanding,
  LAYOVER: Hourglass,
  HOTEL_CHECK_IN: LogIn,
  HOTEL_CHECK_OUT: LogOut,
} as const;

const TONE: Record<TimelineEvent["kind"], string> = {
  FLIGHT_DEPARTURE: "bg-sky-600",
  FLIGHT_ARRIVAL: "bg-sky-600",
  LAYOVER: "bg-amber-500",
  HOTEL_CHECK_IN: "bg-emerald-600",
  HOTEL_CHECK_OUT: "bg-emerald-600",
};

export default function Timeline({ events }: { events: TimelineEvent[] }) {
  if (!events.length) return <p className="text-sm text-slate-500">No bookings in this trip yet.</p>;
  const days: Record<string, TimelineEvent[]> = {};
  events.forEach((e) => (days[e.local_time.slice(0, 10)] ??= []).push(e));

  return (
    <ol className="space-y-6" aria-label="Trip timeline">
      {Object.entries(days).map(([day, list]) => (
        <li key={day}>
          <h3 className="sticky top-14 z-10 mb-2 inline-block rounded-full bg-slate-800 px-3 py-1 text-xs font-bold text-white">{localDate(day + "T00:00", { weekday: "long", day: "numeric", month: "long" })}</h3>
          <ul className="relative ml-4 space-y-3 border-l-2 border-slate-200 pl-6">
            {list.map((e, i) => {
              const Icon = ICONS[e.kind];
              const cancelled = e.booking_status === "CANCELLED" || e.flight_status === "CANCELLED";
              const delayed = e.flight_status === "DELAYED" && !!e.delay_minutes;
              const isFlight = e.kind.startsWith("FLIGHT");
              return (
                <li key={`${e.kind}-${i}`} className="relative">
                  <span className={`absolute -left-[2.15rem] flex h-7 w-7 items-center justify-center rounded-full text-white ring-4 ring-white ${cancelled ? "bg-slate-400" : TONE[e.kind]}`}>
                    <Icon className="h-3.5 w-3.5" />
                  </span>
                  {e.kind === "LAYOVER" ? (
                    <div className="rounded-lg border border-dashed border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
                      <span className="font-semibold">{e.title}</span> · {e.subtitle}
                    </div>
                  ) : (
                    <div className={`rounded-xl border bg-white p-3 shadow-sm ${cancelled ? "opacity-60" : ""}`}>
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                        <span className="font-mono text-lg font-bold text-slate-900">{clock(e.local_time)}</span>
                        <span className="text-xs text-slate-500">{tzAbbrev(e.at_utc, e.timezone)}</span>
                        {delayed && e.scheduled_local && (
                          <span className="text-xs text-slate-400 line-through">{clock(e.scheduled_local)}</span>
                        )}
                        <span className={`font-semibold text-slate-800 ${cancelled ? "line-through" : ""}`}>{e.title}</span>
                        {isFlight && e.flight_status && e.flight_status !== "ON_TIME" && <StatusBadge status={e.flight_status} delay={e.delay_minutes} />}
                        {e.booking_status === "CANCELLED" && <StatusBadge status="CANCELLED" />}
                      </div>
                      <p className="mt-0.5 text-sm text-slate-600">
                        {!isFlight && <BedDouble className="mr-1 inline h-3.5 w-3.5" />}
                        {e.subtitle}
                      </p>
                      {isFlight && e.kind === "FLIGHT_DEPARTURE" && e.gate && <p className="text-xs text-slate-500">Gate {e.gate}</p>}
                      {delayed && <p className="text-xs font-medium text-amber-700">Delayed by {duration(e.delay_minutes ?? 0)}</p>}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </li>
      ))}
    </ol>
  );
}
