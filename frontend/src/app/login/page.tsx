/**
 * Страница входа: e-mail + пароль. Учётные записи создаёт администратор
 * в админ-панели — открытой регистрации в системе нет. Тот, кто не хочет
 * входить, может продолжить как гость (временная сессия без пароля).
 */
"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Loader2, LogIn, ShieldCheck } from "lucide-react";
import { useAuth } from "@/components/AuthProvider";

export default function LoginPage() {
  const { user, loading, login } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Уже вошедшего пользователя/админа отправляем на главную;
  // гостю показываем форму (он может войти в свою учётную запись).
  useEffect(() => {
    if (!loading && user && user.role !== "guest") router.replace("/");
  }, [user, loading, router]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email.trim(), password);
      router.replace("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось войти");
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
        <div className="mb-6 flex items-center gap-3">
          <div className="flex size-10 items-center justify-center rounded-xl bg-emerald-600 text-base font-bold text-white shadow-sm">
            СЭ
          </div>
          <div>
            <h1 className="text-lg font-bold text-slate-900">СметаЭксперт</h1>
            <p className="text-xs text-slate-500">Вход в систему проверки смет</p>
          </div>
        </div>

        <form onSubmit={submit} className="space-y-4">
          <div>
            <label htmlFor="email" className="mb-1 block text-xs font-semibold text-slate-700">
              E-mail
            </label>
            <input
              id="email"
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="user@example.com"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-emerald-500 focus:ring-2 focus:ring-emerald-100"
            />
          </div>
          <div>
            <label htmlFor="password" className="mb-1 block text-xs font-semibold text-slate-700">
              Пароль
            </label>
            <input
              id="password"
              type="password"
              required
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-emerald-500 focus:ring-2 focus:ring-emerald-100"
            />
          </div>

          {error && (
            <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={busy}
            className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
          >
            {busy ? <Loader2 className="size-4 animate-spin" /> : <LogIn className="size-4" />}
            Войти
          </button>
        </form>

        <div className="mt-4 text-center">
          <Link
            href="/"
            className="text-xs font-semibold text-emerald-700 hover:underline"
          >
            Продолжить как гость — без учётной записи
          </Link>
        </div>

        <p className="mt-6 flex items-start gap-2 text-[11px] leading-relaxed text-slate-400">
          <ShieldCheck className="mt-0.5 size-3.5 shrink-0" />
          Учётные записи и тарифы назначает администратор системы. Если у вас нет доступа —
          обратитесь к администратору. Гостевой режим: проекты хранятся ограниченное время.
        </p>
      </div>
    </main>
  );
}
