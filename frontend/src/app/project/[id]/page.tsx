/**
 * Страница проекта — рабочий стол «как прежде»: слева стройка, файлы и документы,
 * в центре просмотр документа. Колонки ошибок нет: проверка запускается кнопкой
 * «Проверить», протокол показывается под документом и скачивается в Excel.
 */
"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CircleAlert,
  Download,
  FileCode,
  Info,
  Loader2,
  PlayCircle,
  Trash2,
  TriangleAlert,
  UploadCloud,
  X,
} from "lucide-react";
import { api, type AuditRule, type AuditResponse, type PackageDocument } from "@/lib/api";
import { AuditDropzone } from "@/components/AuditDropzone";
import { RulesSelector } from "@/components/RulesSelector";
import { ProtocolTable } from "@/components/ProtocolTable";

export default function ProjectPage() {
  const { id } = useParams<{ id: string }>();
  const queryClient = useQueryClient();

  const [pendingFiles, setPendingFiles] = useState<File[]>([]);
  const [rules, setRules] = useState<AuditRule[]>([]);
  const [selectedRules, setSelectedRules] = useState<string[]>([]);
  const [isReexamine, setIsReexamine] = useState(false);
  const [loadingRules, setLoadingRules] = useState(true);

  const [selectedIdx, setSelectedIdx] = useState<number | null>(null);
  const [running, setRunning] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [pageError, setPageError] = useState<string | null>(null);
  const [uploadInfo, setUploadInfo] = useState<string | null>(null);
  const [result, setResult] = useState<AuditResponse | null>(null);

  const projectQuery = useQuery({
    queryKey: ["project", id],
    queryFn: () => api.getProject(id),
  });
  const project = projectQuery.data;
  const storedFiles = project?.files ?? [];
  const hasStoredFiles = storedFiles.length > 0;

  const documentsQuery = useQuery({
    queryKey: ["project-documents", id, storedFiles.length],
    queryFn: () => api.getProjectDocuments(id),
    enabled: hasStoredFiles,
  });
  const documents: PackageDocument[] = documentsQuery.data?.documents ?? [];

  useEffect(() => {
    let alive = true;
    setLoadingRules(true);
    api
      .listRules()
      .then((data) => {
        if (!alive) return;
        setRules(data.rules);
        setSelectedRules(data.rules.map((r) => r.code));
      })
      .catch((e: Error) => alive && setPageError(`Не удалось загрузить список правил: ${e.message}`))
      .finally(() => alive && setLoadingRules(false));
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (selectedIdx !== null && selectedIdx >= documents.length) setSelectedIdx(null);
  }, [documents.length, selectedIdx]);

  const uploadMutation = useMutation({
    mutationFn: () => api.uploadFiles(id, pendingFiles),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["project", id] });
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      setPendingFiles([]);
      setUploadInfo(
        `Загружено файлов: ${res.saved}` +
          (res.skipped.length > 0 ? ` (пропущены не-сметные: ${res.skipped.join(", ")})` : ""),
      );
      setPageError(null);
    },
    onError: (e: Error) => {
      setUploadInfo(null);
      setPageError(e.message);
    },
  });

  const deleteFileMutation = useMutation({
    mutationFn: (fileId: number) => api.deleteFile(id, fileId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["project", id] });
      queryClient.invalidateQueries({ queryKey: ["projects"] });
    },
    onError: (e: Error) => setPageError(e.message),
  });

  const runAudit = async () => {
    if (!hasStoredFiles || running) return;
    setPageError(null);
    setRunning(true);
    try {
      const res = await api.runProjectAudit(id, selectedRules, isReexamine);
      setResult(res);
    } catch (e) {
      setPageError(e instanceof Error ? e.message : "Неизвестная ошибка при проверке");
    } finally {
      setRunning(false);
    }
  };

  const downloadExcel = async () => {
    if (!hasStoredFiles || downloading) return;
    setDownloading(true);
    setPageError(null);
    try {
      await api.downloadProjectExcel(id, selectedRules, isReexamine);
    } catch (e) {
      setPageError(e instanceof Error ? e.message : "Не удалось выгрузить Excel");
    } finally {
      setDownloading(false);
    }
  };

  const doc = selectedIdx !== null ? documents[selectedIdx] : undefined;

  return (
    <main className="flex h-screen flex-col bg-slate-50">
      {/* Шапка */}
      <header className="border-b border-slate-200 bg-white px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <Link
              href="/"
              className="text-xs text-slate-500 hover:text-slate-800"
            >
              ← К списку проектов
            </Link>
            <div className="truncate text-base font-semibold text-slate-900">
              Стройка: {project ? project.name : "…"}
              {project?.code && (
                <span className="ml-2 font-mono text-sm text-slate-500">[{project.code}]</span>
              )}
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={!hasStoredFiles || running}
              onClick={runAudit}
              className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:bg-slate-300"
              title={hasStoredFiles ? undefined : "Сначала загрузите файлы в проект"}
            >
              {running ? (
                <>
                  <Loader2 className="size-4 animate-spin" /> Идёт проверка…
                </>
              ) : (
                <>
                  <PlayCircle className="size-4" /> Проверить
                </>
              )}
            </button>
            <button
              type="button"
              disabled={!hasStoredFiles || downloading}
              onClick={downloadExcel}
              className="inline-flex items-center gap-2 rounded-lg bg-slate-700 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300"
              title="Проверка файлов проекта и скачивание Protocol_Audit.xlsx"
            >
              {downloading ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <Download className="size-4" />
              )}
              Excel-протокол
            </button>
          </div>
        </div>
      </header>

      {pageError && (
        <div className="mx-4 mt-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-sm text-rose-800">
          {pageError}
        </div>
      )}

      {/* Рабочая область: две колонки */}
      <div className="grid flex-1 grid-cols-12 gap-0 overflow-hidden">
        {/* Левая колонка */}
        <aside className="col-span-12 space-y-4 overflow-y-auto border-r border-slate-200 bg-slate-50 p-4 lg:col-span-4">
          {/* Стройка */}
          <section className="rounded-xl border border-slate-200 bg-white p-4">
            <h2 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-500">
              Стройка
            </h2>
            {project ? (
              <dl className="space-y-1 text-sm">
                <Row label="Название объекта" value={project.name} />
                <Row label="Шифр" value={project.code} mono />
                <Row label="Дата" value={project.obj_date} />
                <Row label="Ценовая зона" value={project.price_zone} />
                <Row label="Адрес" value={project.address} />
              </dl>
            ) : (
              <div className="flex items-center gap-2 text-sm text-slate-500">
                <Loader2 className="size-4 animate-spin" /> Загрузка…
              </div>
            )}
          </section>

          {/* Файлы */}
          <section className="rounded-xl border border-slate-200 bg-white p-4">
            <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-slate-500">
              Файлы проекта
            </h2>
            <AuditDropzone files={pendingFiles} onFilesChange={setPendingFiles} />
            <div className="mt-3 flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={pendingFiles.length === 0 || uploadMutation.isPending}
                onClick={() => {
                  setUploadInfo(null);
                  setPageError(null);
                  uploadMutation.mutate();
                }}
                className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:bg-slate-300"
              >
                {uploadMutation.isPending ? (
                  <>
                    <Loader2 className="size-4 animate-spin" /> Загрузка…
                  </>
                ) : (
                  <>
                    <UploadCloud className="size-4" /> Загрузить ({pendingFiles.length})
                  </>
                )}
              </button>
              {uploadInfo && <span className="text-xs text-emerald-700">{uploadInfo}</span>}
            </div>

            {hasStoredFiles && (
              <ul className="mt-3 max-h-32 space-y-1 overflow-y-auto text-xs">
                {storedFiles.map((f) => (
                  <li key={f.id} className="flex items-center justify-between gap-2 text-slate-600">
                    <span className="flex min-w-0 items-center gap-1">
                      <FileCode className="size-3.5 shrink-0 text-slate-400" />
                      <span className="truncate">{f.filename}</span>
                    </span>
                    <button
                      type="button"
                      onClick={() => deleteFileMutation.mutate(f.id)}
                      disabled={deleteFileMutation.isPending}
                      className="text-slate-400 hover:text-rose-600 disabled:opacity-50"
                      aria-label="Удалить файл"
                    >
                      <X className="size-3.5" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {/* Документы пакета */}
          <section className="rounded-xl border border-slate-200 bg-white p-4">
            <h2 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-500">
              Документы ({documents.length})
            </h2>
            {!hasStoredFiles ? (
              <p className="text-sm italic text-slate-500">
                Файлы не загружены. Загрузите сметы группой или папкой.
              </p>
            ) : documentsQuery.isFetching ? (
              <div className="flex items-center gap-2 text-sm text-slate-500">
                <Loader2 className="size-4 animate-spin" /> Разбор документов…
              </div>
            ) : documents.length === 0 ? (
              <p className="text-sm italic text-slate-500">
                Документы не распознаны. Проверьте, что загружены файлы .gge / .gsfx корректной
                структуры.
              </p>
            ) : (
              <ul className="space-y-1">
                {documents.map((d, i) => (
                  <li key={`${d.filename}-${i}`}>
                    <button
                      type="button"
                      onClick={() => setSelectedIdx(i)}
                      className={`flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm ${
                        selectedIdx === i
                          ? "bg-emerald-50 text-emerald-900 ring-1 ring-emerald-200"
                          : "text-slate-700 hover:bg-slate-50"
                      }`}
                    >
                      <FileCode className="size-4 shrink-0 text-slate-400" />
                      <span className="font-mono text-[11px] text-slate-500">{d.doc_type}</span>
                      <span className="truncate">
                        {d.short_num || d.full_num || d.filename}
                        {d.name ? ` — ${d.name}` : ""}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {/* Настройки проверки */}
          <details className="rounded-xl border border-slate-200 bg-white p-4">
            <summary className="cursor-pointer text-sm font-semibold uppercase tracking-wide text-slate-500">
              Настройки проверки
            </summary>
            <label className="mt-3 mb-3 flex items-start gap-2 text-sm text-slate-700">
              <input
                type="checkbox"
                checked={isReexamine}
                onChange={(e) => setIsReexamine(e.target.checked)}
                className="mt-0.5 size-4 rounded border-slate-300"
              />
              <span>
                <span className="font-medium">Повторная экспертиза</span> — не требовать
                обязательных ссылок на ВОР
              </span>
            </label>
            <div className="text-sm font-medium text-slate-700 mb-2">
              Правила{" "}
              <span className="text-slate-400">(XSD-схема проверяется всегда)</span>:
            </div>
            {loadingRules ? (
              <div className="flex items-center gap-2 text-sm text-slate-500">
                <Loader2 className="size-4 animate-spin" /> Загрузка списка правил…
              </div>
            ) : (
              <RulesSelector rules={rules} selected={selectedRules} onChange={setSelectedRules} />
            )}
          </details>
        </aside>

        {/* Центральная область */}
        <section className="col-span-12 overflow-y-auto p-4 lg:col-span-8">
          {doc ? (
            <DocumentView doc={doc} />
          ) : (
            <div className="flex h-full min-h-64 items-center justify-center rounded-xl border border-dashed border-slate-300 bg-white/60 text-center">
              <p className="text-sm text-slate-500">
                Пожалуйста, выберите документ в списке слева.
                <br />
                <span className="text-xs">
                  Сначала загрузите файлы проекта группой или папкой — документы появятся
                  автоматически.
                </span>
              </p>
            </div>
          )}

          {result && (
            <div className="mt-6 space-y-4">
              <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500">
                Протокол последней проверки
              </h2>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <StatCard label="Всего" value={result.summary.total} icon={Info} tone="text-slate-700" bg="bg-slate-100" />
                <StatCard label="Ошибки" value={result.summary.errors} icon={CircleAlert} tone="text-rose-700" bg="bg-rose-100" />
                <StatCard label="Замечания" value={result.summary.remarks} icon={TriangleAlert} tone="text-amber-700" bg="bg-amber-100" />
                <StatCard label="Уведомления" value={result.summary.notices} icon={Info} tone="text-sky-700" bg="bg-sky-100" />
              </div>
              <ProtocolTable issues={result.protocol_all} />
            </div>
          )}
        </section>
      </div>
    </main>
  );
}

function Row({ label, value, mono }: { label: string; value?: string | null; mono?: boolean }) {
  return (
    <div className="flex gap-2">
      <dt className="w-36 shrink-0 text-slate-400">{label}:</dt>
      <dd className={`min-w-0 break-words text-slate-800 ${mono ? "font-mono" : ""}`}>
        {value || "—"}
      </dd>
    </div>
  );
}

function StatCard({
  label,
  value,
  icon: Icon,
  tone,
  bg,
}: {
  label: string;
  value: number;
  icon: React.ComponentType<{ className?: string }>;
  tone: string;
  bg: string;
}) {
  return (
    <div className={`rounded-xl border border-slate-200 ${bg} p-3`}>
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</span>
        <Icon className={`size-4 ${tone}`} />
      </div>
      <div className={`mt-0.5 text-xl font-bold ${tone}`}>{value}</div>
    </div>
  );
}

function fmt(n: number | undefined): string {
  if (n === undefined || n === null || Number.isNaN(n)) return "—";
  return n.toLocaleString("ru-RU", { maximumFractionDigits: 2 });
}

function DocumentView({ doc }: { doc: PackageDocument }) {
  const costs = doc.costs;
  const items = doc.items ?? [];

  return (
    <article className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <header className="mb-4 border-b border-slate-100 pb-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded-md bg-emerald-50 px-2 py-0.5 font-mono text-xs font-semibold text-emerald-700">
            {doc.doc_type}
          </span>
          {doc.method && (
            <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-xs text-slate-600">
              {doc.method}
            </span>
          )}
          <span className="font-semibold text-slate-900">
            {doc.full_num || doc.short_num || doc.filename}
          </span>
        </div>
        {doc.name && <p className="mt-1 text-sm text-slate-600">{doc.name}</p>}
        <p className="mt-1 text-xs text-slate-400">Файл: {doc.filename}</p>
      </header>

      {costs && (
        <div className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
          <CostCell label="Всего" value={costs.total} />
          <CostCell label="Строит." value={costs.building} />
          <CostCell label="Монтаж" value={costs.mounting} />
          <CostCell label="Оборуд." value={costs.equipment} />
          <CostCell label="Прочие" value={costs.other} />
          {costs.has_idle && <CostCell label="ПНР (вхолостую)" value={costs.idle_total} />}
        </div>
      )}

      {items.length > 0 ? (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
                <th className="border-b border-slate-100 px-2 py-2 w-12">№</th>
                <th className="border-b border-slate-100 px-2 py-2 w-36">Шифр</th>
                <th className="border-b border-slate-100 px-2 py-2">Наименование</th>
                <th className="border-b border-slate-100 px-2 py-2 w-16">Ед.</th>
                <th className="border-b border-slate-100 px-2 py-2 text-right w-24">Кол-во</th>
                <th className="border-b border-slate-100 px-2 py-2 text-right w-32">Базис, тыс.</th>
                <th className="border-b border-slate-100 px-2 py-2 text-right w-32">Текущ., тыс.</th>
              </tr>
            </thead>
            <tbody>
              {items.map((it, i) => (
                <tr key={i} className="text-slate-700">
                  <td className="border-b border-slate-50 px-2 py-1.5">{it.num || i + 1}</td>
                  <td className="border-b border-slate-50 px-2 py-1.5 font-mono text-xs">
                    {it.code || "—"}
                  </td>
                  <td className="border-b border-slate-50 px-2 py-1.5">
                    {it.name || it.reason || "—"}
                  </td>
                  <td className="border-b border-slate-50 px-2 py-1.5">{it.unit || "—"}</td>
                  <td className="border-b border-slate-50 px-2 py-1.5 text-right">{fmt(it.qty)}</td>
                  <td className="border-b border-slate-50 px-2 py-1.5 text-right tabular-nums">
                    {fmt(it.total_base)}
                  </td>
                  <td className="border-b border-slate-50 px-2 py-1.5 text-right tabular-nums">
                    {fmt(it.total_cur ?? it.total)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-sm italic text-slate-500">Позиции в документе не распознаны.</p>
      )}
    </article>
  );
}

function CostCell({ label, value }: { label: string; value: number | undefined }) {
  return (
    <div className="rounded border border-slate-100 bg-slate-50 px-2 py-1">
      <div className="text-[10px] uppercase text-slate-400">{label}</div>
      <div className="font-medium text-slate-800">
        {fmt(value)} <span className="text-slate-400">тыс. руб.</span>
      </div>
    </div>
  );
}
