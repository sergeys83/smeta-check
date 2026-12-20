/**
 * Страница проекта — три вкладки верхнего меню:
 *   1. «Загруженные файлы»  — слева область загрузки, справа список файлов.
 *   2. «Проект»             — слева инфо о проекте + дерево документов
 *                             (ПЗ проектная → СССРС → ОСР с подчинёнными ЛСР →
 *                              Конъюнктурный анализ → Ведомости объёмов работ →
 *                              ПЗ сметная), справа форма выбранного документа.
 *   3. «Протокол»           — слева структура проекта, справа отчёт об ошибках.
 *
 * Кнопка «Проверить» запускает все проверки и формирует протокол (Excel + в окне
 * браузера). Протокол хранится в состоянии страницы и не слетает при переключении
 * вкладок, пока мы находимся в этом проекте.
 * Кнопка «Excel-протокол» только выгружает уже готовый протокол в .xlsx — без
 * повторного запуска проверок.
 */
"use client";

import { Fragment, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ChevronDown,
  ChevronRight,
  CircleAlert,
  Download,
  FileCode,
  Info,
  Loader2,
  PlayCircle,
  Trash2,
  TriangleAlert,
  UploadCloud,
} from "lucide-react";
import {
  api,
  type AuditRule,
  type AuditResponse,
  type PackageDocument,
  type PzpRefDocument,
  type PzpSectionData,
  type SsrChapter,
  type SsrTotals,
} from "@/lib/api";
import { AuditDropzone } from "@/components/AuditDropzone";
import { RulesSelector } from "@/components/RulesSelector";
import { ProtocolTable } from "@/components/ProtocolTable";

type TabKey = "files" | "project" | "protocol";

const TABS: { key: TabKey; label: string }[] = [
  { key: "files", label: "Загруженные файлы" },
  { key: "project", label: "Проект" },
  { key: "protocol", label: "Протокол" },
];

export default function ProjectPage() {
  const { id } = useParams<{ id: string }>();
  const queryClient = useQueryClient();

  const [tab, setTab] = useState<TabKey>("files");

  const [pendingFiles, setPendingFiles] = useState<File[]>([]);
  const [rules, setRules] = useState<AuditRule[]>([]);
  const [selectedRules, setSelectedRules] = useState<string[]>([]);
  const [isReexamine, setIsReexamine] = useState(false);
  const [loadingRules, setLoadingRules] = useState(true);

  const [selectedDocKey, setSelectedDocKey] = useState<string | null>(null);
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
      setTab("protocol");
    } catch (e) {
      setPageError(e instanceof Error ? e.message : "Неизвестная ошибка при проверке");
    } finally {
      setRunning(false);
    }
  };

  const downloadExcel = async () => {
    if (!hasStoredFiles || downloading) return;
    if (!result) {
      setPageError("Сначала нажмите «Проверить» — протокол ещё не сформирован.");
      return;
    }
    setDownloading(true);
    setPageError(null);
    try {
      await api.downloadProtocolExcel(id, result.protocol_all);
    } catch (e) {
      setPageError(e instanceof Error ? e.message : "Не удалось выгрузить Excel");
    } finally {
      setDownloading(false);
    }
  };

  const selectedDoc = useMemo(() => {
    if (!selectedDocKey) return undefined;
    const [filename, idxStr] = selectedDocKey.split("::");
    const idx = Number(idxStr);
    return documents.find((d, i) => d.filename === filename && i === idx);
  }, [selectedDocKey, documents]);

  return (
    <main className="flex h-screen flex-col bg-slate-50">
      {/* Шапка */}
      <header className="border-b border-slate-200 bg-white px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <Link href="/" className="text-xs text-slate-500 hover:text-slate-800">
              ← К списку проектов
            </Link>
            <div className="truncate text-base font-semibold text-slate-900">
              Проект: {project ? project.name : "…"}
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
              title="Выгрузить готовый протокол в Protocol_Audit.xlsx (без запуска проверок)"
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

        {/* Вкладки верхнего меню */}
        <nav className="mt-3 flex gap-1 border-b border-slate-200">
          {TABS.map((t) => (
            <button
              key={t.key}
              type="button"
              onClick={() => setTab(t.key)}
              className={`-mb-px border-b-2 px-4 py-2 text-sm font-medium transition-colors ${
                tab === t.key
                  ? "border-emerald-600 text-emerald-700"
                  : "border-transparent text-slate-600 hover:border-slate-300 hover:text-slate-900"
              }`}
            >
              {t.label}
              {t.key === "protocol" && result ? (
                <span className="ml-2 rounded-full bg-rose-100 px-1.5 py-0.5 text-[11px] font-semibold text-rose-700">
                  {result.summary.errors}
                </span>
              ) : null}
            </button>
          ))}
        </nav>
      </header>

      {pageError && (
        <div className="mx-4 mt-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-sm text-rose-800">
          {pageError}
        </div>
      )}

      {/* Рабочая область */}
      <div className="grid flex-1 grid-cols-12 gap-0 overflow-hidden">
        {/* Левая колонка — меняется в зависимости от вкладки */}
        <aside className="col-span-12 space-y-4 overflow-y-auto border-r border-slate-200 bg-slate-50 p-4 lg:col-span-4">
          {tab === "files" && (
            <FilesLeftPane
              pendingFiles={pendingFiles}
              setPendingFiles={setPendingFiles}
              uploadMutation={uploadMutation}
              uploadInfo={uploadInfo}
              setPageError={setPageError}
              setUploadInfo={setUploadInfo}
            />
          )}

          {tab === "project" && (
            <ProjectSidebar
              project={project}
              documentsQuery={documentsQuery}
              hasStoredFiles={hasStoredFiles}
              selectedDocKey={selectedDocKey}
              onSelect={setSelectedDocKey}
            />
          )}

          {tab === "protocol" && (
            <>
              <ProjectSidebar
                project={project}
                documentsQuery={documentsQuery}
                hasStoredFiles={hasStoredFiles}
                selectedDocKey={null}
                onSelect={() => {}}
                readonly
                compact
              />
              <AuditSettingsSection
                loadingRules={loadingRules}
                rules={rules}
                selectedRules={selectedRules}
                setSelectedRules={setSelectedRules}
                isReexamine={isReexamine}
                setIsReexamine={setIsReexamine}
              />
            </>
          )}
        </aside>

        {/* Центральная область — меняется в зависимости от вкладки */}
        <section className="col-span-12 overflow-y-auto p-4 lg:col-span-8">
          {tab === "files" && (
            <FilesMainPane
              storedFiles={storedFiles}
              onDelete={(fileId) => deleteFileMutation.mutate(fileId)}
              deleting={deleteFileMutation.isPending}
            />
          )}

          {tab === "project" &&
            (selectedDoc ? (
              <DocumentView doc={selectedDoc} />
            ) : (
              <EmptyState
                title="Выберите документ в дереве слева"
                hint="Дерево документов формируется из загруженных файлов (.gge / .gsfx). Структура: ПЗ проектная → СССРС → ОСР с подчинёнными ЛСР → Конъюнктурный анализ → Ведомости объёмов работ → ПЗ сметная."
              />
            ))}

          {tab === "protocol" &&
            (result ? (
              <div className="space-y-4">
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <StatCard label="Всего" value={result.summary.total} icon={Info} tone="text-slate-700" bg="bg-slate-100" />
                  <StatCard label="Ошибки" value={result.summary.errors} icon={CircleAlert} tone="text-rose-700" bg="bg-rose-100" />
                  <StatCard label="Замечания" value={result.summary.remarks} icon={TriangleAlert} tone="text-amber-700" bg="bg-amber-100" />
                  <StatCard label="Уведомления" value={result.summary.notices} icon={Info} tone="text-sky-700" bg="bg-sky-100" />
                </div>
                <ProtocolTable issues={result.protocol_all} />
              </div>
            ) : (
              <EmptyState
                title="Протокол не сформирован"
                hint="Нажмите «Проверить» в шапке — будут запущены все проверки по XSD и выбранным правилам. Отчёт появится здесь и не пропадёт при переключении вкладок, пока вы находитесь в этом проекте."
              />
            ))}
        </section>
      </div>
    </main>
  );
}

/* ============ Вкладка «Загруженные файлы» ============ */

function FilesLeftPane({
  pendingFiles,
  setPendingFiles,
  uploadMutation,
  uploadInfo,
  setPageError,
  setUploadInfo,
}: {
  pendingFiles: File[];
  setPendingFiles: (f: File[]) => void;
  uploadMutation: ReturnType<typeof useMutation<unknown, Error, void>>;
  uploadInfo: string | null;
  setPageError: (s: string | null) => void;
  setUploadInfo: (s: string | null) => void;
}) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-slate-500">
        Загрузка файлов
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
      <p className="mt-3 text-xs text-slate-400">
        Допускается .gge, .gsfx, .xml, .zip — до 100 МБ на запрос. Можно выбрать папку целиком.
      </p>
    </section>
  );
}

function FilesMainPane({
  storedFiles,
  onDelete,
  deleting,
}: {
  storedFiles: { id: number; filename: string; size: number; uploaded_at: string }[];
  onDelete: (fileId: number) => void;
  deleting: boolean;
}) {
  if (storedFiles.length === 0) {
    return (
      <EmptyState
        title="Файлы ещё не загружены"
        hint="Перетащите .gge / .gsfx / .xml в область слева или выберите папку — файлы появятся здесь."
      />
    );
  }
  return (
    <article className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold uppercase tracking-wide text-slate-500">
        <FileCode className="size-4" /> Загруженные файлы ({storedFiles.length})
      </h2>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-sm">
          <thead>
            <tr className="bg-slate-100 text-left text-xs uppercase tracking-wide text-slate-600">
              <th className="border-b border-slate-200 px-3 py-2 font-semibold">Файл</th>
              <th className="border-b border-slate-200 px-3 py-2 font-semibold text-right w-32">Размер</th>
              <th className="border-b border-slate-200 px-3 py-2 font-semibold w-48">Загружен</th>
              <th className="border-b border-slate-200 px-3 py-2 w-12"></th>
            </tr>
          </thead>
          <tbody>
            {storedFiles.map((f) => (
              <tr key={f.id} className="hover:bg-slate-50">
                <td className="border-b border-slate-100 px-3 py-2 text-slate-900">
                  <span className="flex items-center gap-2">
                    <FileCode className="size-4 shrink-0 text-slate-400" />
                    <span className="break-all">{f.filename}</span>
                  </span>
                </td>
                <td className="border-b border-slate-100 px-3 py-2 text-right tabular-nums text-slate-700">
                  {fmtSize(f.size)}
                </td>
                <td className="border-b border-slate-100 px-3 py-2 text-slate-600">
                  {f.uploaded_at}
                </td>
                <td className="border-b border-slate-100 px-3 py-2 text-center">
                  <button
                    type="button"
                    onClick={() => onDelete(f.id)}
                    disabled={deleting}
                    className="text-slate-400 hover:text-rose-600 disabled:opacity-50"
                    aria-label="Удалить файл"
                    title="Удалить файл"
                  >
                    <Trash2 className="size-4" />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </article>
  );
}

/* ============ Вкладки «Проект» и «Протокол» — общая панель ============ */

type ProjectT = ReturnType<typeof api.getProject> extends Promise<infer T> ? T : never;

/**
 * Объединённая панель: информация о проекте + сворачивающееся дерево документов.
 * Без отдельных заголовков секций и без групповых подписей («ОСР…», «ЛСР без ОСР» и т.п.).
 * Узлы ОСР, у которых есть подчинённые ЛСР, разворачиваются/сворачиваются по стрелочке.
 */
function ProjectSidebar({
  project,
  documentsQuery,
  hasStoredFiles,
  selectedDocKey,
  onSelect,
  readonly,
  compact,
}: {
  project: ProjectT | undefined;
  documentsQuery: ReturnType<typeof useQuery<{ documents: PackageDocument[] }>>;
  hasStoredFiles: boolean;
  selectedDocKey: string | null;
  onSelect: (key: string) => void;
  readonly?: boolean;
  compact?: boolean;
}) {
  const documents = documentsQuery.data?.documents ?? [];
  const nodes = useMemo(() => buildDocNodes(documents), [documents]);

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-3">
      {/* Информация о проекте — без заголовка */}
      {project ? (
        <dl className="space-y-1 pb-3 text-sm">
          <Row label="Объект" value={project.name} />
          <Row label="Шифр" value={project.code} mono />
          {!compact && <Row label="Дата" value={project.obj_date} />}
          {!compact && <Row label="Цен. зона" value={project.price_zone} />}
          {!compact && <Row label="Адрес" value={project.address} />}
        </dl>
      ) : (
        <div className="flex items-center gap-2 pb-3 text-sm text-slate-500">
          <Loader2 className="size-4 animate-spin" /> Загрузка…
        </div>
      )}

      <div className="border-t border-slate-100 pt-3">
        {!hasStoredFiles ? (
          <p className="text-sm italic text-slate-500">
            Файлы не загружены. Перейдите на вкладку «Загруженные файлы».
          </p>
        ) : documentsQuery.isFetching ? (
          <div className="flex items-center gap-2 text-sm text-slate-500">
            <Loader2 className="size-4 animate-spin" /> Разбор документов…
          </div>
        ) : nodes.length === 0 ? (
          <p className="text-sm italic text-slate-500">
            Документы не распознаны. Проверьте, что загружены файлы .gge / .gsfx корректной
            структуры.
          </p>
        ) : (
          <ul className="space-y-0.5">
            {nodes.map((n, i) => (
              <DocNodeRow
                key={`${n.doc.filename}-${n.doc._idx}-${i}`}
                node={n}
                selectedDocKey={selectedDocKey}
                onSelect={onSelect}
                readonly={readonly}
              />
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

/**
 * Узел дерева документов. Если у узла есть дочерние (ОСР → ЛСР), слева рисуется
 * стрелочка-шеврон, разворачивающая/сворачивающая дочерние элементы.
 */
function DocNodeRow({
  node,
  selectedDocKey,
  onSelect,
  readonly,
  depth = 0,
}: {
  node: DocNode;
  selectedDocKey: string | null;
  onSelect: (key: string) => void;
  readonly?: boolean;
  depth?: number;
}) {
  const hasChildren = node.children.length > 0;
  const [open, setOpen] = useState(true);
  const key = `${node.doc.filename}::${node.doc._idx}`;
  const isSelected = selectedDocKey === key;
  const label = node.doc.short_num || node.doc.full_num || node.doc.filename;

  return (
    <li>
      <div className="flex items-center gap-0.5" style={{ paddingLeft: depth * 14 }}>
        {hasChildren ? (
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            className="shrink-0 rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
            aria-label={open ? "Свернуть" : "Развернуть"}
            title={open ? "Свернуть" : "Развернуть"}
          >
            {open ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
          </button>
        ) : (
          <span className="inline-block w-5 shrink-0" />
        )}
        <button
          type="button"
          disabled={readonly}
          onClick={() => onSelect(key)}
          className={`flex flex-1 items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm ${
            isSelected
              ? "bg-emerald-50 text-emerald-900 ring-1 ring-emerald-200"
              : "text-slate-800 hover:bg-slate-50"
          } ${readonly ? "cursor-default" : ""}`}
        >
          <FileCode className="size-4 shrink-0 text-slate-400" />
          <span className="font-mono text-[11px] text-slate-500">{node.doc.doc_type}</span>
          <span className="truncate">
            {label}
            {node.doc.name ? ` — ${node.doc.name}` : ""}
          </span>
        </button>
      </div>
      {hasChildren && open && (
        <ul className="mt-0.5 space-y-0.5">
          {node.children.map((c, i) => (
            <DocNodeRow
              key={`${c.doc.filename}-${c.doc._idx}-${i}`}
              node={c}
              selectedDocKey={selectedDocKey}
              onSelect={onSelect}
              readonly={readonly}
              depth={depth + 1}
            />
          ))}
        </ul>
      )}
    </li>
  );
}

function AuditSettingsSection({
  loadingRules,
  rules,
  selectedRules,
  setSelectedRules,
  isReexamine,
  setIsReexamine,
}: {
  loadingRules: boolean;
  rules: AuditRule[];
  selectedRules: string[];
  setSelectedRules: (r: string[]) => void;
  isReexamine: boolean;
  setIsReexamine: (b: boolean) => void;
}) {
  return (
    <details className="rounded-xl border border-slate-200 bg-white p-4" open>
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
        Правила <span className="text-slate-400">(XSD-схема проверяется всегда)</span>:
      </div>
      {loadingRules ? (
        <div className="flex items-center gap-2 text-sm text-slate-500">
          <Loader2 className="size-4 animate-spin" /> Загрузка списка правил…
        </div>
      ) : (
        <RulesSelector rules={rules} selected={selectedRules} onChange={setSelectedRules} />
      )}
    </details>
  );
}

/* ============ Дерево документов ============ */

interface DocTreeDoc extends PackageDocument {
  _idx: number;
}
interface DocNode {
  doc: DocTreeDoc;
  children: DocNode[];
}

/**
 * Плоский список узлов дерева в порядке:
 *   ПЗ проектная → СССРС → ОСР (с подчинёнными ЛСР в children) →
 *   Конъюнктурный анализ → Ведомости объёмов работ → ЛСР без ОСР →
 *   ПЗ сметная (последним документом).
 *
 * Групповых подписей нет — ОСР с дочерними ЛСР разворачивается по стрелочке.
 * ЛСР привязываются к ОСР по префиксу номера (первые два сегмента).
 */
function buildDocNodes(documents: PackageDocument[]): DocNode[] {
  const docs: DocTreeDoc[] = documents.map((d, i) => ({ ...d, _idx: i }));
  const byType = (t: string) => docs.filter((d) => d.doc_type === t);
  const leaf = (d: DocTreeDoc): DocNode => ({ doc: d, children: [] });

  const lsrDocs = byType("ЛСР");
  const osrDocs = byType("ОСР").sort(byNumber);
  const ssrssDocs = byType("ССРСС").sort(byNumber);
  const kaDocs = byType("КА").sort(byNumber);
  const vorDocs = byType("ВОР").sort(byNumber);
  const pzProjectDocs = byType("ПЗ проектная").sort(byNumber);
  const pzEstimateDocs = byType("ПЗ сметная").sort(byNumber);

  const osrNumbers = osrDocs.map((o) => numPrefix(o.short_num || o.full_num || "", 2));
  const orphanLsr = lsrDocs
    .filter((l) => !osrNumbers.some((n) => n && (l.short_num || l.full_num || "").startsWith(n)))
    .sort(byNumber);

  const nodes: DocNode[] = [];
  for (const d of pzProjectDocs) nodes.push(leaf(d));
  for (const d of ssrssDocs) nodes.push(leaf(d));
  for (const o of osrDocs) {
    const prefix = numPrefix(o.short_num || o.full_num || "", 2);
    const children = lsrDocs
      .filter((l) => prefix && (l.short_num || l.full_num || "").startsWith(prefix))
      .sort(byNumber)
      .map(leaf);
    nodes.push({ doc: o, children });
  }
  for (const d of kaDocs) nodes.push(leaf(d));
  for (const d of vorDocs) nodes.push(leaf(d));
  for (const d of orphanLsr) nodes.push(leaf(d));
  for (const d of pzEstimateDocs) nodes.push(leaf(d));
  return nodes;
}

function byNumber(a: PackageDocument, b: PackageDocument): number {
  return (a.short_num || a.full_num || a.filename).localeCompare(
    b.short_num || b.full_num || b.filename,
    "ru",
    { numeric: true },
  );
}

/** Возвращает первые N сегментов номера, разделённых «-»: «01-01-01-01», 2 → «01-01». */
function numPrefix(num: string, segments: number): string {
  return num.split("-").slice(0, segments).join("-");
}

/* ============ Универсальные подкомпоненты ============ */

function EmptyState({ title, hint }: { title: string; hint: string }) {
  return (
    <div className="flex h-full min-h-64 items-center justify-center rounded-xl border border-dashed border-slate-300 bg-white/60 text-center p-8">
      <div>
        <p className="text-sm font-medium text-slate-700">{title}</p>
        <p className="mt-1 text-xs text-slate-500">{hint}</p>
      </div>
    </div>
  );
}

function Row({ label, value, mono }: { label: string; value?: string | null; mono?: boolean }) {
  return (
    <div className="flex gap-2">
      <dt className="w-36 shrink-0 text-slate-400">{label}:</dt>
      <dd className={`min-w-0 break-words text-slate-900 ${mono ? "font-mono" : ""}`}>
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

function fmtSize(bytes: number): string {
  if (!bytes) return "0 Б";
  const units = ["Б", "КБ", "МБ", "ГБ"];
  let i = 0;
  let v = bytes;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toLocaleString("ru-RU", { maximumFractionDigits: 1 })} ${units[i]}`;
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

      {doc.pz && <PzSections doc={doc} />}

      {doc.pzp && <PzpSections doc={doc} />}
<<<<<<< ours
=======

      {doc.ssr && <SsrssView doc={doc} />}
>>>>>>> theirs

      {!doc.ssr && costs && (
        <div className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
          <CostCell label="Всего" value={costs.total} />
          <CostCell label="Строит." value={costs.building} />
          <CostCell label="Монтаж" value={costs.mounting} />
          <CostCell label="Оборуд." value={costs.equipment} />
          <CostCell label="Прочие" value={costs.other} />
          {costs.has_idle && <CostCell label="ПНР (вхолостую)" value={costs.idle_total} />}
        </div>
      )}

      {!doc.ssr && items.length > 0 ? (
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
                <tr key={i} className="text-slate-900">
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
        !doc.ssr &&
        doc.doc_type !== "ПЗ проектная" && (
          <p className="text-sm italic text-slate-500">Позиции в документе не распознаны.</p>
        )
      )}
    </article>
  );
}

/* ============ Вид пояснительной записки (ПЗ сметная) ============ */

const COEF_COLS = ["Объем", "ОТ", "ЭМ", "ОТМ", "МАТ", "ОБ", "ЗТ", "ЗТМ", "НР", "СП", "Ресурс"];

function pzAddress(addr?: Record<string, string>): string {
  if (!addr) return "—";
  const parts = [
    addr.city,
    addr.settlement,
    addr.district,
    addr.street,
    addr.building,
  ].filter(Boolean);
  const extra = [addr.price_zone, addr.territory_sign && `тер.: ${addr.territory_sign}`]
    .filter(Boolean)
    .join(", ");
  const main = parts.length ? parts.join(", ") : addr.note || "—";
  return extra ? `${main} (${extra})` : main;
}

function PzSection({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="mt-5">
      <h3 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-500">
        {title}
      </h3>
      {children}
    </section>
  );
}

/* ============ Вид сводного сметного расчета (ССРСС) ============ */

/** Сумма для граф 4–7 формы ССРСС: нулевые значения не выводятся (как в бумажной форме). */
function ssrMoney(v: number): string {
  return v ? v.toLocaleString("ru-RU", { maximumFractionDigits: 2 }) : "";
}

function SsrssTotalsRow({
  label,
  totals,
  className = "",
}: {
  label: string;
  totals: SsrTotals;
  className?: string;
}) {
  return (
    <tr className={className}>
      <td colSpan={3} className="border-b border-slate-100 px-2 py-1.5 text-right font-semibold text-slate-900">
        {label}
      </td>
      <td className="border-b border-slate-100 px-2 py-1.5 text-right font-semibold tabular-nums text-slate-900">
        {ssrMoney(totals.building)}
      </td>
      <td className="border-b border-slate-100 px-2 py-1.5 text-right font-semibold tabular-nums text-slate-900">
        {ssrMoney(totals.mounting)}
      </td>
      <td className="border-b border-slate-100 px-2 py-1.5 text-right font-semibold tabular-nums text-slate-900">
        {ssrMoney(totals.equipment)}
      </td>
      <td className="border-b border-slate-100 px-2 py-1.5 text-right font-semibold tabular-nums text-slate-900">
        {ssrMoney(totals.other)}
      </td>
      <td className="border-b border-slate-100 px-2 py-1.5 text-right font-semibold tabular-nums text-slate-900">
        {fmt(totals.total)}
      </td>
    </tr>
  );
}

function SsrssChapterRows({ ch }: { ch: SsrChapter }) {
  const title = ch.custom_name
    ? `${ch.name} (уточнение заказчика: ${ch.custom_name})`
    : ch.name || `Глава ${ch.num}`;
  return (
    <Fragment key={ch.num}>
      <tr className="bg-slate-50">
        <td colSpan={8} className="border-b border-slate-100 px-2 py-1.5 font-semibold text-slate-800">
          Глава {ch.num}. {title}
        </td>
      </tr>
      {ch.rows.map((r, i) => (
        <tr key={i} className="text-slate-900">
          <td className="border-b border-slate-50 px-2 py-1.5">{r.num || i + 1}</td>
          <td className="border-b border-slate-50 px-2 py-1.5 font-mono text-xs">
            {r.reason || "—"}
          </td>
          <td className="border-b border-slate-50 px-2 py-1.5">
            <span className="mr-1.5 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-500">
              {r.kind}
            </span>
            {r.name || "—"}
            {r.link && <span className="ml-2 text-xs text-slate-400">файл: {r.link}</span>}
          </td>
          <td className="border-b border-slate-50 px-2 py-1.5 text-right tabular-nums">{ssrMoney(r.building)}</td>
          <td className="border-b border-slate-50 px-2 py-1.5 text-right tabular-nums">{ssrMoney(r.mounting)}</td>
          <td className="border-b border-slate-50 px-2 py-1.5 text-right tabular-nums">{ssrMoney(r.equipment)}</td>
          <td className="border-b border-slate-50 px-2 py-1.5 text-right tabular-nums">{ssrMoney(r.other)}</td>
          <td className="border-b border-slate-50 px-2 py-1.5 text-right tabular-nums">{fmt(r.total)}</td>
        </tr>
      ))}
      <SsrssTotalsRow label={`Итого по главе ${ch.num}`} totals={ch.summary} className="bg-slate-50/60" />
      {ch.sub_summary && (
        <SsrssTotalsRow
          label={`Итого по главам 1–${ch.num}`}
          totals={ch.sub_summary}
          className="bg-slate-50/60"
        />
      )}
    </Fragment>
  );
}

function SsrssView({ doc }: { doc: PackageDocument }) {
  const ssr = doc.ssr;
  if (!ssr) return null;

  const hasPriceLevel = Boolean(ssr.price_year || ssr.price_quarter);

  return (
    <>
      {/* Шапка: уровень цен и заказчик */}
      <div className="mb-4 grid gap-3 md:grid-cols-2">
        <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
          <div className="text-xs font-medium uppercase tracking-wide text-slate-400">
            Уровень цен
          </div>
          <div className="mt-1 text-sm text-slate-900">
            {hasPriceLevel && (
              <>
                {ssr.price_year && <>{ssr.price_year} год</>}
                {ssr.price_quarter && <>, {ssr.price_quarter} квартал — </>}
              </>
            )}
            <b>{ssr.basic_price ? "базисный уровень цен" : "текущий уровень цен"}</b>
          </div>
          {(ssr.created || ssr.approved) && (
            <div className="mt-0.5 text-xs text-slate-500">
              {ssr.created && <>Составлен: {ssr.created}</>}
              {ssr.created && ssr.approved && " · "}
              {ssr.approved && <>Утверждён: {ssr.approved}</>}
            </div>
          )}
        </div>
        <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
          <div className="text-xs font-medium uppercase tracking-wide text-slate-400">
            Заказчик
          </div>
          <div className="mt-1 text-sm text-slate-900">{ssr.customer || "—"}</div>
        </div>
      </div>

      {/* Форма ССРСС: графы 4–8, главы 1–14, итого по главам и нарастающим итогом */}
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-sm">
          <thead>
            <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="w-16 border-b border-slate-100 px-2 py-2">№ строки</th>
              <th className="w-44 border-b border-slate-100 px-2 py-2">№ смет / обоснование</th>
              <th className="border-b border-slate-100 px-2 py-2">Наименование</th>
              <th className="w-28 border-b border-slate-100 px-2 py-2 text-right">Строит. работы</th>
              <th className="w-28 border-b border-slate-100 px-2 py-2 text-right">Монтажные работы</th>
              <th className="w-28 border-b border-slate-100 px-2 py-2 text-right">Оборудование</th>
              <th className="w-28 border-b border-slate-100 px-2 py-2 text-right">Прочие</th>
              <th className="w-28 border-b border-slate-100 px-2 py-2 text-right">Всего</th>
            </tr>
          </thead>
          <tbody>
            {ssr.chapters.map((ch) => (
              <SsrssChapterRows key={ch.num} ch={ch} />
            ))}
            <SsrssTotalsRow
              label="Всего по сводному сметному расчету"
              totals={ssr.grand_total}
              className="bg-slate-100"
            />
          </tbody>
        </table>
      </div>

      {/* Подписи */}
      {(ssr.signatures ?? []).length > 0 && (
        <PzSection title="Подписи">
          <div className="grid gap-1 text-sm md:grid-cols-2">
            {ssr.signatures!.map((s, i) => (
              <div key={i} className="flex gap-2">
                <span className="w-44 shrink-0 text-slate-400">{s.role}:</span>
                <span className="text-slate-900">
                  {s.name}
                  {s.position && <span className="text-slate-500"> — {s.position}</span>}
                  {s.department && <span className="text-slate-500"> ({s.department})</span>}
                </span>
              </div>
            ))}
          </div>
        </PzSection>
      )}
    </>
  );
}

function PzSections({ doc }: { doc: PackageDocument }) {
  const pz = doc.pz;
  if (!pz) return null;
  const obj = pz.object;
  const costs = pz.cost_summary ?? {};
  const costItems: [string, number | undefined][] = [
    ["Всего", costs.total],
    ["СМР", costs.construction_works],
    ["Оборудование", costs.equipment],
    ["Прочие", costs.other_costs],
    ["ПИР", costs.design_survey_works],
    ["НДС", costs.vat],
  ];
  const coefRows = (pz.coefficients ?? []).map((c) => ({
    name: c.name,
    reason: c.reason ?? "",
    vals: COEF_COLS.map((k) => c.values?.[k] ?? ""),
    hasAny: COEF_COLS.some((k) => c.values?.[k]),
  }));
  const projDocs = doc.project_documents ?? [];

  return (
    <>
      {/* Сводка стоимости */}
      <div className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        {costItems.map(([label, value]) => (
          <CostCell key={label} label={label} value={value} />
        ))}
      </div>

      {/* Уровни цен и финансирование */}
      <div className="mb-4 grid gap-3 md:grid-cols-2">
        <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
          <div className="text-xs font-medium uppercase tracking-wide text-slate-400">
            Уровень цен
          </div>
          <div className="mt-1 text-sm text-slate-900">
            Базисный: <b>{pz.basic_price_level || "—"}</b>
            <span className="mx-2 text-slate-300">→</span>
            Текущий: <b>{pz.current_price_level || "—"}</b>
          </div>
          {pz.calculation_method && (
            <div className="mt-0.5 text-xs text-slate-500">
              Метод расчёта: {pz.calculation_method}
            </div>
          )}
          {pz.is_correction && (
            <div className="mt-1 inline-block rounded bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-700">
              Повторная экспертиза (корректировка)
            </div>
          )}
        </div>
        <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
          <div className="text-xs font-medium uppercase tracking-wide text-slate-400">
            Источники финансирования
          </div>
          {(pz.finance_sources ?? []).length ? (
            <ul className="mt-1 space-y-0.5 text-sm text-slate-900">
              {pz.finance_sources!.map((f, i) => (
                <li key={i}>
                  {f.level || f.kind}
                  {f.ratio ? ` — ${f.ratio}%` : ""}
                  <span className="text-xs text-slate-400"> ({f.kind})</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1 text-sm text-slate-500">—</p>
          )}
        </div>
      </div>

      {/* Объект строительства */}
      {obj && (obj.name || obj.tei?.length) && (
        <PzSection title="Объект капитального строительства">
          <div className="overflow-hidden rounded-lg border border-slate-100">
            <dl className="grid gap-x-6 gap-y-1.5 border-b border-slate-100 bg-white p-3 text-sm sm:grid-cols-2">
              {obj.kind && <Row label="Тип объекта" value={obj.kind} />}
              <Row label="Наименование" value={obj.name} />
              <Row label="Вид работ" value={obj.construction_type} />
              <Row label="Адрес" value={pzAddress(obj.address)} />
              {obj.functions_note && (
                <Row label="Назначение" value={obj.functions_note} />
              )}
              {obj.functions_class && (
                <Row label="Код классификатора" value={obj.functions_class} mono />
              )}
            </dl>
            {obj.tei && obj.tei.length > 0 && (
              <table className="w-full border-collapse text-sm">
                <thead>
                  <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
                    <th className="border-b border-slate-100 px-3 py-2">Показатель</th>
                    <th className="border-b border-slate-100 px-3 py-2 w-16">Ед.</th>
                    <th className="border-b border-slate-100 px-3 py-2 text-right w-28">
                      Значение
                    </th>
                    <th className="border-b border-slate-100 px-3 py-2 text-right w-36">
                      Стоимость/ед.
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {obj.tei.map((t, i) => (
                    <tr key={i} className="text-slate-900">
                      <td className="border-b border-slate-50 px-3 py-1.5">
                        {t.main && (
                          <span className="mr-1.5 rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700">
                            ГЛАВНЫЙ
                          </span>
                        )}
                        {t.name}
                      </td>
                      <td className="border-b border-slate-50 px-3 py-1.5">{t.measure}</td>
                      <td className="border-b border-slate-50 px-3 py-1.5 text-right tabular-nums">
                        {t.old_value ? `${t.old_value} → ` : ""}
                        {t.value}
                      </td>
                      <td className="border-b border-slate-50 px-3 py-1.5 text-right tabular-nums">
                        {t.unit_cost ? fmt(t.unit_cost) : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {obj.resources && obj.resources.length > 0 && (
              <div className="border-t border-slate-100 p-3 text-sm text-slate-900">
                <span className="text-xs font-medium uppercase tracking-wide text-slate-400">
                  Потребность в ресурсах:{" "}
                </span>
                {obj.resources.map((r, i) => (
                  <span key={i} className="mr-3">
                    {r.name} — {r.value} {r.measure}
                  </span>
                ))}
              </div>
            )}
          </div>
        </PzSection>
      )}

      {/* Применённые нормативы */}
      {(pz.legal ?? []).length > 0 && (
        <PzSection title="Применённые сметные нормативы">
          <div className="max-h-80 overflow-y-auto rounded-lg border border-slate-100">
            <table className="w-full border-collapse text-sm">
              <thead className="sticky top-0 bg-white">
                <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
                  <th className="border-b border-slate-100 px-3 py-2 w-44">Группа</th>
                  <th className="border-b border-slate-100 px-3 py-2">Наименование</th>
                  <th className="border-b border-slate-100 px-3 py-2 w-36">Тип</th>
                  <th className="border-b border-slate-100 px-3 py-2 w-20">№</th>
                  <th className="border-b border-slate-100 px-3 py-2 w-24">Дата</th>
                </tr>
              </thead>
              <tbody>
                {pz.legal!.map((l, i) => (
                  <tr key={i} className="text-slate-900">
                    <td className="border-b border-slate-50 px-3 py-1.5 text-slate-600">
                      {l.group}
                    </td>
                    <td className="border-b border-slate-50 px-3 py-1.5">{l.name}</td>
                    <td className="border-b border-slate-50 px-3 py-1.5">{l.norm_type || "—"}</td>
                    <td className="border-b border-slate-50 px-3 py-1.5 font-mono text-xs">
                      {l.num || "—"}
                    </td>
                    <td className="border-b border-slate-50 px-3 py-1.5">{l.date || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </PzSection>
      )}

      {/* Поправочные коэффициенты */}
      {coefRows.length > 0 && (
        <PzSection title={`Поправочные коэффициенты (${coefRows.length})`}>
          <div className="max-h-80 overflow-y-auto rounded-lg border border-slate-100">
            <table className="w-full border-collapse text-sm">
              <thead className="sticky top-0 bg-white">
                <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
                  <th className="border-b border-slate-100 px-3 py-2">Наименование</th>
                  {COEF_COLS.map((c) => (
                    <th key={c} className="border-b border-slate-100 px-2 py-2 text-right w-14">
                      {c}
                    </th>
                  ))}
                  <th className="border-b border-slate-100 px-3 py-2 w-48">Обоснование</th>
                </tr>
              </thead>
              <tbody>
                {coefRows.map((r, i) => (
                  <tr key={i} className="text-slate-900">
                    <td className="border-b border-slate-50 px-3 py-1.5">{r.name}</td>
                    {r.vals.map((v, j) => (
                      <td
                        key={j}
                        className="border-b border-slate-50 px-2 py-1.5 text-right tabular-nums"
                      >
                        {v || ""}
                      </td>
                    ))}
                    <td className="border-b border-slate-50 px-3 py-1.5 text-xs text-slate-500">
                      {r.reason || "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </PzSection>
      )}

      {/* Перечень документов в составе ПЗ */}
      {projDocs.length > 0 && (
        <PzSection title={`Перечень документов в составе ПЗ (${projDocs.length})`}>
          <div className="max-h-96 overflow-y-auto rounded-lg border border-slate-100">
            <table className="w-full border-collapse text-sm">
              <thead className="sticky top-0 bg-white">
                <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
                  <th className="border-b border-slate-100 px-3 py-2 w-28">Код</th>
                  <th className="border-b border-slate-100 px-3 py-2 w-20">Тип</th>
                  <th className="border-b border-slate-100 px-3 py-2">Наименование</th>
                  <th className="border-b border-slate-100 px-3 py-2 w-24 text-right">
                    Стоимость
                  </th>
                </tr>
              </thead>
              <tbody>
                {projDocs.map((d, i) => (
                  <tr key={d.guid || i} className="text-slate-900">
                    <td className="border-b border-slate-50 px-3 py-1.5 font-mono text-xs">
                      {d.doc_code || "—"}
                    </td>
                    <td className="border-b border-slate-50 px-3 py-1.5">{d.doc_type || "—"}</td>
                    <td className="border-b border-slate-50 px-3 py-1.5">
                      {d.doc_name || "—"}
                      {d.filename && (
                        <span className="block text-xs text-slate-400">{d.filename}</span>
                      )}
                    </td>
                    <td className="border-b border-slate-50 px-3 py-1.5 text-right tabular-nums">
                      {d.total_cost ? fmt(d.total_cost) : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </PzSection>
      )}

      {/* Подписи */}
      {pz.signatures && (pz.signatures.compose || pz.signatures.verify) && (
        <PzSection title="Подписи">
          <dl className="grid gap-x-6 gap-y-1.5 text-sm sm:grid-cols-2">
            {pz.signatures.compose && (
              <Row
                label="Составил"
                value={`${pz.signatures.compose.name ?? "—"}${
                  pz.signatures.compose.position ? `, ${pz.signatures.compose.position}` : ""
                }`}
              />
            )}
            {pz.signatures.verify && (
              <Row
                label="Проверил"
                value={`${pz.signatures.verify.name ?? "—"}${
                  pz.signatures.verify.position ? `, ${pz.signatures.verify.position}` : ""
                }`}
              />
            )}
          </dl>
        </PzSection>
      )}

      {/* Произвольный текст разработчика */}
      {(pz.designer_note ?? []).length > 0 && (
        <PzSection title="Описание разработчика">
          <div className="rounded-lg border border-slate-100 bg-slate-50 p-3 text-sm text-slate-900">
            {pz.designer_note!.map((t, i) => (
              <p key={i} className="whitespace-pre-wrap">
                {t}
              </p>
            ))}
          </div>
        </PzSection>
      )}
    </>
  );
}

/* ============ Вид пояснительной записки проектной документации (ПЗ проектная) ============ */

function pzpAddress(addr?: { region?: string; oktmo_code?: string; oktmo_name?: string; note?: string }): string {
  if (!addr) return "—";
  const parts = [
    addr.region && `регион ${addr.region}`,
    addr.oktmo_name,
    addr.oktmo_code && !addr.oktmo_name && `ОКТМО ${addr.oktmo_code}`,
  ].filter(Boolean) as string[];
  const main = parts.length ? parts.join(", ") : "—";
  return addr.note ? `${main} — ${addr.note}` : main;
}

function PzpRefDocsTable({ docs }: { docs: PzpRefDocument[] }) {
  if (!docs.length) return null;
  return (
    <div className="max-h-80 overflow-y-auto rounded-lg border border-slate-100">
      <table className="w-full border-collapse text-sm">
        <thead className="sticky top-0 bg-white">
          <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
            <th className="border-b border-slate-100 px-3 py-2 w-16">Код</th>
            <th className="border-b border-slate-100 px-3 py-2">Наименование</th>
            <th className="border-b border-slate-100 px-3 py-2 w-36">№</th>
            <th className="border-b border-slate-100 px-3 py-2 w-28">Дата</th>
            <th className="border-b border-slate-100 px-3 py-2 w-48">Кем выдан</th>
            <th className="border-b border-slate-100 px-3 py-2 w-10 text-right">Файлы</th>
          </tr>
        </thead>
        <tbody>
          {docs.map((d, i) => (
            <tr key={i} className="text-slate-900">
              <td className="border-b border-slate-50 px-3 py-1.5 font-mono text-xs">{d.type || "—"}</td>
              <td className="border-b border-slate-50 px-3 py-1.5">{d.name || "—"}</td>
              <td className="border-b border-slate-50 px-3 py-1.5 font-mono text-xs">{d.num || "—"}</td>
              <td className="border-b border-slate-50 px-3 py-1.5">{d.date || "—"}</td>
              <td className="border-b border-slate-50 px-3 py-1.5 text-xs text-slate-600">{d.author || "—"}</td>
              <td className="border-b border-slate-50 px-3 py-1.5 text-right text-slate-500">
                {(d.files?.length ?? 0) || "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function PzpSections({ doc }: { doc: PackageDocument }) {
  const pzp = doc.pzp;
  if (!pzp) return null;
  const obj = pzp.object;
  const sections = pzp.sections ?? [];
  const totalDocs = sections.reduce(
    (acc, s) => acc + s.groups.reduce((n, g) => n + g.docs.length, 0),
    0,
  );

  return (
    <>
      {/* Шапка: составители и подписанты */}
      <div className="mb-4 grid gap-3 md:grid-cols-2">
        <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
          <div className="text-xs font-medium uppercase tracking-wide text-slate-400">
            Шифр пояснительной записки
          </div>
          <div className="mt-1 text-sm text-slate-900">
            <b>{pzp.note_num || "—"}</b>
            <span className="mx-2 text-slate-300">→</span>
            год <b>{pzp.note_year || "—"}</b>
            {pzp.schema_version && (
              <span className="ml-2 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-500">
                схема {pzp.schema_version}
              </span>
            )}
          </div>
          {pzp.issue_author?.name && (
            <div className="mt-1 text-xs text-slate-500">
              Генеральный проектировщик:{" "}
              <span className="text-slate-900">{pzp.issue_author.abbreviated || pzp.issue_author.name}</span>
              {pzp.issue_author.inn && <span className="text-slate-400"> (ИНН {pzp.issue_author.inn})</span>}
            </div>
          )}
          {(pzp.participants ?? []).map((p, i) => (
            <div key={i} className="mt-0.5 text-xs text-slate-500">
              {p.role}: <span className="text-slate-900">{p.abbreviated || p.name}</span>
            </div>
          ))}
        </div>
        <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
          <div className="text-xs font-medium uppercase tracking-wide text-slate-400">
            Подписали документацию
          </div>
          {(pzp.signers ?? []).length ? (
            <ul className="mt-1 space-y-0.5 text-sm text-slate-900">
              {pzp.signers!.map((s, i) => (
                <li key={i}>
                  {s.fio || "—"}
                  <span className="text-xs text-slate-400">
                    {" "}
                    — {s.role}
                    {s.nopriz ? `, НОПРИЗ: ${s.nopriz}` : ""}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1 text-sm text-slate-500">—</p>
          )}
        </div>
      </div>

      {/* Объект капитального строительства */}
      {obj && (obj.name || obj.tei?.length) && (
        <PzSection title="Объект капитального строительства">
          <div className="overflow-hidden rounded-lg border border-slate-100">
            <dl className="grid gap-x-6 gap-y-1.5 border-b border-slate-100 bg-white p-3 text-sm sm:grid-cols-2">
              {obj.kind && <Row label="Тип объекта" value={obj.kind} />}
              {obj.construction_type && <Row label="Вид работ" value={obj.construction_type} />}
              <Row label="Адрес" value={pzpAddress(obj.address)} />
              {obj.functions_note && <Row label="Назначение" value={obj.functions_note} />}
              {obj.functions_class && <Row label="Код классификатора" value={obj.functions_class} />}
              {obj.fire_danger && <Row label="Категория пожарной опасности" value={obj.fire_danger} />}
              {obj.responsibility_level && <Row label="Уровень ответственности" value={obj.responsibility_level} />}
              {obj.people_note && <Row label="Пребывание людей" value={obj.people_note} />}
              {obj.renewable_note && <Row label="Возобновляемые источники" value={obj.renewable_note} />}
            </dl>
            {obj.tei && obj.tei.length > 0 && (
              <table className="w-full border-collapse text-sm">
                <thead>
                  <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
                    <th className="border-b border-slate-100 px-3 py-2">Показатель</th>
                    <th className="border-b border-slate-100 px-3 py-2 w-16">Ед.</th>
                    <th className="border-b border-slate-100 px-3 py-2 text-right w-28">Значение</th>
                  </tr>
                </thead>
                <tbody>
                  {obj.tei.map((t, i) => (
                    <tr key={i} className="text-slate-900">
                      <td className="border-b border-slate-50 px-3 py-1.5">{t.name}</td>
                      <td className="border-b border-slate-50 px-3 py-1.5">{t.measure}</td>
                      <td className="border-b border-slate-50 px-3 py-1.5 text-right tabular-nums">{t.value}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {obj.resources && obj.resources.length > 0 && (
              <div className="border-t border-slate-100 p-3 text-sm text-slate-900">
                <span className="text-xs font-medium uppercase tracking-wide text-slate-400">
                  Потребность в ресурсах:{" "}
                </span>
                {obj.resources.map((r, i) => (
                  <span key={i} className="mr-3">
                    {r.name} — {r.value} {r.measure}
                  </span>
                ))}
              </div>
            )}
          </div>
        </PzSection>
      )}

      {/* Документы-основания и исходно-разрешительная документация */}
      {(pzp.decision_docs ?? []).length > 0 && (
        <PzSection title={`Документы-основания (${pzp.decision_docs!.length})`}>
          <PzpRefDocsTable docs={pzp.decision_docs!} />
        </PzSection>
      )}
      {(pzp.initial_docs ?? []).length > 0 && (
        <PzSection title={`Исходно-разрешительная документация (${pzp.initial_docs!.length})`}>
          <PzpRefDocsTable docs={pzp.initial_docs!} />
        </PzSection>
      )}
      {(pzp.survey_docs ?? []).length > 0 && (
        <PzSection title={`Инженерные изыскания (${pzp.survey_docs!.length})`}>
          <PzpRefDocsTable docs={pzp.survey_docs!} />
        </PzSection>
      )}

      {/* Применённые нормативы */}
      {(pzp.used_norms ?? []).length > 0 && (
        <PzSection title="Применённые нормативные документы">
          <div className="rounded-lg border border-slate-100 bg-slate-50 p-3 text-sm text-slate-900">
            {pzp.used_norms!.map((n, i) => (
              <p key={i} className="whitespace-pre-wrap">
                {n}
              </p>
            ))}
          </div>
        </PzSection>
      )}

      {/* Состав разделов проектной документации */}
      {sections.length > 0 && (
        <PzSection title={`Разделы проектной документации (${sections.length}, документов: ${totalDocs})`}>
          <div className="space-y-2">
            {sections.map((s: PzpSectionData) => (
              <details key={s.num} className="rounded-lg border border-slate-100 bg-white" open>
                <summary className="cursor-pointer select-none px-3 py-2 text-sm font-medium text-slate-900">
                  Раздел {s.num}. {s.name}
                  {s.not_developed && (
                    <span className="ml-2 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-slate-400">
                      не разрабатывался
                    </span>
                  )}
                </summary>
                {s.groups.map((g, gi) => (
                  <div key={gi} className="border-t border-slate-50 px-3 py-2">
                    {g.label && (
                      <div className="mb-1 text-xs font-medium uppercase tracking-wide text-slate-400">{g.label}</div>
                    )}
                    {g.docs.map((d, di) => (
                      <div key={di} className="flex flex-wrap items-baseline gap-x-2 py-0.5 text-sm text-slate-900">
                        <span className="font-mono text-xs text-slate-500">{d.code || "—"}</span>
                        <span>{d.name || "—"}</span>
                        {d.files && d.files.length > 0 && (
                          <span className="text-xs text-slate-400" title={d.files.join("\n")}>
                            файлов: {d.files.length}
                          </span>
                        )}
                        {d.participants && d.participants.length > 0 && (
                          <span className="text-xs text-slate-400" title={d.participants.join(", ")}>
                            исполнители: {d.participants.length}
                          </span>
                        )}
                      </div>
                    ))}
                  </div>
                ))}
              </details>
            ))}
          </div>
        </PzSection>
      )}

      {/* Тексты разработчика */}
      {(pzp.designer_notes ?? []).length > 0 && (
        <PzSection title="Описание разработчика">
          <div className="rounded-lg border border-slate-100 bg-slate-50 p-3 text-sm text-slate-900">
            {pzp.designer_notes!.map((t, i) => (
              <p key={i} className="whitespace-pre-wrap">
                {t}
              </p>
            ))}
          </div>
        </PzSection>
      )}
      {pzp.assurance && (
        <PzSection title="Заверение проектной организации">
          <div className="rounded-lg border border-slate-100 bg-slate-50 p-3 text-sm text-slate-900">
            <p className="whitespace-pre-wrap">{pzp.assurance}</p>
          </div>
        </PzSection>
      )}
    </>
  );
}

function CostCell({ label, value }: { label: string; value: number | undefined }) {
  return (
    <div className="rounded border border-slate-100 bg-slate-50 px-2 py-1">
      <div className="text-[10px] uppercase text-slate-400">{label}</div>
      <div className="font-medium text-slate-900">
        {fmt(value)} <span className="text-slate-400">тыс. руб.</span>
      </div>
    </div>
  );
}
