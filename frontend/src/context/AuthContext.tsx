import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, setAuthLostHandler, tokens } from "../lib/api";
import type { User } from "../lib/types";

interface AuthState {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, fullName: string) => Promise<void>;
  logout: () => void;
}

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(!!tokens.access);

  const loadMe = useCallback(async () => {
    try {
      setUser(await api.get<User>("/api/auth/me"));
    } catch {
      tokens.clear();
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setAuthLostHandler(() => setUser(null));
    if (tokens.access) void loadMe();
  }, [loadMe]);

  const value = useMemo<AuthState>(
    () => ({
      user,
      loading,
      async login(email, password) {
        const t = await api.post<{ access_token: string; refresh_token: string }>("/api/auth/login", { email, password });
        tokens.set(t.access_token, t.refresh_token);
        await loadMe();
      },
      async register(email, password, fullName) {
        const t = await api.post<{ access_token: string; refresh_token: string }>("/api/auth/register", {
          email,
          password,
          full_name: fullName,
        });
        tokens.set(t.access_token, t.refresh_token);
        await loadMe();
      },
      logout() {
        tokens.clear();
        sessionStorage.removeItem("skystay.draft");
        setUser(null);
      },
    }),
    [user, loading, loadMe],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth outside AuthProvider");
  return v;
}
