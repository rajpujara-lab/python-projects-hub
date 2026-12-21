import { Timer } from "lucide-react";
import { useEffect, useRef, useState } from "react";

/** Counts down from the server-reported seconds_remaining (immune to client clock skew). */
export default function CheckoutTimer({ secondsRemaining, totalSeconds = 600, onExpire }: { secondsRemaining: number; totalSeconds?: number; onExpire: () => void }) {
  const startedAt = useRef(performance.now());
  const initial = useRef(secondsRemaining);
  const [left, setLeft] = useState(secondsRemaining);
  const fired = useRef(false);

  useEffect(() => {
    startedAt.current = performance.now();
    initial.current = secondsRemaining;
    fired.current = false;
    setLeft(secondsRemaining);
  }, [secondsRemaining]);

  useEffect(() => {
    const tick = () => {
      const remaining = Math.max(0, Math.round(initial.current - (performance.now() - startedAt.current) / 1000));
      setLeft(remaining);
      if (remaining === 0 && !fired.current) {
        fired.current = true;
        onExpire();
      }
    };
    const t = setInterval(tick, 500);
    return () => clearInterval(t);
  }, [onExpire]);

  const mm = String(Math.floor(left / 60)).padStart(2, "0");
  const ss = String(left % 60).padStart(2, "0");
  const urgent = left <= 60;
  return (
    <div role="timer" aria-live="off" className={`rounded-xl border p-3 ${urgent ? "border-rose-300 bg-rose-50" : "border-amber-200 bg-amber-50"}`}>
      <div className="flex items-center justify-between">
        <span className={`flex items-center gap-2 text-sm font-semibold ${urgent ? "text-rose-800" : "text-amber-900"}`}>
          <Timer className="h-4 w-4" /> Your seats and rooms are held for
        </span>
        <span className={`font-mono text-2xl font-extrabold ${urgent ? "text-rose-700" : "text-amber-900"}`}>
          {mm}:{ss}
        </span>
      </div>
      <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-white/70">
        <div className={`h-full transition-all ${urgent ? "bg-rose-500" : "bg-amber-500"}`} style={{ width: `${Math.min(100, (left / totalSeconds) * 100)}%` }} />
      </div>
    </div>
  );
}
