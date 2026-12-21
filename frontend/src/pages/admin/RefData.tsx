import { Pencil, Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { btnPrimary, btnSecondary, card, ErrorBox, Field, inputCls, Modal, Spinner } from "../../components/ui";
import { api } from "../../lib/api";
import type { Airline, Airport } from "../../lib/types";

interface Column<T> {
  key: keyof T & string;
  label: string;
}

function Crud<T extends { code: string }>({
  title,
  listPath,
  adminPath,
  columns,
  blank,
  fields,
}: {
  title: string;
  listPath: string;
  adminPath: string;
  columns: Column<T>[];
  blank: T;
  fields: { key: keyof T & string; label: string; maxLength?: number; placeholder?: string; upper?: boolean }[];
}) {
  const [items, setItems] = useState<T[] | null>(null);
  const [form, setForm] = useState<{ row: T; editing: boolean } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => api.get<T[]>(listPath).then(setItems).catch((e: Error) => setError(e.message)), [listPath]);
  useEffect(() => {
    void load();
  }, [load]);

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    setBusy(true);
    setError(null);
    try {
      if (form.editing) await api.put(`${adminPath}/${form.row.code}`, form.row);
      else await api.post(adminPath, form.row);
      setForm(null);
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(row: T) {
    if (!window.confirm(`Delete ${row.code}?`)) return;
    setError(null);
    try {
      await api.del(`${adminPath}/${row.code}`);
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  if (!items) return <Spinner />;
  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-bold">{title}</h2>
        <button onClick={() => { setError(null); setForm({ row: { ...blank }, editing: false }); }} className={btnPrimary}>
          <Plus className="h-4 w-4" /> Add
        </button>
      </div>
      {!form && <ErrorBox message={error} />}
      <div className={`${card} overflow-x-auto`}>
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 text-xs uppercase text-slate-500">
            <tr>
              {columns.map((c) => (
                <th key={c.key} className="p-3">
                  {c.label}
                </th>
              ))}
              <th />
            </tr>
          </thead>
          <tbody>
            {items.map((row) => (
              <tr key={row.code} className="border-t">
                {columns.map((c) => (
                  <td key={c.key} className="p-3">
                    {String(row[c.key])}
                  </td>
                ))}
                <td className="whitespace-nowrap p-2 text-right">
                  <button aria-label={`Edit ${row.code}`} onClick={() => { setError(null); setForm({ row: { ...row }, editing: true }); }} className="rounded-full p-1.5 text-slate-500 hover:bg-slate-100">
                    <Pencil className="h-4 w-4" />
                  </button>
                  <button aria-label={`Delete ${row.code}`} onClick={() => remove(row)} className="rounded-full p-1.5 text-slate-500 hover:bg-rose-50 hover:text-rose-600">
                    <Trash2 className="h-4 w-4" />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {form && (
        <Modal title={`${form.editing ? "Edit" : "Add"} ${title.toLowerCase().replace(/s$/, "")}`} onClose={() => setForm(null)}>
          <form onSubmit={save} className="space-y-3">
            <ErrorBox message={error} />
            {fields.map((f) => (
              <Field key={f.key} label={f.label}>
                <input
                  required
                  disabled={f.key === "code" && form.editing}
                  maxLength={f.maxLength}
                  placeholder={f.placeholder}
                  value={String(form.row[f.key] ?? "")}
                  onChange={(e) => setForm({ ...form, row: { ...form.row, [f.key]: f.upper ? e.target.value.toUpperCase() : e.target.value } })}
                  className={inputCls}
                />
              </Field>
            ))}
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setForm(null)} className={btnSecondary}>
                Cancel
              </button>
              <button disabled={busy} className={btnPrimary}>
                {busy ? "Saving..." : "Save"}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}

export function AirportsAdmin() {
  return (
    <Crud<Airport>
      title="Airports"
      listPath="/api/airports"
      adminPath="/api/admin/airports"
      blank={{ code: "", name: "", city: "", country: "", timezone: "Asia/Kathmandu" }}
      columns={[
        { key: "code", label: "IATA" },
        { key: "name", label: "Name" },
        { key: "city", label: "City" },
        { key: "country", label: "Country" },
        { key: "timezone", label: "Time zone" },
      ]}
      fields={[
        { key: "code", label: "IATA code", maxLength: 3, placeholder: "KTM", upper: true },
        { key: "name", label: "Airport name" },
        { key: "city", label: "City" },
        { key: "country", label: "Country" },
        { key: "timezone", label: "IANA time zone", placeholder: "Asia/Kathmandu" },
      ]}
    />
  );
}

export function AirlinesAdmin() {
  return (
    <Crud<Airline>
      title="Airlines"
      listPath="/api/airlines"
      adminPath="/api/admin/airlines"
      blank={{ code: "", name: "", country: "" }}
      columns={[
        { key: "code", label: "Code" },
        { key: "name", label: "Name" },
        { key: "country", label: "Country" },
      ]}
      fields={[
        { key: "code", label: "Airline code", maxLength: 3, placeholder: "RA", upper: true },
        { key: "name", label: "Name" },
        { key: "country", label: "Country" },
      ]}
    />
  );
}
