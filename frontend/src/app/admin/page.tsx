/**
 * Админ-панель: пользователи, тарифы (шаблоны), все проекты, статистика.
 * Доступна только пользователям с ролью admin — проверяется и на бэкенде
 * (Depends(require_admin)), и здесь (редирект на главную).
 *
 * Пользователи: создание (только админ), смена тарифа, продление срока,
 * блокировка/разблокировка, сброс пароля, удаление.
 * Тарифы: CRUD шаблонов — лимиты проектов/проверок/файла, цена (задел
 * под будущую оплату), срок действия.
 * Проекты: список всех проектов со владельцами, удаление любого.
 */
"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  BarChart3,
  FolderOpen,
  Loader2,
  LogOut,
  Pencil,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
  Users,
} from "lucide-react";
import {
  api,
  type AdminProjectRow,
  type AdminStats,
  type AdminTariff,
  type AdminUserPatch,
  type AdminUserRow,
} from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";

type TabKey = "users" | "tariffs" | "projects" | "stats";

const TABS: { key: TabKey; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { key: "users", label: "Пользователи", icon: Users },
  { key: "tariffs", label: "Тарифы", icon: ShieldCheck },
  { key: "projects", label: "Проекты", icon: FolderOpen },
  { key: "stats", label: "Статистика", icon: BarChart3 },
];

const EMPTY_TARIFF_FORM = {
  id: null as number | null,
  name: "",
  description: "",
  max_projects: "",
  max_checks_per_day: "",
  max_checks_per_month: "",
  max_file_mb: "",
  price: "",
  duration_days: "",
  is_active: true,
};

type TariffForm = typeof EMPTY_TARIFF_FORM;

const EMPTY_USER_FORM = {
  email: "",
  name: "",
  password: "",
  role: "user" as "user" | "admin",
  tariff_id: "" as string,
  tariff_days: "" as string,
};

const numOrNull = (s: string): number | null => {
  const t = s.trim();
  if (!t) return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
};

function fmtLimit(v: number | null | undefined, suffix = ""): string {
  return v === null || v === undefined ? "без лимита" : `${v}${suffix}`;
}

function fmtDate(s: string | null | undefined): string {
  if (!s) return "—";
  try {
    return new Date(s).toLocaleString("ru-RU", { dateStyle: "short", timeStyle: "short" });
  } catch {
    return s;
  }
}

export default function AdminPage() {
  const { user, loading, logout } = useAuth();
  const router = useRouter();
  const [tab, setTab] = useState<TabKey>("users");

  const [users, setUsers] = useState<AdminUserRow[]>([]);
  const [tariffs, setTariffs] = useState<AdminTariff[]>([]);
  const [projects, setProjects] = useState<AdminProjectRow[]>([]);
  const [stats, setStats] = useState<AdminStats | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [showGuests, setShowGuests] = useState(false);

  // Формы
  const [userFormOpen, setUserFormOpen] = useState(false);
  const [userForm, setUserForm] = useState(EMPTY_USER_FORM);
  const [tariffFormOpen, setTariffFormOpen] = useState(false);
  const [tariffForm, setTariffForm] = useState<TariffForm>(EMPTY_TARIFF_FORM);

  useEffect(() => {
    if (!loading && (!user || user.role !== "admin")) router.replace("/");
  }, [user, loading, router]);

  const reload = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const [u, t, p, s] = await Promise.all([
        api.adminListUsers(showGuests),
        api.adminListTariffs(),
        api.adminListProjects(),
        api.adminStats(),
      ]);
      setUsers(u.users);
      setTariffs(t.tariffs);
      setProjects(p.projects);
      setStats(s);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Ошибка загрузки данных");
    } finally {
      setBusy(false);
    }
  }, [showGuests]);

  useEffect(() => {
    if (user?.role === "admin") void reload();
  }, [user, reload]);

  async function act(fn: () => Promise<unknown>, okMessage?: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await fn();
      if (okMessage) setNotice(okMessage);
      await reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Операция не удалась");
    } finally {
      setBusy(false);
    }
  }

  // ---- Пользователи ----
  async function createUser() {
    await act(
      () =>
        api.adminCreateUser({
          email: userForm.email.trim(),
          password: userForm.password,
          name: userForm.name.trim(),
          role: userForm.role,
          tariff_id: userForm.tariff_id ? Number(userForm.tariff_id) : null,
          tariff_days: numOrNull(userForm.tariff_days),
        }),
      `Пользователь ${userForm.email.trim()} создан`
    );
    setUserFormOpen(false);
    setUserForm(EMPTY_USER_FORM);
  }

  async function patchUser(id: number, body: AdminUserPatch, okMessage?: string) {
    await act(() => api.adminPatchUser(id, body), okMessage);
  }

  async function deleteUser(u: AdminUserRow) {
    let withProjects = false;
    if (u.projects_count > 0) {
      if (
        !window.confirm(
          `У пользователя ${u.projects_count} проектов. Удалить пользователя вместе с проектами?`
        )
      )
        return;
      withProjects = true;
    } else if (!window.confirm(`Удалить пользователя ${u.email}?`)) return;
    await act(() => api.adminDeleteUser(u.id, withProjects), "Пользователь удалён");
  }

  // ---- Тарифы ----
  function openTariffForm(t: AdminTariff | null) {
    setTariffForm(
      t
        ? {
            id: t.id,
            name: t.name,
            description: t.description ?? "",
            max_projects: t.max_projects?.toString() ?? "",
            max_checks_per_day: t.max_checks_per_day?.toString() ?? "",
            max_checks_per_month: t.max_checks_per_month?.toString() ?? "",
            max_file_mb: t.max_file_mb?.toString() ?? "",
            price: t.price?.toString() ?? "",
            duration_days: t.duration_days?.toString() ?? "",
            is_active: Boolean(t.is_active),
          }
        : { ...EMPTY_TARIFF_FORM }
    );
    setTariffFormOpen(true);
  }

  async function saveTariff() {
    const body = {
      name: tariffForm.name.trim(),
      description: tariffForm.description.trim(),
      max_projects: numOrNull(tariffForm.max_projects),
      max_checks_per_day: numOrNull(tariffForm.max_checks_per_day),
      max_checks_per_month: numOrNull(tariffForm.max_checks_per_month),
      max_file_mb: numOrNull(tariffForm.max_file_mb),
      price: Number(tariffForm.price || 0),
      duration_days: numOrNull(tariffForm.duration_days),
      is_active: tariffForm.is_active,
    };
    if (!body.name) {
      setError("Укажите название тарифа");
      return;
    }
    await act(
      () =>
        tariffForm.id
          ? api.adminPatchTariff(tariffForm.id, body)
          : api.adminCreateTariff(body),
      tariffForm.id ? "Тариф обновлён" : "Тариф создан"
    );
    setTariffFormOpen(false);
  }

  async function deleteTariff(t: AdminTariff) {
    if (!window.confirm(`Удалить тариф «${t.name}»?`)) return;
    await act(() => api.adminDeleteTariff(t.id), "Тариф удалён");
  }

  // ---- Проекты ----
  async function deleteProject(p: AdminProjectRow) {
    if (!window.confirm(`Удалить проект «${p.name}» (№${p.id}) вместе с файлами?`)) return;
    await act(() => api.adminDeleteProject(p.id), "Проект удалён");
  }

  if (loading || !user || user.role !== "admin") {
    return (
      <main className="flex min-h-screen items-center justify-center bg-slate-50">
        <Loader2 className="size-8 animate-spin text-emerald-600" />
      </main>
    );
  }

  return (
    <main className="flex min-h-screen flex-col bg-slate-50">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex size-10 items-center justify-center rounded-xl bg-amber-500 text-base font-bold text-white shadow-sm">
              АП
            </div>
            <div>
              <h1 className="text-xl font-bold text-slate-900">Админ-панель</h1>
              <p className="text-xs text-slate-500">
                Пользователи, тарифы, проекты · {user.email}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <Link
              href="/"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              К проектам
            </Link>
            <button
              type="button"
              onClick={() => void logout()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              <LogOut className="size-4 text-slate-500" /> Выход
            </button>
          </div>
        </div>
      </header>

      <div className="mx-auto w-full max-w-7xl flex-1 px-6 py-6">
        {/* Вкладки */}
        <div className="mb-6 flex flex-wrap gap-2">
          {TABS.map((t) => (
            <button
              key={t.key}
              type="button"
              onClick={() => setTab(t.key)}
              className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold ${
                tab === t.key
                  ? "bg-amber-500 text-white shadow-sm"
                  : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
              }`}
            >
              <t.icon className="size-4" /> {t.label}
            </button>
          ))}
          <div className="ml-auto">
            <button
              type="button"
              onClick={() => void reload()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50"
            >
              <RefreshCw className={`size-4 ${busy ? "animate-spin" : ""}`} /> Обновить
            </button>
          </div>
        </div>

        {error && (
          <div className="mb-4 rounded-lg border border-red-200 bg-red-50 px-4 py-2 text-sm text-red-700">
            {error}
          </div>
        )}
        {notice && (
          <div className="mb-4 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-sm text-emerald-700">
            {notice}
          </div>
        )}

        {/* ===== Пользователи ===== */}
        {tab === "users" && (
          <section className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-base font-bold text-slate-900">Пользователи ({users.length})</h2>
              <div className="flex items-center gap-3">
                <label className="flex items-center gap-1.5 text-xs font-medium text-slate-600">
                  <input
                    type="checkbox"
                    checked={showGuests}
                    onChange={(e) => setShowGuests(e.target.checked)}
                    className="size-3.5"
                  />
                  показывать гостей
                </label>
                <button
                  type="button"
                  onClick={() => {
                    setUserForm(EMPTY_USER_FORM);
                    setUserFormOpen(true);
                  }}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
                >
                  <Plus className="size-4" /> Новый пользователь
                </button>
              </div>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="py-2 pr-3">ID</th>
                    <th className="py-2 pr-3">E-mail / имя</th>
                    <th className="py-2 pr-3">Роль</th>
                    <th className="py-2 pr-3">Тариф / срок</th>
                    <th className="py-2 pr-3">Проекты</th>
                    <th className="py-2 pr-3">Проверки (день/мес)</th>
                    <th className="py-2 pr-3">Статус</th>
                    <th className="py-2 pr-3">Последний вход</th>
                    <th className="py-2 pr-3">Действия</th>
                  </tr>
                </thead>
                <tbody>
                  {users.map((u) => (
                    <tr key={u.id} className="border-b border-slate-100 align-top">
                      <td className="py-2.5 pr-3 font-mono text-slate-500">{u.id}</td>
                      <td className="py-2.5 pr-3">
                        <div className="font-semibold text-slate-800">{u.email}</div>
                        {u.name && <div className="text-slate-500">{u.name}</div>}
                      </td>
                      <td className="py-2.5 pr-3">
                        <span
                          className={`rounded-full px-2 py-0.5 font-semibold ${
                            u.role === "admin"
                              ? "bg-amber-100 text-amber-800"
                              : u.role === "guest"
                                ? "bg-sky-100 text-sky-700"
                                : "bg-slate-100 text-slate-600"
                          }`}
                        >
                          {u.role === "admin" ? "админ" : u.role === "guest" ? "гость" : "юзер"}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3">
                        {u.role === "guest" ? (
                          <div className="text-slate-500">
                            {u.tariff?.name ?? "—"}
                            <div className="text-[11px] text-slate-400">фиксирован (гость)</div>
                          </div>
                        ) : (
                          <>
                            <select
                              value={u.tariff?.id ?? ""}
                              onChange={(e) =>
                                patchUser(
                                  u.id,
                                  { tariff_id: e.target.value ? Number(e.target.value) : null },
                                  "Тариф изменён"
                                )
                              }
                              className="rounded-md border border-slate-300 px-1.5 py-1 text-xs"
                            >
                              <option value="">— нет тарифа —</option>
                              {tariffs.map((t) => (
                                <option key={t.id} value={t.id}>
                                  {t.name}
                                </option>
                              ))}
                            </select>
                            <div className="mt-1 text-slate-500">
                              до {fmtDate(u.tariff_expires_at)}
                              <button
                                type="button"
                                onClick={() =>
                                  patchUser(u.id, { tariff_days: 30 }, "Срок тарифа продлён на 30 дней")
                                }
                                className="ml-1 text-emerald-600 hover:underline"
                              >
                                +30 дн
                              </button>
                            </div>
                          </>
                        )}
                      </td>
                      <td className="py-2.5 pr-3">{u.projects_count}</td>
                      <td className="py-2.5 pr-3">
                        {u.checks.day} / {u.checks.month}
                      </td>
                      <td className="py-2.5 pr-3">
                        {u.role === "guest" ? (
                          <span className="text-[11px] text-slate-400">временная</span>
                        ) : (
                          <button
                            type="button"
                            onClick={() =>
                              patchUser(
                                u.id,
                                { is_active: !u.is_active },
                                u.is_active ? "Пользователь заблокирован" : "Пользователь разблокирован"
                              )
                            }
                            className={`rounded-full px-2 py-0.5 font-semibold ${
                              u.is_active
                                ? "bg-emerald-100 text-emerald-700 hover:bg-emerald-200"
                                : "bg-red-100 text-red-700 hover:bg-red-200"
                            }`}
                          >
                            {u.is_active ? "активен" : "заблокирован"}
                          </button>
                        )}
                      </td>
                      <td className="py-2.5 pr-3 text-slate-500">{fmtDate(u.last_login_at)}</td>
                      <td className="py-2.5 pr-3">
                        <div className="flex items-center gap-1">
                          {u.role !== "guest" && (
                            <button
                              type="button"
                              title="Сбросить пароль"
                              onClick={() => {
                                const pw = window.prompt(`Новый пароль для ${u.email}`);
                                if (pw)
                                  patchUser(u.id, { password: pw }, "Пароль обновлён");
                              }}
                              className="rounded-md border border-slate-200 px-2 py-1 text-slate-600 hover:bg-slate-50"
                            >
                              <Pencil className="size-3.5" />
                            </button>
                          )}
                          <button
                            type="button"
                            title="Удалить пользователя"
                            disabled={u.id === user.id}
                            onClick={() => deleteUser(u)}
                            className="rounded-md border border-slate-200 px-2 py-1 text-red-600 hover:bg-red-50 disabled:opacity-40"
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {/* ===== Тарифы ===== */}
        {tab === "tariffs" && (
          <section className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-base font-bold text-slate-900">
                Тарифы — шаблоны ({tariffs.length})
              </h2>
              <button
                type="button"
                onClick={() => openTariffForm(null)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
              >
                <Plus className="size-4" /> Новый тариф
              </button>
            </div>
            <p className="mb-4 text-xs text-slate-500">
              Пустое поле лимита = без ограничения. Цена хранится в шаблоне для будущего
              подключения оплаты. Назначение тарифа — на вкладке «Пользователи».
            </p>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="py-2 pr-3">Название</th>
                    <th className="py-2 pr-3">Проектов</th>
                    <th className="py-2 pr-3">Проверок в день</th>
                    <th className="py-2 pr-3">Проверок в месяц</th>
                    <th className="py-2 pr-3">Файл, МБ</th>
                    <th className="py-2 pr-3">Цена</th>
                    <th className="py-2 pr-3">Срок, дней</th>
                    <th className="py-2 pr-3">Юзеров</th>
                    <th className="py-2 pr-3">Статус</th>
                    <th className="py-2 pr-3">Действия</th>
                  </tr>
                </thead>
                <tbody>
                  {tariffs.map((t) => (
                    <tr key={t.id} className="border-b border-slate-100">
                      <td className="py-2.5 pr-3">
                        <div className="font-semibold text-slate-800">{t.name}</div>
                        {t.description && (
                          <div className="text-slate-500">{t.description}</div>
                        )}
                      </td>
                      <td className="py-2.5 pr-3">{fmtLimit(t.max_projects)}</td>
                      <td className="py-2.5 pr-3">{fmtLimit(t.max_checks_per_day)}</td>
                      <td className="py-2.5 pr-3">{fmtLimit(t.max_checks_per_month)}</td>
                      <td className="py-2.5 pr-3">{fmtLimit(t.max_file_mb)}</td>
                      <td className="py-2.5 pr-3">
                        {t.price} {t.currency}
                      </td>
                      <td className="py-2.5 pr-3">{fmtLimit(t.duration_days)}</td>
                      <td className="py-2.5 pr-3">{t.users_count ?? 0}</td>
                      <td className="py-2.5 pr-3">
                        <span
                          className={`rounded-full px-2 py-0.5 font-semibold ${
                            t.is_active
                              ? "bg-emerald-100 text-emerald-700"
                              : "bg-slate-100 text-slate-500"
                          }`}
                        >
                          {t.is_active ? "активен" : "выключен"}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3">
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            title="Изменить"
                            onClick={() => openTariffForm(t)}
                            className="rounded-md border border-slate-200 px-2 py-1 text-slate-600 hover:bg-slate-50"
                          >
                            <Pencil className="size-3.5" />
                          </button>
                          <button
                            type="button"
                            title="Удалить"
                            onClick={() => deleteTariff(t)}
                            className="rounded-md border border-slate-200 px-2 py-1 text-red-600 hover:bg-red-50"
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {/* ===== Проекты ===== */}
        {tab === "projects" && (
          <section className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-base font-bold text-slate-900">
                Все проекты ({projects.length})
              </h2>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="py-2 pr-3">ID</th>
                    <th className="py-2 pr-3">Название</th>
                    <th className="py-2 pr-3">Владелец</th>
                    <th className="py-2 pr-3">Файлов</th>
                    <th className="py-2 pr-3">Проверок</th>
                    <th className="py-2 pr-3">Создан</th>
                    <th className="py-2 pr-3">Действия</th>
                  </tr>
                </thead>
                <tbody>
                  {projects.map((p) => (
                    <tr key={p.id} className="border-b border-slate-100">
                      <td className="py-2.5 pr-3 font-mono text-slate-500">{p.id}</td>
                      <td className="py-2.5 pr-3">
                        <Link
                          href={`/project/${p.id}`}
                          className="font-semibold text-slate-800 hover:text-emerald-700 hover:underline"
                        >
                          {p.name}
                        </Link>
                        {p.code && <div className="text-slate-500">{p.code}</div>}
                      </td>
                      <td className="py-2.5 pr-3 text-slate-600">{p.owner_email ?? "—"}</td>
                      <td className="py-2.5 pr-3">{p.files_count}</td>
                      <td className="py-2.5 pr-3">{p.runs_count}</td>
                      <td className="py-2.5 pr-3 text-slate-500">{fmtDate(p.created_at)}</td>
                      <td className="py-2.5 pr-3">
                        <button
                          type="button"
                          title="Удалить проект"
                          onClick={() => deleteProject(p)}
                          className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-red-600 hover:bg-red-50"
                        >
                          <Trash2 className="size-3.5" /> Удалить
                        </button>
                      </td>
                    </tr>
                  ))}
                  {projects.length === 0 && (
                    <tr>
                      <td colSpan={7} className="py-6 text-center text-slate-400">
                        Проектов пока нет
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {/* ===== Статистика ===== */}
        {tab === "stats" && stats && (
          <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <div className="rounded-2xl border border-slate-200 bg-white p-5">
              <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                Пользователи
              </div>
              <div className="mt-2 text-3xl font-bold text-slate-900">{stats.users.total}</div>
              <div className="text-xs text-slate-500">
                активных: {stats.users.active}
              </div>
            </div>
            <div className="rounded-2xl border border-sky-200 bg-sky-50/50 p-5">
              <div className="text-xs font-semibold uppercase tracking-wide text-sky-700">
                Гости (без входа)
              </div>
              <div className="mt-2 text-3xl font-bold text-slate-900">{stats.guests.active}</div>
              <div className="text-xs text-slate-500">
                их проектов: {stats.guests.projects} · хранение {stats.guests.ttl_hours} ч
              </div>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-5">
              <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                Проекты
              </div>
              <div className="mt-2 text-3xl font-bold text-slate-900">{stats.projects.total}</div>
              <div className="text-xs text-slate-500">
                файлов: {stats.projects.files} · объём: {stats.projects.storage_mb} МБ
              </div>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-5">
              <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                Проверки
              </div>
              <div className="mt-2 text-3xl font-bold text-slate-900">{stats.checks.total}</div>
              <div className="text-xs text-slate-500">
                сегодня: {stats.checks.today} · за месяц: {stats.checks.month}
              </div>
            </div>
          </section>
        )}
      </div>

      {/* Модалка: новый пользователь */}
      {userFormOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4">
          <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-xl">
            <h3 className="mb-4 text-base font-bold text-slate-900">Новый пользователь</h3>
            <div className="grid grid-cols-1 gap-3 text-xs">
              <label className="block">
                <span className="mb-1 block font-semibold text-slate-700">E-mail *</span>
                <input
                  type="email"
                  value={userForm.email}
                  onChange={(e) => setUserForm({ ...userForm, email: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  placeholder="user@example.com"
                />
              </label>
              <label className="block">
                <span className="mb-1 block font-semibold text-slate-700">Имя</span>
                <input
                  type="text"
                  value={userForm.name}
                  onChange={(e) => setUserForm({ ...userForm, name: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </label>
              <label className="block">
                <span className="mb-1 block font-semibold text-slate-700">Пароль *</span>
                <input
                  type="text"
                  value={userForm.password}
                  onChange={(e) => setUserForm({ ...userForm, password: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  placeholder="не менее 6 символов"
                />
              </label>
              <div className="grid grid-cols-3 gap-3">
                <label className="block">
                  <span className="mb-1 block font-semibold text-slate-700">Роль</span>
                  <select
                    value={userForm.role}
                    onChange={(e) =>
                      setUserForm({ ...userForm, role: e.target.value as "user" | "admin" })
                    }
                    className="w-full rounded-lg border border-slate-300 px-2 py-2 text-sm"
                  >
                    <option value="user">юзер</option>
                    <option value="admin">админ</option>
                  </select>
                </label>
                <label className="block">
                  <span className="mb-1 block font-semibold text-slate-700">Тариф</span>
                  <select
                    value={userForm.tariff_id}
                    onChange={(e) => setUserForm({ ...userForm, tariff_id: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-2 py-2 text-sm"
                  >
                    <option value="">— нет —</option>
                    {tariffs
                      .filter((t) => t.is_active)
                      .map((t) => (
                        <option key={t.id} value={t.id}>
                          {t.name}
                        </option>
                      ))}
                  </select>
                </label>
                <label className="block">
                  <span className="mb-1 block font-semibold text-slate-700">Срок, дней</span>
                  <input
                    type="number"
                    min="1"
                    value={userForm.tariff_days}
                    onChange={(e) => setUserForm({ ...userForm, tariff_days: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-2 py-2 text-sm"
                    placeholder="365"
                  />
                </label>
              </div>
            </div>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setUserFormOpen(false)}
                className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
              >
                Отмена
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void createUser()}
                className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
              >
                {busy && <Loader2 className="size-4 animate-spin" />} Создать
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Модалка: тариф */}
      {tariffFormOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4">
          <div className="max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-2xl bg-white p-6 shadow-xl">
            <h3 className="mb-4 text-base font-bold text-slate-900">
              {tariffForm.id ? `Тариф «${tariffForm.name}»` : "Новый тариф"}
            </h3>
            <div className="grid grid-cols-1 gap-3 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <label className="block">
                  <span className="mb-1 block font-semibold text-slate-700">Название *</span>
                  <input
                    type="text"
                    value={tariffForm.name}
                    onChange={(e) => setTariffForm({ ...tariffForm, name: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </label>
                <label className="block">
                  <span className="mb-1 block font-semibold text-slate-700">
                    Цена (для будущей оплаты)
                  </span>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={tariffForm.price}
                    onChange={(e) => setTariffForm({ ...tariffForm, price: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </label>
              </div>
              <label className="block">
                <span className="mb-1 block font-semibold text-slate-700">Описание</span>
                <input
                  type="text"
                  value={tariffForm.description}
                  onChange={(e) => setTariffForm({ ...tariffForm, description: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </label>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
                <label className="block">
                  <span className="mb-1 block font-semibold text-slate-700">Проектов</span>
                  <input
                    type="number"
                    min="1"
                    value={tariffForm.max_projects}
                    onChange={(e) => setTariffForm({ ...tariffForm, max_projects: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-2 py-2 text-sm"
                    placeholder="∞"
                  />
                </label>
                <label className="block">
                  <span className="mb-1 block font-semibold text-slate-700">Проверок/день</span>
                  <input
                    type="number"
                    min="1"
                    value={tariffForm.max_checks_per_day}
                    onChange={(e) =>
                      setTariffForm({ ...tariffForm, max_checks_per_day: e.target.value })
                    }
                    className="w-full rounded-lg border border-slate-300 px-2 py-2 text-sm"
                    placeholder="∞"
                  />
                </label>
                <label className="block">
                  <span className="mb-1 block font-semibold text-slate-700">Проверок/мес</span>
                  <input
                    type="number"
                    min="1"
                    value={tariffForm.max_checks_per_month}
                    onChange={(e) =>
                      setTariffForm({ ...tariffForm, max_checks_per_month: e.target.value })
                    }
                    className="w-full rounded-lg border border-slate-300 px-2 py-2 text-sm"
                    placeholder="∞"
                  />
                </label>
                <label className="block">
                  <span className="mb-1 block font-semibold text-slate-700">Файл, МБ</span>
                  <input
                    type="number"
                    min="1"
                    value={tariffForm.max_file_mb}
                    onChange={(e) => setTariffForm({ ...tariffForm, max_file_mb: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-2 py-2 text-sm"
                    placeholder="∞"
                  />
                </label>
                <label className="block">
                  <span className="mb-1 block font-semibold text-slate-700">Срок, дней</span>
                  <input
                    type="number"
                    min="1"
                    value={tariffForm.duration_days}
                    onChange={(e) =>
                      setTariffForm({ ...tariffForm, duration_days: e.target.value })
                    }
                    className="w-full rounded-lg border border-slate-300 px-2 py-2 text-sm"
                  />
                </label>
              </div>
              {tariffForm.name.trim() === "Гостевой" && (
                <p className="rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-[11px] leading-relaxed text-sky-800">
                  Гостевой тариф применяется к анонимным посетителям: лимиты действуют для
                  каждого гостя отдельно, срок фиксирован — проекты гостя удаляются через{" "}
                  {stats?.guests.ttl_hours ?? 12} часов. Удалить его нельзя, можно только
                  отключить (тогда гостям будет запрещено создавать проекты и запускать проверки).
                </p>
              )}
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={tariffForm.is_active}
                  onChange={(e) => setTariffForm({ ...tariffForm, is_active: e.target.checked })}
                />
                <span className="font-semibold text-slate-700">Тариф активен (доступен для назначения)</span>
              </label>
            </div>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setTariffFormOpen(false)}
                className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
              >
                Отмена
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void saveTariff()}
                className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
              >
                {busy && <Loader2 className="size-4 animate-spin" />} Сохранить
              </button>
            </div>
          </div>
        </div>
      )}
    </main>
  );
}
