"use client";

/**
 * Контекст авторизации: текущий пользователь, вход/выход, гостевой режим.
 *
 * Токен хранится в httpOnly-cookie smeta_session (ставится бэкендом),
 * поэтому компонентам достаточно знать профиль из GET /api/auth/me.
 *
 * Гостевой режим: если сессии нет (первый визит или истекла) — провайдер
 * автоматически запрашивает POST /api/auth/guest и посетитель работает
 * как гость (временная учётная запись, проекты на 12 часов). Отдельный
 * вход по-прежнему через /login (учётные записи выдаёт администратор).
 */
import { useCallback, useContext, useEffect, useMemo, useState } from "react";
import { createContext } from "react";
import { useRouter } from "next/navigation";
import { api, type AuthUser } from "@/lib/api";

type AuthContextValue = {
  user: AuthUser | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<AuthUser>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);
  const router = useRouter();

  const refresh = useCallback(async () => {
    try {
      const u = await api.me();
      setUser(u);
    } catch {
      // Нет сессии или она истекла — входим как гость (временная учётная
      // запись без пароля, проекты удаляются автоматически). Если и это
      // не удалось (бэкенд недоступен) — оставляем null: страницы покажут
      // состояние «сервис недоступен».
      try {
        const g = await api.guest();
        setUser(g);
      } catch {
        setUser(null);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const login = useCallback(async (email: string, password: string) => {
    const u = await api.login(email, password);
    setUser(u);
    return u;
  }, []);

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } finally {
      setUser(null);
      router.replace("/login");
    }
  }, [router]);

  const value = useMemo(
    () => ({ user, loading, login, logout, refresh }),
    [user, loading, login, logout, refresh]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth должен использоваться внутри AuthProvider");
  return ctx;
}
