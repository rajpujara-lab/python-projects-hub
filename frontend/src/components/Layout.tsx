import { Bell, Briefcase, Hotel, LogOut, Mountain, Plane, Shield, UserRound } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { useBooking } from "../context/BookingContext";
import { api } from "../lib/api";
import { dateTimeLabel } from "../lib/format";
import type { Currency, Notification } from "../lib/types";

function NotificationBell() {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<{ unread: number; items: Notification[] }>({ unread: 0, items: [] });
  const nav = useNavigate();
  const ref = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    try {
      setData(await api.get("/api/notifications"));
    } catch {
      /* ignore transient polling errors */
    }
  }, []);

  useEffect(() => {
    void load();
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, [load]);

  useEffect(() => {
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);

  async function markAll() {
    await api.post("/api/notifications/read-all");
    void load();
  }

  async function openItem(n: Notification) {
    await api.post(`/api/notifications/${n.id}/read`);
    setOpen(false);
    void load();
    if (n.trip_id) nav(`/trips/${n.trip_id}`);
  }

  return (
    <div className="relative" ref={ref}>
      <button
        onClick={() => setOpen((o) => !o)}
        aria-label={`Notifications (${data.unread} unread)`}
        className="relative rounded-full p-2 text-slate-600 hover:bg-slate-100"
      >
        <Bell className="h-5 w-5" />
        {data.unread > 0 && (
          <span className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-rose-600 px-1 text-[10px] font-bold text-white">
            {data.unread}
          </span>
        )}
      </button>
      {open && (
        <div className="absolute right-0 z-40 mt-2 w-80 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl">
          <div className="flex items-center justify-between border-b px-3 py-2">
            <span className="text-sm font-semibold">Alerts</span>
            <button onClick={markAll} className="text-xs font-medium text-sky-700 hover:underline">
              Mark all read
            </button>
          </div>
          <ul className="max-h-96 divide-y overflow-y-auto">
            {data.items.length === 0 && <li className="p-4 text-sm text-slate-500">No alerts yet.</li>}
            {data.items.map((n) => (
              <li key={n.id}>
                <button onClick={() => openItem(n)} className={`block w-full px-3 py-2 text-left hover:bg-slate-50 ${n.is_read ? "" : "bg-sky-50"}`}>
                  <p className="text-sm font-semibold text-slate-900">{n.title}</p>
                  <p className="text-xs text-slate-600">{n.message}</p>
                  <p className="mt-0.5 text-[11px] text-slate-400">{dateTimeLabel(n.created_at)}</p>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

const linkCls = ({ isActive }: { isActive: boolean }) =>
  `flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-medium ${isActive ? "bg-sky-50 text-sky-800" : "text-slate-600 hover:bg-slate-100"}`;

export default function Layout() {
  const { user, logout } = useAuth();
  const { currency, setCurrency } = useBooking();
  const nav = useNavigate();

  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-2 px-4 py-2">
          <Link to="/" className="mr-4 flex items-center gap-2 text-lg font-extrabold text-sky-800">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-sky-700 text-white">
              <Plane className="h-4 w-4" />
            </span>
            SkyStay
          </Link>
          <nav className="flex flex-1 flex-wrap items-center gap-1">
            <NavLink to="/" end className={linkCls}>
              <Plane className="h-4 w-4" /> Flights
            </NavLink>
            <NavLink to="/hotels" className={linkCls}>
              <Hotel className="h-4 w-4" /> Hotels
            </NavLink>
            <NavLink to="/treks" className={linkCls}>
              <Mountain className="h-4 w-4" /> Himalayan treks
            </NavLink>
            {user && (
              <NavLink to="/trips" className={linkCls}>
                <Briefcase className="h-4 w-4" /> My trips
              </NavLink>
            )}
            {user?.role === "ADMIN" && (
              <NavLink to="/admin" className={linkCls}>
                <Shield className="h-4 w-4" /> Admin
              </NavLink>
            )}
          </nav>
          <select
            aria-label="Currency"
            value={currency}
            onChange={(e) => setCurrency(e.target.value as Currency)}
            className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm"
          >
            <option value="USD">USD</option>
            <option value="EUR">EUR</option>
            <option value="NPR">NPR</option>
          </select>
          {user ? (
            <>
              <NotificationBell />
              <NavLink to="/profile" className={linkCls}>
                <UserRound className="h-4 w-4" /> {user.full_name.split(" ")[0]}
              </NavLink>
              <button
                onClick={() => {
                  logout();
                  nav("/");
                }}
                aria-label="Sign out"
                className="rounded-full p-2 text-slate-500 hover:bg-slate-100"
              >
                <LogOut className="h-4 w-4" />
              </button>
            </>
          ) : (
            <div className="flex gap-2">
              <Link to="/login" className="rounded-lg px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100">
                Sign in
              </Link>
              <Link to="/register" className="rounded-lg bg-sky-700 px-3 py-2 text-sm font-semibold text-white hover:bg-sky-800">
                Register
              </Link>
            </div>
          )}
        </div>
      </header>
      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6">
        <Outlet />
      </main>
      <footer className="border-t border-slate-200 bg-white py-4 text-center text-xs text-slate-500">
        SkyStay demo · payments are simulated
      </footer>
    </div>
  );
}
