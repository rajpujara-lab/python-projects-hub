import { Pencil, Plus, Star, Trash2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { btnDanger, btnPrimary, btnSecondary, card, Empty, ErrorBox, Field, inputCls, Modal, Spinner } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { api } from "../lib/api";
import type { Traveler } from "../lib/types";

type Form = Omit<Traveler, "id"> & { id?: number };
const EMPTY: Form = { full_name: "", passport_no: "", dob: "", nationality: "", frequent_flyer_no: "", preferences_json: { meal: "STANDARD", seat: "NO_PREFERENCE" }, is_primary: false };

export default function Profile() {
  const { user } = useAuth();
  const [list, setList] = useState<Traveler[] | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = () => api.get<Traveler[]>("/api/travelers").then(setList).catch((e: Error) => setError(e.message));
  useEffect(() => {
    void load();
  }, []);

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    setBusy(true);
    setError(null);
    const body = {
      full_name: form.full_name,
      passport_no: form.passport_no || null,
      dob: form.dob || null,
      nationality: form.nationality || null,
      frequent_flyer_no: form.frequent_flyer_no || null,
      preferences_json: form.preferences_json,
      is_primary: form.is_primary,
    };
    try {
      if (form.id) await api.put(`/api/travelers/${form.id}`, body);
      else await api.post("/api/travelers", body);
      setForm(null);
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(t: Traveler) {
    if (!window.confirm(`Remove ${t.full_name} from your vault?`)) return;
    await api.del(`/api/travelers/${t.id}`).then(load).catch((e: Error) => setError(e.message));
  }

  if (!list) return <Spinner />;
  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <div className={`${card} p-5`}>
        <h1 className="text-2xl font-extrabold">{user?.full_name}</h1>
        <p className="text-sm text-slate-600">
          {user?.email} · {user?.role === "ADMIN" ? "Administrator" : "Traveler"}
        </p>
      </div>
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold">Traveler Vault</h2>
          <p className="text-sm text-slate-600">Saved passenger details are auto-filled at booking.</p>
        </div>
        <button onClick={() => setForm({ ...EMPTY })} className={btnPrimary}>
          <Plus className="h-4 w-4" /> Add traveler
        </button>
      </div>
      <ErrorBox message={error} />
      {list.length === 0 ? (
        <Empty title="Your vault is empty">Add yourself and the people you travel with.</Empty>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          {list.map((t) => (
            <article key={t.id} className={`${card} p-4 text-sm`}>
              <div className="flex items-start justify-between">
                <h3 className="flex items-center gap-1 text-base font-bold">
                  {t.full_name} {t.is_primary && <Star className="h-4 w-4 fill-amber-400 text-amber-400" aria-label="Primary traveler" />}
                </h3>
                <div className="flex gap-1">
                  <button aria-label={`Edit ${t.full_name}`} onClick={() => setForm({ ...t, passport_no: t.passport_no ?? "", dob: t.dob ?? "", nationality: t.nationality ?? "", frequent_flyer_no: t.frequent_flyer_no ?? "" })} className="rounded-full p-1.5 text-slate-500 hover:bg-slate-100">
                    <Pencil className="h-4 w-4" />
                  </button>
                  <button aria-label={`Delete ${t.full_name}`} onClick={() => remove(t)} className="rounded-full p-1.5 text-slate-500 hover:bg-rose-50 hover:text-rose-600">
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
              <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-slate-600">
                <dt>Passport</dt>
                <dd className="font-mono">{t.passport_no ?? "—"}</dd>
                <dt>Date of birth</dt>
                <dd>{t.dob ?? "—"}</dd>
                <dt>Nationality</dt>
                <dd>{t.nationality ?? "—"}</dd>
                <dt>Frequent flyer</dt>
                <dd>{t.frequent_flyer_no ?? "—"}</dd>
                <dt>Meal / seat</dt>
                <dd>
                  {t.preferences_json.meal ?? "—"} / {t.preferences_json.seat ?? "—"}
                </dd>
              </dl>
            </article>
          ))}
        </div>
      )}

      {form && (
        <Modal title={form.id ? "Edit traveler" : "Add traveler"} onClose={() => setForm(null)}>
          <form onSubmit={save} className="space-y-3">
            <ErrorBox message={error} />
            <Field label="Full name (as on passport)">
              <input required minLength={2} value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} className={inputCls} />
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Date of birth">
                <input type="date" value={form.dob ?? ""} onChange={(e) => setForm({ ...form, dob: e.target.value })} className={inputCls} />
              </Field>
              <Field label="Passport number">
                <input value={form.passport_no ?? ""} onChange={(e) => setForm({ ...form, passport_no: e.target.value.toUpperCase() })} className={inputCls} />
              </Field>
              <Field label="Nationality">
                <input value={form.nationality ?? ""} onChange={(e) => setForm({ ...form, nationality: e.target.value })} className={inputCls} />
              </Field>
              <Field label="Frequent flyer no.">
                <input value={form.frequent_flyer_no ?? ""} onChange={(e) => setForm({ ...form, frequent_flyer_no: e.target.value })} className={inputCls} />
              </Field>
              <Field label="Meal preference">
                <select value={form.preferences_json.meal ?? "STANDARD"} onChange={(e) => setForm({ ...form, preferences_json: { ...form.preferences_json, meal: e.target.value } })} className={inputCls}>
                  {["STANDARD", "VEGETARIAN", "VEGAN", "HALAL", "KOSHER", "GLUTEN_FREE"].map((m) => (
                    <option key={m}>{m}</option>
                  ))}
                </select>
              </Field>
              <Field label="Seat preference">
                <select value={form.preferences_json.seat ?? "NO_PREFERENCE"} onChange={(e) => setForm({ ...form, preferences_json: { ...form.preferences_json, seat: e.target.value } })} className={inputCls}>
                  {["NO_PREFERENCE", "WINDOW", "AISLE", "EXTRA_LEGROOM"].map((m) => (
                    <option key={m}>{m}</option>
                  ))}
                </select>
              </Field>
            </div>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={form.is_primary} onChange={(e) => setForm({ ...form, is_primary: e.target.checked })} /> This is me (primary traveler)
            </label>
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
