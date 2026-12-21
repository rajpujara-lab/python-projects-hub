import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { btnPrimary, btnSecondary, card, ErrorBox, Field, inputCls } from "../components/ui";
import { useAuth } from "../context/AuthContext";

function useRedirect() {
  const nav = useNavigate();
  const loc = useLocation();
  const from = (loc.state as { from?: string } | null)?.from ?? "/";
  return () => nav(from, { replace: true });
}

export function Login() {
  const { login } = useAuth();
  const done = useRedirect();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function go(e: string, p: string) {
    setBusy(true);
    setError(null);
    try {
      await login(e, p);
      done();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    void go(email, password);
  }

  return (
    <div className="mx-auto max-w-md">
      <form onSubmit={submit} className={`${card} space-y-4 p-6`}>
        <h1 className="text-2xl font-extrabold">Welcome back</h1>
        <ErrorBox message={error} />
        <Field label="Email">
          <input type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} className={inputCls} />
        </Field>
        <Field label="Password">
          <input type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} className={inputCls} />
        </Field>
        <button disabled={busy} className={`${btnPrimary} w-full`}>
          {busy ? "Signing in..." : "Sign in"}
        </button>
        <div className="rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
          <p className="mb-2 font-semibold">Demo accounts</p>
          <div className="flex gap-2">
            <button type="button" className={btnSecondary} disabled={busy} onClick={() => go("user@travel.com", "User@123")}>
              Demo traveler
            </button>
            <button type="button" className={btnSecondary} disabled={busy} onClick={() => go("admin@travel.com", "Admin@123")}>
              Admin
            </button>
          </div>
        </div>
        <p className="text-center text-sm text-slate-600">
          New here?{" "}
          <Link to="/register" className="font-semibold text-sky-700 hover:underline">
            Create an account
          </Link>
        </p>
      </form>
    </div>
  );
}

export function Register() {
  const { register } = useAuth();
  const done = useRedirect();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await register(email, password, name);
      done();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-md">
      <form onSubmit={submit} className={`${card} space-y-4 p-6`}>
        <h1 className="text-2xl font-extrabold">Create your account</h1>
        <ErrorBox message={error} />
        <Field label="Full name (as on passport)">
          <input required minLength={2} autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} className={inputCls} />
        </Field>
        <Field label="Email">
          <input type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} className={inputCls} />
        </Field>
        <Field label="Password" hint="At least 8 characters">
          <input type="password" required minLength={8} maxLength={72} autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} className={inputCls} />
        </Field>
        <button disabled={busy} className={`${btnPrimary} w-full`}>
          {busy ? "Creating..." : "Create account"}
        </button>
        <p className="text-center text-sm text-slate-600">
          Already registered?{" "}
          <Link to="/login" className="font-semibold text-sky-700 hover:underline">
            Sign in
          </Link>
        </p>
      </form>
    </div>
  );
}
