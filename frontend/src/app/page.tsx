/**
 * Главная страница — хаб проектов.
 * По центру: кнопка «Создать проект» (открывает окно реквизитов)
 * и таблица существующих проектов с кнопками «Выбрать» и «Удалить».
 */
"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Building2, FolderPlus, Library, Loader2, Trash2 } from "lucide-react";
import { api, type PriceZoneOption, type Project, type ProjectCreate } from "@/lib/api";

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

  const [modalOpen, setModalOpen] = useState(false);
  const [form, setForm] = useState<ProjectCreate>(EMPTY_FORM);
  const [actionError, setActionError] = useState<string | null>(null);

  const projectsQuery = useQuery({
    queryKey: ["projects"],
    queryFn: api.listProjects,
  });

  // Ценовые зоны — выпадающий список, грузится из справочника ФГИС ЦС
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

  return (
    <main className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto max-w-5xl px-6 py-5 flex items-start justify-between">
          <div>
            <h1 className="text-2xl font-bold text-slate-900">СметаЭксперт</h1>
            <p className="mt-1 text-sm text-slate-600">
              Пакетная проверка сметной документации (.gge / .gsfx / .xml) по XSD-схемам Минстроя и
              перекрёстным правилам
            </p>
          </div>
          <Link
            href="/reference"
            className="inline-flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-600 hover:bg-slate-50"
            title="Справочники: ФСНБ, индексы, ценовые зоны"
          >
            <Library className="size-4" /> Справочники
          </Link>
        </div>
      </header>

      <div className="mx-auto max-w-5xl px-6 py-10">
        {/* Создание проекта */}
        <section className="rounded-2xl border border-slate-200 bg-white p-8 shadow-sm text-center">
          <div className="mx-auto mb-4 flex size-14 items-center justify-center rounded-full bg-emerald-50">
            <FolderPlus className="size-7 text-emerald-600" />
          </div>
          <h2 className="text-lg font-semibold text-slate-900">Создать проект</h2>
          <p className="mt-1 text-sm text-slate-500">
            Нажмите кнопку, задайте реквизиты стройки (все необязательные) — и загрузите
            файлы группой или целой папкой
          </p>
          <button
            type="button"
            onClick={() => {
              setActionError(null);
              setForm(EMPTY_FORM);
              setModalOpen(true);
            }}
            className="mt-5 inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-6 py-2.5 text-sm font-semibold text-white hover:bg-emerald-700"
          >
            <FolderPlus className="size-4" /> Создать проект
          </button>
        </section>

        {actionError && (
          <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            {actionError}
          </div>
        )}

        {/* Список существующих проектов */}
        <section className="mt-8">
          <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold uppercase tracking-wide text-slate-500">
            <Building2 className="size-4" /> Существующие проекты
          </h3>

          {projectsQuery.isLoading ? (
            <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-500">
              <Loader2 className="size-4 animate-spin" /> Загрузка списка проектов…
            </div>
          ) : projects.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white/60 p-8 text-center text-sm text-slate-500">
              Проектов пока нет. Создайте первый проект по кнопке выше.
            </div>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm">
              <table className="w-full text-sm">
                <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="px-3 py-3 text-left w-12">№ п/п</th>
                    <th className="px-3 py-3 text-left w-40">Шифр</th>
                    <th className="px-3 py-3 text-left">Название</th>
                    <th className="px-3 py-3 text-right w-48">Действия</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {projects.map((p: Project, i) => (
                    <tr key={p.id} className="hover:bg-slate-50/60">
                      <td className="px-3 py-3 text-slate-500">{i + 1}</td>
                      <td className="px-3 py-3 font-mono text-slate-700">{p.code || "—"}</td>
                      <td className="px-3 py-3 font-medium text-slate-900">{p.name}</td>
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
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-500 hover:border-rose-200 hover:bg-rose-50 hover:text-rose-700 disabled:opacity-50"
                            title="Удалить проект"
                          >
                            <Trash2 className="size-4" /> Удалить
                          </button>
                          <button
                            type="button"
                            onClick={() => router.push(`/project/${p.id}`)}
                            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700"
                          >
                            Выбрать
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

      {/* Диалог создания проекта */}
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
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-100 bg-white"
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
