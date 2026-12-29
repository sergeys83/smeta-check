/**
 * Главная страница — хаб проектов.
 * Включает быструю загрузку смет в 1 клик (создание проекта + загрузка файлов),
 * создание проекта с реквизитами, список проектов и юридический дисклеймер.
 */
"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BookOpen,
  Building2,
  CheckCircle2,
  FolderOpen,
  FolderPlus,
  Library,
  Loader2,
  LogOut,
  ShieldCheck,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { api, type Project, type ProjectCreate } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";

const EMPTY_FORM: ProjectCreate = {
  name: "",
  code: "",
  obj_date: "",
  price_zone: "",
  address: "",
};

export default function Home() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { user, loading, logout, refresh } = useAuth();

  // Гостевой режим: без сессии запросим гостевую учётную запись.
  // Если и это не удалось (бэкенд недоступен) — покажем заглушку ниже.
  useEffect(() => {
    if (!loading && !user) void refresh();
  }, [user, loading, refresh]);

  const [modalOpen, setModalOpen] = useState(false);
  const [form, setForm] = useState<ProjectCreate>(EMPTY_FORM);
  const [actionError, setActionError] = useState<string | null>(null);
  const [quickUploading, setQuickUploading] = useState(false);
  const [dragOver, setDragOver] = useState(false);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const folderInputRef = useRef<HTMLInputElement | null>(null);

  const projectsQuery = useQuery({
    queryKey: ["projects"],
    queryFn: api.listProjects,
    enabled: Boolean(user), // ждём готовности сессии (в т.ч. гостевой)
  });

  const priceZonesQuery = useQuery({
    queryKey: ["price-zones-all"],
    queryFn: api.listPriceZones,
    staleTime: 5 * 60 * 1000,
  });
  const priceZones = priceZonesQuery.data?.zones ?? [];

  const createMutation = useMutation({
    mutationFn: (data: ProjectCreate) => api.createProject(data),
    onSuccess: (project) => {
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      setModalOpen(false);
      setForm(EMPTY_FORM);
      router.push(`/project/${project.id}`);
    },
    onError: (e: Error) => setActionError(e.message),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: number) => api.deleteProject(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["projects"] }),
    onError: (e: Error) => setActionError(e.message),
  });

  const projects = projectsQuery.data?.projects ?? [];

  const setField = (key: keyof ProjectCreate, value: string) =>
    setForm((f) => ({ ...f, [key]: value }));

  const submitCreate = () => {
    setActionError(null);
    createMutation.mutate(form);
  };

  const handleQuickUpload = async (fileList: FileList | File[]) => {
    const files = Array.from(fileList);
    if (!files.length || quickUploading) return;
    setActionError(null);
    setQuickUploading(true);
    try {
      const base = files[0].name.replace(/\.[^.]+$/, "").slice(0, 60);
      const autoName =
        files.length === 1 ? base : `Пакет (${files.length} файл.) — ${base}`;
      const project = await api.createProject({
        name: autoName,
        code: "",
        obj_date: "",
        price_zone: "",
        address: "",
      });
      await api.uploadFiles(String(project.id), files);
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      router.push(`/project/${project.id}`);
    } catch (e) {
      setActionError(
        e instanceof Error ? e.message : "Не удалось создать проект и загрузить файлы"
      );
      setQuickUploading(false);
    }
  };

  return (
    <main className="flex min-h-screen flex-col bg-slate-50">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex size-10 items-center justify-center rounded-xl bg-emerald-600 text-base font-bold text-white shadow-sm">
              СЭ
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-xl font-bold text-slate-900">СметаЭксперт</h1>
                <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                  XML / GGE 3.01
                </span>
              </div>
              <p className="text-xs text-slate-500">
                Автоматизированный технический аудит сметной документации по XSD-схемам и методикам Минстроя РФ
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {user?.role === "admin" && (
              <Link
                href="/admin"
                className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-800 hover:bg-amber-100"
              >
                <ShieldCheck className="size-4" /> Админ-панель
              </Link>
            )}
            {user?.role === "guest" && (
              <div className="flex items-center gap-2 rounded-lg border border-sky-200 bg-sky-50 px-3 py-1.5">
                <div className="text-right">
                  <div className="text-xs font-semibold text-slate-800">Гостевой режим</div>
                  <div className="text-[11px] text-slate-500">
                    проекты хранятся {user.guest_ttl_hours ?? 12} ч
                    {user.tariff ? ` · ${user.tariff.name}` : ""}
                  </div>
                </div>
                <Link
                  href="/login"
                  className="rounded-lg border border-sky-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-sky-700 hover:bg-sky-100"
                >
                  Войти
                </Link>
              </div>
            )}
            {user && user.role !== "guest" && (
              <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5">
                <div className="text-right">
                  <div className="text-xs font-semibold text-slate-800">{user.email}</div>
                  <div className="text-[11px] text-slate-500">
                    {user.role === "admin" ? "Администратор" : "Пользователь"}
                    {user.tariff ? ` · ${user.tariff.name}` : ""}
                    {user.tariff?.expired ? " · срок истёк" : ""}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => void logout()}
                  title="Выйти"
                  className="inline-flex size-8 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 hover:text-slate-700"
                >
                  <LogOut className="size-4" />
                </button>
              </div>
            )}
            {!user && loading && (
              <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-500">
                <Loader2 className="size-3.5 animate-spin" /> Подключение…
              </div>
            )}
            <Link
              href="/rules"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              <BookOpen className="size-4 text-emerald-600" /> Реестр правил
            </Link>
            <Link
              href="/reference"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              title="Справочники: ФСНБ, индексы, ценовые зоны"
            >
              <Library className="size-4 text-emerald-600" /> Справочники
            </Link>
            <button
              type="button"
              onClick={() => {
                setActionError(null);
                setForm(EMPTY_FORM);
                setModalOpen(true);
              }}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
            >
              <FolderPlus className="size-4" /> Новый проект
            </button>
          </div>
        </div>
      </header>

      <div className="mx-auto w-full max-w-6xl flex-1 px-6 py-8">
        {user?.role === "guest" && (
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-xs leading-relaxed text-sky-900">
            <span>
              Вы работаете без входа (гость): проекты и файлы автоматически удаляются через{" "}
              <b>{user.guest_ttl_hours ?? 12} часов</b>, лимиты проверок заданы гостевым тарифом.
              Войдите в учётную запись, чтобы хранить проекты постоянно.
            </span>
            <Link
              href="/login"
              className="shrink-0 rounded-lg bg-sky-600 px-3 py-1.5 font-semibold text-white hover:bg-sky-700"
            >
              Войти
            </Link>
          </div>
        )}
        {!user && !loading && (
          <div className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-600">
            Не удалось подключиться к серверу. Проверьте, что бэкенд запущен, и{" "}
            <button
              type="button"
              onClick={() => void refresh()}
              className="font-semibold text-emerald-700 hover:underline"
            >
              повторите подключение
            </button>
            .
          </div>
        )}

        <section className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragOver(true);
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragOver(false);
              if (e.dataTransfer.files?.length) {
                handleQuickUpload(e.dataTransfer.files);
              }
            }}
            className={`lg:col-span-7 flex flex-col items-center justify-center rounded-2xl border-2 border-dashed p-8 text-center transition ${
              dragOver
                ? "border-emerald-500 bg-emerald-50/70"
                : "border-slate-300 bg-white hover:border-emerald-400"
            }`}
          >
            <div className="mb-3 flex size-14 items-center justify-center rounded-full bg-emerald-50">
              {quickUploading ? (
                <Loader2 className="size-7 animate-spin text-emerald-600" />
              ) : (
                <UploadCloud className="size-7 text-emerald-600" />
              )}
            </div>
            <h2 className="text-lg font-bold text-slate-900">
              {quickUploading
                ? "Создаём проект и загружаем файлы…"
                : "Перетащите файлы смет сюда для проверки"}
            </h2>
            <p className="mt-1.5 max-w-md text-xs leading-relaxed text-slate-500">
              Поддерживаются <b className="text-slate-700">.gge, .xml, .gsfx, .xlsx, .pdf</b> и{" "}
              <b className="text-slate-700">.zip</b>-архивы. Проект создастся автоматически, реквизиты можно уточнить позже.
            </p>

            <div className="mt-5 flex flex-wrap items-center justify-center gap-2.5">
              <button
                type="button"
                disabled={quickUploading}
                onClick={() => fileInputRef.current?.click()}
                className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
              >
                <UploadCloud className="size-4" /> Выбрать файлы
              </button>
              <button
                type="button"
                disabled={quickUploading}
                onClick={() => folderInputRef.current?.click()}
                className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-50"
              >
                <FolderOpen className="size-4" /> Выбрать папку целиком
              </button>
              <button
                type="button"
                disabled={quickUploading}
                onClick={() => {
                  setActionError(null);
                  setForm(EMPTY_FORM);
                  setModalOpen(true);
                }}
                className="rounded-lg px-3 py-2 text-xs font-medium text-slate-500 hover:text-slate-800"
              >
                Задать реквизиты вручную
              </button>
            </div>

            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept=".gge,.xml,.gsfx,.xlsx,.xls,.pdf,.zip"
              className="hidden"
              onChange={(e) => {
                if (e.target.files?.length) handleQuickUpload(e.target.files);
              }}
            />
            <input
              ref={folderInputRef}
              type="file"
              multiple
              webkitdirectory="true"
              className="hidden"
              onChange={(e) => {
                if (e.target.files?.length) handleQuickUpload(e.target.files);
              }}
            />
          </div>

          <div className="lg:col-span-5 flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-6">
            <div className="space-y-3">
              <div className="text-xs font-bold uppercase tracking-wider text-emerald-700">
                Возможности проверки
              </div>
              <ul className="space-y-2.5 text-xs text-slate-600">
                <li className="flex items-start gap-2">
                  <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-emerald-600" />
                  <span>
                    <b className="text-slate-800">XSD-контроль:</b> проверка структуры XML по актуальным схемам Минстроя РФ (3.01 / 4.01 / 4.02).
                  </span>
                </li>
                <li className="flex items-start gap-2">
                  <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-emerald-600" />
                  <span>
                    <b className="text-slate-800">Сверка со справочниками:</b> ФСНБ-2022/2020, индексы, ценовые зоны, НР и СП.
                  </span>
                </li>
                <li className="flex items-start gap-2">
                  <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-emerald-600" />
                  <span>
                    <b className="text-slate-800">Перекрёстный аудит:</b> стыковка ЛСР ↔ ОСР ↔ ССРСС, проверка на «доб.» и «искл.», сверка ВОР и КАЦ.
                  </span>
                </li>
                <li className="flex items-start gap-2">
                  <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-emerald-600" />
                  <span>
                    <b className="text-slate-800">Протокол в Excel:</b> выгрузка сводного отчёта с привязкой к смете и позиции.
                  </span>
                </li>
              </ul>
            </div>

            <div className="mt-4 flex items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-[11px] text-slate-600">
              <span>Полный каталог алгоритмов проверки</span>
              <Link
                href="/rules"
                className="shrink-0 font-semibold text-emerald-700 hover:underline"
              >
                Открыть реестр →
              </Link>
            </div>
          </div>
        </section>

        {actionError && (
          <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            {actionError}
          </div>
        )}

        <section className="mt-8">
          <h3 className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
            <Building2 className="size-4" /> Существующие проекты ({projects.length})
          </h3>

          {projectsQuery.isLoading ? (
            <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-500">
              <Loader2 className="size-4 animate-spin" /> Загрузка списка проектов…
            </div>
          ) : projects.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white/60 p-8 text-center text-sm text-slate-500">
              Проектов пока нет. Перетащите файлы смет в окно выше или нажмите «Новый проект».
            </div>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm">
              <table className="w-full text-sm">
                <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="w-12 px-3 py-3 text-left">№ п/п</th>
                    <th className="w-40 px-3 py-3 text-left">Шифр</th>
                    <th className="px-3 py-3 text-left">Название</th>
                    <th className="w-48 px-3 py-3 text-right">Действия</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {projects.map((p: Project, i) => (
                    <tr key={p.id} className="hover:bg-slate-50/60">
                      <td className="px-3 py-3 text-slate-500">{i + 1}</td>
                      <td className="px-3 py-3 font-mono text-slate-700">{p.code || "—"}</td>
                      <td className="px-3 py-3 font-medium text-slate-900">
                        <Link
                          href={`/project/${p.id}`}
                          className="hover:text-emerald-700"
                        >
                          {p.name}
                        </Link>
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex items-center justify-end gap-2">
                          <button
                            type="button"
                            onClick={() => {
                              if (confirm(`Удалить проект «${p.name}» вместе с файлами?`)) {
                                setActionError(null);
                                deleteMutation.mutate(p.id);
                              }
                            }}
                            disabled={deleteMutation.isPending}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-500 hover:border-rose-200 hover:bg-rose-50 hover:text-rose-700 disabled:opacity-50"
                            title="Удалить проект"
                          >
                            <Trash2 className="size-3.5" /> Удалить
                          </button>
                          <button
                            type="button"
                            onClick={() => router.push(`/project/${p.id}`)}
                            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                          >
                            Открыть
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>

      <footer className="mt-10 border-t border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-3 px-6 py-4 text-[11px] text-slate-500 sm:flex-row sm:items-center">
          <p className="max-w-3xl leading-relaxed">
            Сервис «СметаЭксперт» является независимым программным инструментом автоматизированной технической проверки сметной документации и не связан с ФАУ «Главгосэкспертиза России». Результаты проверки носят информационно-справочный характер.
          </p>
          <span className="shrink-0 text-slate-400">© 2026 СметаЭксперт</span>
        </div>
      </footer>

      {modalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-xl">
            <h2 className="text-lg font-semibold text-slate-900">Новый проект</h2>
            <p className="mt-1 text-sm text-slate-500">
              Реквизиты необязательны — их можно заполнить позже
            </p>

            <form
              className="mt-4 space-y-3"
              onSubmit={(e) => {
                e.preventDefault();
                submitCreate();
              }}
            >
              <Field label="Название объекта">
                <input
                  type="text"
                  value={form.name}
                  onChange={(e) => setField("name", e.target.value)}
                  placeholder="например, Жилой дом по ул. Ленина"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-100"
                />
              </Field>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <Field label="Шифр">
                  <input
                    type="text"
                    value={form.code}
                    onChange={(e) => setField("code", e.target.value)}
                    placeholder="например, 38.2023_003-СМ2"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-100"
                  />
                </Field>
                <Field label="Дата">
                  <input
                    type="date"
                    value={form.obj_date}
                    onChange={(e) => setField("obj_date", e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-100"
                  />
                </Field>
              </div>
              <Field label="Ценовая зона">
                {priceZonesQuery.isLoading ? (
                  <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-500">
                    <Loader2 className="size-3 animate-spin" /> Загрузка справочника…
                  </div>
                ) : priceZones.length === 0 ? (
                  <select
                    disabled
                    className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-400"
                  >
                    <option>Справочник ценовых зон не загружен</option>
                  </select>
                ) : (
                  <select
                    value={form.price_zone}
                    onChange={(e) => setField("price_zone", e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-100"
                  >
                    <option value="">— не выбрано —</option>
                    {priceZones.map((z) => (
                      <option key={`${z.subject_code}-${z.price_zone_code}`} value={z.label}>
                        {z.label}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
              <Field label="Адрес">
                <input
                  type="text"
                  value={form.address}
                  onChange={(e) => setField("address", e.target.value)}
                  placeholder="адрес объекта строительства"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-100"
                />
              </Field>

              {createMutation.isError && (
                <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800">
                  {createMutation.error.message}
                </div>
              )}

              <div className="flex justify-end gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => setModalOpen(false)}
                  className="rounded-lg border border-slate-200 px-4 py-2 text-sm text-slate-600 hover:bg-slate-50"
                >
                  Отмена
                </button>
                <button
                  type="submit"
                  disabled={createMutation.isPending}
                  className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-5 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:bg-slate-300"
                >
                  {createMutation.isPending ? (
                    <>
                      <Loader2 className="size-4 animate-spin" /> Создаём…
                    </>
                  ) : (
                    "Применить"
                  )}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </main>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs font-medium uppercase tracking-wide text-slate-500">
        {label}
      </span>
      {children}
    </label>
  );
}
