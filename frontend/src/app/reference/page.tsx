/**
 * Справочники: две вкладки.
 *  1. «Поиск кода» — проверка кода расценки/ресурса в ФСНБ-2022/2020 по параметрам Swagger.
 *  2. «ФСНБ 2022 изм. 20» — загрузка XML-файлов базы в дополнение 20, индексация,
 *     интерактивный просмотр расценок по содержанию (Сборник → Отдел → Раздел → Таблица),
 *     пагинированный список норм, карточка расценки с ресурсами.
 */
"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ChevronRight,
  Database,
  FolderTree,
  Library,
  Loader2,
  RefreshCw,
  Search,
  Upload,
} from "lucide-react";
import {
  api,
  type FsnbLookupResponse,
  type FsnbNormItem,
  type FsnbResource,
} from "@/lib/api";

const SUPPLEMENT = "20"; // дополнение № 20 ФСНБ-2022

type TabKey = "lookup" | "browser" | "splits";

export default function ReferencePage() {
  const [tab, setTab] = useState<TabKey>("lookup");

  return (
    <main className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto max-w-6xl px-6 py-5">
          <a
            href="/"
            className="mb-1 inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800"
          >
            ← На главную
          </a>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-slate-900">
            <Library className="size-6 text-emerald-600" /> Справочники
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Поиск расценок и ресурсов в ФСНБ-2022 / ФСНБ-2020 и интерактивный просмотр баз
          </p>
        </div>
      </header>

      <div className="mx-auto max-w-6xl px-6 py-6">
        {/* Вкладки */}
        <div className="mb-5 flex gap-1 border-b border-slate-200">
          <TabButton active={tab === "lookup"} onClick={() => setTab("lookup")} icon={<Search className="size-4" />}>
            Поиск кода
          </TabButton>
          <TabButton active={tab === "browser"} onClick={() => setTab("browser")} icon={<Database className="size-4" />}>
            ФСНБ 2022 изм. 20
          </TabButton>
        </div>

        {tab === "lookup" ? <LookupTab /> : <BrowseTab />}
      </div>
    </main>
  );
}

function TabButton({
  active,
  onClick,
  icon,
  children,
}: {
  active: boolean;
  onClick: () => void;
  icon: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition-colors ${
        active
          ? "border-emerald-600 text-emerald-700"
          : "border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-700"
      }`}
    >
      {icon}
      {children}
    </button>
  );
}

function SplitFormsTab() {
  const queryClient = useQueryClient();
  const [region, setRegion] = useState("52");
  const [period, setPeriod] = useState("2026-Q2");
  const [searchCode, setSearchCode] = useState("");
  const [lookupParams, setLookupParams] = useState<{ region: string; period: string; code: string } | null>(null);

  const statusQuery = useQuery({
    queryKey: ["indices-status"],
    queryFn: api.getIndicesStatus,
  });

  const uploadMutation = useMutation({
    mutationFn: (files: File[]) => api.uploadSplitForms(files),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["indices-status"] }),
  });

  const reindexMutation = useMutation({
    mutationFn: () => api.indexSplitForms(true),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["indices-status"] }),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: number) => api.deleteSplitForm(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["indices-status"] }),
  });

  const lookupQuery = useQuery({
    queryKey: ["split-lookup", lookupParams],
    queryFn: () => api.lookupSplitCode(lookupParams!.region, lookupParams!.period, lookupParams!.code),
    enabled: lookupParams !== null,
  });

  const indexedSplits = statusQuery.data?.split_forms.indexed ?? [];
  const availableSplits = statusQuery.data?.split_forms.available_files ?? [];

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-800">
              <Database className="size-4 text-emerald-600" /> Сплит-формы ФГИС ЦС (РИМ)
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              Загрузите официальные сплит-формы в формате .xlsx или .csv (код региона и квартал определяются автоматически)
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700">
              <Upload className="size-4" />
              Загрузить сплит-форму (.xlsx / .csv)
              <input
                type="file"
                accept=".xlsx,.csv"
                multiple
                className="hidden"
                onChange={(e) => e.target.files && e.target.files.length > 0 && uploadMutation.mutate(Array.from(e.target.files))}
              />
            </label>
            <button
              type="button"
              onClick={() => reindexMutation.mutate()}
              disabled={reindexMutation.isPending || availableSplits.length === 0}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              {reindexMutation.isPending ? <Loader2 className="size-4 animate-spin" /> : <RefreshCw className="size-4" />}
              Индексировать папку ({availableSplits.length})
            </button>
          </div>
        </div>

        {uploadMutation.data && (
          <div className="mt-3 rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
            Загружено файлов: {uploadMutation.data.saved.length}
            {uploadMutation.data.skipped.length > 0 && (
              <div className="mt-1 text-rose-700">Ошибки: {uploadMutation.data.skipped.join("; ")}</div>
            )}
          </div>
        )}
        {uploadMutation.isError && (
          <div className="mt-3 text-xs text-rose-700">Ошибка: {(uploadMutation.error as Error).message}</div>
        )}

        <div className="mt-4 overflow-x-auto rounded-lg border border-slate-200">
          <table className="min-w-full border-collapse text-sm">
            <thead className="bg-slate-100 text-slate-600">
              <tr>
                <th className="border-r border-slate-200 px-3 py-2 text-left font-medium">Субъект РФ</th>
                <th className="border-r border-slate-200 px-3 py-2 text-left font-medium">Период</th>
                <th className="border-r border-slate-200 px-3 py-2 text-left font-medium">Файл</th>
                <th className="border-r border-slate-200 px-3 py-2 text-right font-medium">Записей</th>
                <th className="px-3 py-2 text-right font-medium">Действие</th>
              </tr>
            </thead>
            <tbody>
              {indexedSplits.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-3 py-6 text-center text-slate-500">
                    Сплит-формы ещё не проиндексированы. Загрузите .xlsx / .csv или нажмите «Индексировать папку».
                  </td>
                </tr>
              ) : (
                indexedSplits.map((row) => (
                  <tr key={row.id} className="border-t border-slate-200">
                    <td className="border-r border-slate-200 px-3 py-2 font-mono">{row.region_code}</td>
                    <td className="border-r border-slate-200 px-3 py-2 font-mono">{row.period || "—"}</td>
                    <td className="border-r border-slate-200 px-3 py-2 text-slate-800">{row.filename}</td>
                    <td className="border-r border-slate-200 px-3 py-2 text-right tabular-nums">{row.records_count.toLocaleString("ru-RU")}</td>
                    <td className="px-3 py-2 text-right">
                      <button
                        type="button"
                        onClick={() => deleteMutation.mutate(row.id)}
                        className="text-xs text-rose-600 hover:underline"
                      >
                        Удалить
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h3 className="mb-3 text-sm font-semibold text-slate-800">Проверка актуальной цены / индекса по сплит-форме</h3>
        <form
          className="grid grid-cols-1 gap-3 sm:grid-cols-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (searchCode.trim()) setLookupParams({ region: region.trim(), period: period.trim(), code: searchCode.trim() });
          }}
        >
          <input value={region} onChange={(e) => setRegion(e.target.value)} placeholder="Код региона (52)" className="rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          <input value={period} onChange={(e) => setPeriod(e.target.value)} placeholder="Период (2026-Q2)" className="rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          <input value={searchCode} onChange={(e) => setSearchCode(e.target.value)} placeholder="Код (1-100-29, 3-200-03, 01.1...)" className="rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          <button type="submit" className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700">
            Проверить
          </button>
        </form>
        {lookupQuery.data && (
          <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm">
            {lookupQuery.data.found && lookupQuery.data.item ? (
              <div className="space-y-1">
                <div className="font-medium text-emerald-700">{lookupQuery.data.item.name}</div>
                <div className="text-xs text-slate-600">
                  Текущая цена: <b>{lookupQuery.data.item.price_cur || "—"} руб.</b> · Баз. цена: {lookupQuery.data.item.price_base || "—"} · Индекс ГОСР: {lookupQuery.data.item.index_val || "—"}
                </div>
              </div>
            ) : (
              <span className="text-slate-600">Код не найден в сплит-форме для выбранного региона и периода.</span>
            )}
          </div>
        )}
      </section>
    </div>
  );
}


// ====================== Вкладка 1: Поиск кода ======================

const PREFIX_OPTIONS = [
  { value: "", label: "(авто)" },
  { value: "ГЭСН", label: "ГЭСН" },
  { value: "ГЭСНм", label: "ГЭСНм" },
  { value: "ГЭСНп", label: "ГЭСНп" },
  { value: "ГЭСНр", label: "ГЭСНр" },
  { value: "ФЕР", label: "ФЕР" },
  { value: "ФЕРм", label: "ФЕРм" },
  { value: "ФЕРп", label: "ФЕРп" },
  { value: "ФССЦ", label: "ФССЦ" },
  { value: "ФСЭМ", label: "ФСЭМ" },
  { value: "ФСБЦ", label: "ФСБЦ" },
];

interface Submitted {
  code: string;
  baseYear: string;
  prefix: string;
  supplement: string;
}

function LookupTab() {
  const [code, setCode] = useState("");
  const [baseYear, setBaseYear] = useState<"2022" | "2020">("2022");
  const [prefix, setPrefix] = useState("");
  const [supplement, setSupplement] = useState("");
  const [submitted, setSubmitted] = useState<Submitted | null>(null);

  const lookup = useQuery({
    queryKey: ["fsnb-lookup", submitted],
    queryFn: () =>
      api.lookupFsnb(
        submitted!.code,
        submitted!.baseYear,
        submitted!.prefix || undefined,
        submitted!.supplement || undefined,
      ),
    enabled: submitted !== null,
  });

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const c = code.trim();
    setSubmitted(
      c
        ? { code: c, baseYear, prefix: prefix.trim(), supplement: supplement.trim() }
        : null,
    );
  };

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <form className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5" onSubmit={onSubmit}>
          <div className="lg:col-span-2">
            <label className="mb-1 block text-xs font-medium text-slate-500">Код / шифр</label>
            <input
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="например 01-01-001-01 или ФЕР13-03-002-03"
              className="w-full rounded-lg border border-slate-300 px-4 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-500">Префикс</label>
            <select
              value={prefix}
              onChange={(e) => setPrefix(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm text-slate-700 focus:border-emerald-500 focus:outline-none"
            >
              {PREFIX_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-500">Дополнение (2022)</label>
            <input
              value={supplement}
              onChange={(e) => setSupplement(e.target.value)}
              placeholder="13..20"
              className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm text-slate-700 placeholder:text-slate-400 focus:border-emerald-500 focus:outline-none"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-500">Редакция базы</label>
            <select
              value={baseYear}
              onChange={(e) => setBaseYear(e.target.value as "2022" | "2020")}
              className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm text-slate-700 focus:border-emerald-500 focus:outline-none"
            >
              <option value="2022">ФСНБ-2022</option>
              <option value="2020">ФСНБ-2020</option>
            </select>
          </div>
          <div className="sm:col-span-2 lg:col-span-5">
            <button
              type="submit"
              disabled={!code.trim() || lookup.isFetching}
              className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-emerald-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:bg-slate-300 sm:w-auto"
            >
              {lookup.isFetching ? <Loader2 className="size-4 animate-spin" /> : <Search className="size-4" />}
              Найти
            </button>
          </div>
        </form>
      </section>

      {submitted !== null && (
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          {lookup.isFetching ? (
            <div className="flex items-center gap-2 text-sm text-slate-500">
              <Loader2 className="size-4 animate-spin" /> Поиск в базе…
            </div>
          ) : lookup.isError ? (
            <div className="text-sm text-rose-700">
              Ошибка запроса: {(lookup.error as Error)?.message || "неизвестная ошибка"}
            </div>
          ) : (
            <ResultCard data={lookup.data} submitted={submitted} />
          )}
        </section>
      )}
    </div>
  );
}

function ResultCard({
  data,
  submitted,
}: {
  data: FsnbLookupResponse | undefined;
  submitted: Submitted;
}) {
  if (!data || !data.found || !data.item) {
    return (
      <div className="text-sm text-slate-600">
        Код <span className="font-mono text-slate-900">{submitted.code}</span>
        {submitted.prefix && (
          <>
            {" "}
            (префикс <span className="font-mono">{submitted.prefix}</span>)
          </>
        )}{" "}
        в базе ФСНБ-{submitted.baseYear} не найден.
      </div>
    );
  }

  const item = data.item as FsnbNormItem;
  const isNorm = Array.isArray(item.resources);
  const baseYearLabel = String(item.base_year || submitted.baseYear);

  if (isNorm) {
    const fullCode = [item.code_prefix || item.prefix || "", item.code || ""]
      .filter(Boolean)
      .join("-");
    const resources = Array.isArray(item.resources) ? item.resources : [];

    return (
      <div className="space-y-5">
        <div className="inline-flex rounded-md bg-emerald-50 px-3 py-1 text-sm font-medium text-emerald-700">
          Найдено в ФСНБ-{baseYearLabel}
          {item.supplement ? ` (доп. ${item.supplement})` : ""}
        </div>

        <div className="rounded-lg border border-slate-200 bg-slate-50 p-4">
          <dl className="grid grid-cols-1 gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
            <Field label="Шифр" value={fullCode} mono />
            <Field label="Наименование" value={item.name || ""} />
            <Field label="Ед. изм." value={item.unit || ""} />
            {item.nr_code ? <Field label="Обоснование НР" value={item.nr_code} mono /> : null}
            {item.sp_code ? <Field label="Обоснование СП" value={item.sp_code} mono /> : null}
            {typeof item.cost === "number" && item.cost > 0 ? (
              <Field label="Стоимость баз." value={fmtNum(item.cost)} />
            ) : null}
            {typeof item.salary === "number" && item.salary > 0 ? (
              <Field label="Оплата труда" value={fmtNum(item.salary)} />
            ) : null}
            {typeof item.machines === "number" && item.machines > 0 ? (
              <Field label="Экспл. машин" value={fmtNum(item.machines)} />
            ) : null}
            {typeof item.salary_mach === "number" && item.salary_mach > 0 ? (
              <Field label="в т.ч. оплата труда машинистов" value={fmtNum(item.salary_mach)} />
            ) : null}
            {typeof item.materials === "number" && item.materials > 0 ? (
              <Field label="Материалы" value={fmtNum(item.materials)} />
            ) : null}
          </dl>
        </div>

        {resources.length > 0 ? (
          <div>
            <h2 className="mb-2 text-sm font-semibold text-slate-700">
              Ресурсы по норме ({resources.length})
            </h2>
            <div className="overflow-x-auto rounded-lg border border-slate-200">
              <table className="min-w-full border-collapse text-sm">
                <thead className="bg-slate-100 text-slate-600">
                  <tr>
                    <th className="w-10 border-r border-slate-200 px-2 py-2 text-left font-medium">№</th>
                    <th className="border-r border-slate-200 px-3 py-2 text-left font-medium">Код ресурса</th>
                    <th className="border-r border-slate-200 px-3 py-2 text-left font-medium">Наименование</th>
                    <th className="border-r border-slate-200 px-3 py-2 text-left font-medium">Ед. изм.</th>
                    <th className="px-3 py-2 text-right font-medium">Количество</th>
                  </tr>
                </thead>
                <tbody>
                  {resources.map((r: FsnbResource, i: number) => (
                    <ResourceRow key={i} idx={i + 1} r={r} />
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : (
          <p className="text-sm text-slate-500">Состав ресурсов для данной нормы в базе отсутствует.</p>
        )}
      </div>
    );
  }

  // Ресурс цены ФСБЦ / ФССЦ / ФСЭМ
  const resItem = data.item as Exclude<FsnbNormItem, "resources">;
  const resCode = (resItem as { code?: string }).code || submitted.code;
  const resPrefix =
    (resItem as { prefix?: string }).prefix ||
    (resItem as { code_prefix?: string }).code_prefix ||
    data.type ||
    "";
  const fullCode = resPrefix ? `${resPrefix}-${resCode}` : resCode;

  return (
    <div className="space-y-3">
      <div className="inline-flex rounded-md bg-emerald-50 px-3 py-1 text-sm font-medium text-emerald-700">
        Найдено в ФСНБ-{baseYearLabel} (ресурс)
      </div>
      <div className="rounded-lg border border-slate-200 bg-slate-50 p-4">
        <dl className="grid grid-cols-1 gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
          <Field label="Шифр" value={fullCode} mono />
          <Field label="Наименование" value={(resItem as { name?: string }).name || ""} />
          <Field label="Ед. изм." value={(resItem as { unit?: string }).unit || ""} />
          {typeof (resItem as { price_base?: number }).price_base === "number" ? (
            <Field label="Цена баз." value={fmtNum((resItem as { price_base?: number }).price_base!)} />
          ) : null}
          {typeof (resItem as { cost?: number }).cost === "number" ? (
            <Field label="Цена" value={fmtNum((resItem as { cost?: number }).cost!)} />
          ) : null}
          {typeof (resItem as { salary_mach?: number }).salary_mach === "number" ? (
            <Field
              label="в т.ч. оплата труда машинистов"
              value={fmtNum((resItem as { salary_mach?: number }).salary_mach!)}
            />
          ) : null}
        </dl>
      </div>
    </div>
  );
}

function ResourceRow({ idx, r }: { idx: number; r: FsnbResource }) {
  const code = (r.res_code || "").trim();
  const name = (r.res_name || "").trim();
  const unit = (r.unit || "").trim();
  const qtyRaw = r.quantity;
  let qtyLabel = "";
  if (typeof qtyRaw === "number") {
    qtyLabel = fmtNum(qtyRaw);
  } else if (typeof qtyRaw === "string") {
    const trimmed = qtyRaw.trim();
    if (trimmed) {
      const num = Number(trimmed.replace(",", "."));
      qtyLabel = Number.isFinite(num) && trimmed !== "" ? fmtNum(num) : trimmed;
    }
  }
  const isAbstract = Boolean(r.is_abstract);

  return (
    <tr className="border-t border-slate-200">
      <td className="border-r border-slate-200 px-2 py-2 text-slate-500">{idx}</td>
      <td className="border-r border-slate-200 px-3 py-2 font-mono text-slate-800">
        {code || <span className="text-slate-400">—</span>}
        {isAbstract ? (
          <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-700">
            абстракт.
          </span>
        ) : null}
      </td>
      <td className="border-r border-slate-200 px-3 py-2 text-slate-800">{name}</td>
      <td className="border-r border-slate-200 px-3 py-2 text-slate-700">{unit}</td>
      <td className="px-3 py-2 text-right tabular-nums text-slate-800">{qtyLabel}</td>
    </tr>
  );
}

function Field({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  if (!value) return null;
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs font-medium text-slate-500">{label}</dt>
      <dd className={`min-w-0 break-words text-slate-900 ${mono ? "font-mono" : ""}`}>{value}</dd>
    </div>
  );
}

function fmtNum(v: number): string {
  if (!Number.isFinite(v)) return "";
  const s = v.toFixed(4).replace(/\.?0+$/, "");
  return s === "" ? "0" : s.replace(/\B(?=(\d{3})+(?!\d))/g, " ").replace(".", ",");
}

// ====================== Вкладка 2: ФСНБ 2022 изм. 20 — интерактивный просмотр ======================

function BrowseTab() {
  const queryClient = useQueryClient();
  const [selectedPrefix, setSelectedPrefix] = useState("");
  const [selectedBook, setSelectedBook] = useState(""); // имя сборника для chapter_prefix
  const [selectedChapter, setSelectedChapter] = useState(""); // точный chapter_path
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [selectedNormCode, setSelectedNormCode] = useState("");
  const [selectedNormPrefix, setSelectedNormPrefix] = useState("");

  // Статус баз
  const statusQuery = useQuery({
    queryKey: ["fsnb-status"],
    queryFn: api.getFsnbStatus,
  });

  // Префиксы в дополнении 20
  const prefixesQuery = useQuery({
    queryKey: ["fsnb-prefixes", SUPPLEMENT],
    queryFn: () => api.listFsnbPrefixes(SUPPLEMENT),
  });

  // Главы по содержанию
  const chaptersQuery = useQuery({
    queryKey: ["fsnb-chapters", SUPPLEMENT, selectedPrefix],
    queryFn: () => api.listFsnbChapters(SUPPLEMENT, selectedPrefix),
    enabled: prefixesQuery.data !== undefined,
  });

  // Нормы в выбранной главе (или во всём сборнике, или во всём дополнении)
  const normsQuery = useQuery({
    queryKey: ["fsnb-norms", SUPPLEMENT, selectedPrefix, selectedBook, selectedChapter, page, search],
    queryFn: () =>
      api.listFsnbNorms(SUPPLEMENT, {
        prefix: selectedPrefix,
        chapter: selectedChapter,
        chapter_prefix: selectedBook,
        page,
        page_size: 30,
        search,
      }),
  });

  // Карточка выбранной нормы — берём через lookup
  const normDetailsQuery = useQuery({
    queryKey: ["fsnb-lookup", selectedNormCode, "lookup-tab2", selectedNormPrefix],
    queryFn: () =>
      api.lookupFsnb(selectedNormCode, "2022", selectedNormPrefix || selectedPrefix || undefined, SUPPLEMENT),
    enabled: selectedNormCode !== "",
  });

  // Загрузка XML
  const uploadMutation = useMutation({
    mutationFn: (files: File[]) => api.uploadFsnbXml(SUPPLEMENT, files),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["fsnb-status"] });
    },
  });

  // Индексация дополнения
  const indexMutation = useMutation({
    mutationFn: (force: boolean) => api.indexFsnbSupplement(SUPPLEMENT, force),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["fsnb-status"] });
      queryClient.invalidateQueries({ queryKey: ["fsnb-prefixes", SUPPLEMENT] });
      queryClient.invalidateQueries({ queryKey: ["fsnb-chapters", SUPPLEMENT] });
      queryClient.invalidateQueries({ queryKey: ["fsnb-norms", SUPPLEMENT] });
    },
  });

  const supplementFolders = statusQuery.data?.available_folders ?? [];
  const indexedRows = statusQuery.data?.indexed ?? [];
  const supp20Rows = indexedRows.filter((r) => String(r.supplement) === SUPPLEMENT);
  const totalNorms = supp20Rows.reduce((acc, r) => acc + (r.records_count || 0), 0);

  const prefixes = prefixesQuery.data?.prefixes ?? [];
  const chapters = chaptersQuery.data?.chapters ?? [];
  const normsPage = normsQuery.data;

  // Уникальные «верхние» сборники из chapter_path (для удобной навигации)
  const topBooks = useMemo(() => {
    const set = new Map<string, number>();
    for (const c of chapters) {
      const book = c.chapter_path.split(" / ")[0] || "(без раздела)";
      set.set(book, (set.get(book) || 0) + c.norms_count);
    }
    return Array.from(set.entries()).map(([name, count]) => ({ name, count }));
  }, [chapters]);

  const onUploadFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    uploadMutation.mutate(Array.from(files));
  };

  return (
    <div className="space-y-6">
      {/* Статус и управление базой */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-800">
              <Database className="size-4 text-emerald-600" /> База ФСНБ-2022, дополнение № {SUPPLEMENT}
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              {statusQuery.isLoading
                ? "Загрузка статуса…"
                : `Загружено ${supp20Rows.length} файл(ов), всего норм: ${totalNorms.toLocaleString("ru-RU")}`}
            </p>
            {supp20Rows.length > 0 && (
              <ul className="mt-2 space-y-1 text-xs text-slate-600">
                {supp20Rows.map((r) => (
                  <li key={r.filename} className="flex items-center gap-2">
                    <ChevronRight className="size-3 text-slate-400" />
                    <span className="font-mono">{r.filename}</span>
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-700">
                      {r.code_prefix}
                    </span>
                    <span className="text-slate-500">— {r.records_count} норм</span>
                  </li>
                ))}
              </ul>
            )}
            {supplementFolders.length > 0 && (
              <p className="mt-2 text-[11px] text-slate-400">
                Доступные папки дополнений: {supplementFolders.join(", ")}
              </p>
            )}
          </div>
        </div>

        {/* Загрузка XML */}
        <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-slate-100 pt-4">
          <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:border-emerald-400 hover:bg-emerald-50">
            <Upload className="size-4" />
            Загрузить XML…
            <input
              type="file"
              accept=".xml"
              multiple
              className="hidden"
              onChange={(e) => onUploadFiles(e.target.files)}
            />
          </label>
          <button
            type="button"
            onClick={() => indexMutation.mutate(true)}
            disabled={indexMutation.isPending || supp20Rows.length === 0 && supplementFolders.length === 0}
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {indexMutation.isPending ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <RefreshCw className="size-4" />
            )}
            Индексировать
          </button>

          {uploadMutation.data && (
            <div className="text-xs text-slate-600">
              Сохранено: {uploadMutation.data.saved.length}, пропущено:{" "}
              {uploadMutation.data.skipped.length}
              {uploadMutation.data.skipped.length > 0 && (
                <ul className="mt-1 list-inside list-disc text-rose-700">
                  {uploadMutation.data.skipped.map((s, i) => (
                    <li key={i}>{s}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
          {indexMutation.data && (
            <div className="text-xs text-emerald-700">
              Переиндексировано. Файлы:
              <ul className="mt-1 list-inside list-disc">
                {Object.entries(indexMutation.data.stats).map(([f, n]) => (
                  <li key={f}>
                    {f}: {n} норм
                  </li>
                ))}
              </ul>
            </div>
          )}
          {uploadMutation.isError && (
            <div className="text-xs text-rose-700">
              Ошибка загрузки: {(uploadMutation.error as Error).message}
            </div>
          )}
          {indexMutation.isError && (
            <div className="text-xs text-rose-700">
              Ошибка индексации: {(indexMutation.error as Error).message}
            </div>
          )}
        </div>
      </section>

      {/* Навигация по содержанию + список норм */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Дерево: префикс → сборник → глава */}
        <div className="lg:col-span-4 space-y-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <h3 className="mb-2 flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
              <FolderTree className="size-3.5" /> Префикс базы
            </h3>
            {prefixesQuery.isLoading ? (
              <Loader2 className="size-4 animate-spin text-slate-400" />
            ) : prefixes.length === 0 ? (
              <p className="text-xs text-slate-500">
                Префиксов нет. Загрузите XML и нажмите «Индексировать».
              </p>
            ) : (
              <ul className="space-y-1 text-sm">
                {prefixes.map((p) => (
                  <li key={p.code_prefix}>
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedPrefix(p.code_prefix);
                        setSelectedBook("");
                        setSelectedChapter("");
                        setSelectedNormCode("");
                        setSelectedNormPrefix("");
                        setPage(1);
                      }}
                      className={`flex w-full items-center justify-between rounded-md px-2 py-1.5 text-left ${
                        selectedPrefix === p.code_prefix
                          ? "bg-emerald-50 text-emerald-800"
                          : "text-slate-700 hover:bg-slate-50"
                      }`}
                    >
                      <span className="font-medium">{p.code_prefix}</span>
                      <span className="text-xs text-slate-500">{p.norms_count}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {selectedPrefix && (
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <h3 className="mb-2 flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
                <FolderTree className="size-3.5" /> Сборники ({topBooks.length})
              </h3>
              {chaptersQuery.isLoading ? (
                <Loader2 className="size-4 animate-spin text-slate-400" />
              ) : chapters.length === 0 ? (
                <p className="text-xs text-slate-500">Разделы не найдены.</p>
              ) : (
                <ul className="max-h-[420px] space-y-0.5 overflow-y-auto text-sm">
                  {topBooks.map((b) => {
                    const isActiveBook = selectedBook === b.name;
                    return (
                      <li key={b.name}>
                        <button
                          type="button"
                          onClick={() => {
                            // Фильтр по префиксу пути — покажет все нормы сборника
                            setSelectedBook(b.name);
                            setSelectedChapter("");
                            setSelectedNormCode("");
                            setSelectedNormPrefix("");
                            setPage(1);
                          }}
                          className={`flex w-full items-center justify-between rounded-md px-2 py-1.5 text-left ${
                            isActiveBook
                              ? "bg-emerald-50 text-emerald-800"
                              : "text-slate-700 hover:bg-slate-50"
                          }`}
                        >
                          <span className="line-clamp-2 pr-2 text-xs leading-snug">{b.name}</span>
                          <span className="shrink-0 text-[11px] text-slate-500">{b.count}</span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          )}
        </div>

        {/* Список норм выбранной главы */}
        <div className="lg:col-span-8 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <input
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              placeholder="Поиск по коду или наименованию…"
              className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm placeholder:text-slate-400 focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-100"
            />
            {(selectedBook || selectedChapter) && (
              <button
                type="button"
                onClick={() => {
                  setSelectedBook("");
                  setSelectedChapter("");
                  setPage(1);
                }}
                className="rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-600 hover:bg-slate-50"
              >
                Сбросить раздел
              </button>
            )}
          </div>

          {(selectedBook || selectedChapter) && (
            <div className="mb-3 rounded-md bg-slate-50 px-3 py-2 text-xs text-slate-600">
              <span className="font-semibold text-slate-700">
                {selectedChapter ? "Раздел:" : "Сборник:"}
              </span>{" "}
              {selectedChapter || selectedBook}
            </div>
          )}

          {normsQuery.isLoading ? (
            <div className="flex items-center gap-2 py-8 text-sm text-slate-500">
              <Loader2 className="size-4 animate-spin" /> Загрузка норм…
            </div>
          ) : normsQuery.isError ? (
            <div className="py-8 text-sm text-rose-700">
              Ошибка: {(normsQuery.error as Error).message}
            </div>
          ) : !normsPage || normsPage.items.length === 0 ? (
            <div className="py-8 text-center text-sm text-slate-500">
              {selectedPrefix
                ? "Норм не найдено. Попробуйте изменить раздел или поисковый запрос."
                : "Выберите слева префикс базы (ГЭСН, ГЭСНм, …) для просмотра норм."}
            </div>
          ) : (
            <>
              <div className="overflow-x-auto rounded-lg border border-slate-200">
                <table className="min-w-full border-collapse text-sm">
                  <thead className="bg-slate-100 text-slate-600">
                    <tr>
                      <th className="border-r border-slate-200 px-3 py-2 text-left font-medium">Шифр</th>
                      <th className="border-r border-slate-200 px-3 py-2 text-left font-medium">Наименование</th>
                      <th className="border-r border-slate-200 px-3 py-2 text-left font-medium">Ед.</th>
                      <th className="px-3 py-2 text-right font-medium">НР / СП</th>
                    </tr>
                  </thead>
                  <tbody>
                    {normsPage.items.map((n) => {
                      const full = [n.code_prefix || "", n.code || ""].filter(Boolean).join("-");
                      const isActive = selectedNormCode === n.code;
                      return (
                        <tr
                          key={`${n.code_prefix}-${n.code}`}
                          onClick={() => {
                            setSelectedNormCode(n.code || "");
                            setSelectedNormPrefix(n.code_prefix || "");
                          }}
                          className={`cursor-pointer border-t border-slate-200 ${
                            isActive ? "bg-emerald-50" : "hover:bg-slate-50"
                          }`}
                        >
                          <td className="border-r border-slate-200 px-3 py-2 font-mono text-xs text-slate-800">
                            {full}
                          </td>
                          <td className="border-r border-slate-200 px-3 py-2 text-slate-800">
                            {n.name}
                          </td>
                          <td className="border-r border-slate-200 px-3 py-2 text-slate-600">
                            {n.unit}
                          </td>
                          <td className="px-3 py-2 text-right font-mono text-[11px] text-slate-500">
                            {n.nr_code && <div>{n.nr_code}</div>}
                            {n.sp_code && <div>{n.sp_code}</div>}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div className="mt-3 flex items-center justify-between text-xs text-slate-500">
                <span>
                  Всего: {normsPage.total.toLocaleString("ru-RU")} · страница {normsPage.page} из{" "}
                  {Math.max(1, Math.ceil(normsPage.total / normsPage.page_size))}
                </span>
                <div className="flex gap-1">
                  <button
                    type="button"
                    disabled={normsPage.page <= 1}
                    onClick={() => setPage(normsPage.page - 1)}
                    className="rounded border border-slate-200 px-2 py-1 disabled:opacity-40"
                  >
                    ← Назад
                  </button>
                  <button
                    type="button"
                    disabled={normsPage.page * normsPage.page_size >= normsPage.total}
                    onClick={() => setPage(normsPage.page + 1)}
                    className="rounded border border-slate-200 px-2 py-1 disabled:opacity-40"
                  >
                    Вперёд →
                  </button>
                </div>
              </div>
            </>
          )}
        </div>
      </section>

      {/* Карточка выбранной нормы */}
      {selectedNormCode && (
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-800">
            <ChevronRight className="size-4 text-emerald-600" /> Расценка{" "}
            {[selectedNormPrefix || selectedPrefix, selectedNormCode].filter(Boolean).join("-")}
          </h2>
          {normDetailsQuery.isLoading ? (
            <div className="flex items-center gap-2 text-sm text-slate-500">
              <Loader2 className="size-4 animate-spin" /> Загрузка…
            </div>
          ) : normDetailsQuery.isError ? (
            <div className="text-sm text-rose-700">
              Ошибка: {(normDetailsQuery.error as Error).message}
            </div>
          ) : (
            <ResultCard
              data={normDetailsQuery.data}
              submitted={{
                code: selectedNormCode,
                baseYear: "2022",
                prefix: selectedNormPrefix || selectedPrefix,
                supplement: SUPPLEMENT,
              }}
            />
          )}
        </section>
      )}
    </div>
  );
}
