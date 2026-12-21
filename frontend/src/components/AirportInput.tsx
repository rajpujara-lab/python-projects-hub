import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { Airport } from "../lib/types";

let cache: Airport[] | null = null;
let pending: Promise<Airport[]> | null = null;

export function useAirports(): Airport[] {
  const [list, setList] = useState<Airport[]>(cache ?? []);
  useEffect(() => {
    if (cache) return;
    pending ??= api.get<Airport[]>("/api/airports").then((a) => (cache = a));
    void pending.then(setList).catch(() => undefined);
  }, []);
  return list;
}

export function AirportInput({
  id,
  label,
  value,
  onChange,
  required = true,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (code: string) => void;
  required?: boolean;
}) {
  const airports = useAirports();
  const listId = `${id}-list`;
  return (
    <label className="block text-sm" htmlFor={id}>
      <span className="mb-1 block font-medium text-slate-700">{label}</span>
      <input
        id={id}
        list={listId}
        value={value}
        required={required}
        maxLength={3}
        placeholder="e.g. KTM"
        autoComplete="off"
        onChange={(e) => onChange(e.target.value.toUpperCase().replace(/[^A-Z]/g, ""))}
        className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm uppercase tracking-wider focus:border-sky-600 focus:outline-none focus:ring-2 focus:ring-sky-200"
      />
      <datalist id={listId}>
        {airports.map((a) => (
          <option key={a.code} value={a.code}>
            {a.city} - {a.name}
          </option>
        ))}
      </datalist>
      {value.length === 3 && airports.length > 0 && (
        <span className="mt-1 block truncate text-xs text-slate-500">
          {airports.find((a) => a.code === value)?.city ?? <span className="text-rose-600">Unknown airport code</span>}
        </span>
      )}
    </label>
  );
}
