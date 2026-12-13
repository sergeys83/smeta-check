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

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CircleAlert,
  Download,
  FileCode,
  FolderTree,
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

  // Дерево документов в требуемом порядке.
  const tree = useMemo(() => buildDocTree(documents), [documents]);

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
            <>
              <ProjectInfoSection project={project} />
              <DocumentsTreeSection
                tree={tree}
                documentsQuery={documentsQuery}
                hasStoredFiles={hasStoredFiles}
                selectedDocKey={selectedDocKey}
                onSelect={setSelectedDocKey}
              />
            </>
          )}

          {tab === "protocol" && (
            <>
              <ProjectInfoSection project={project} compact />
              <DocumentsTreeSection
                tree={tree}
                documentsQuery={documentsQuery}
                hasStoredFiles={hasStoredFiles}
                selectedDocKey={null}
                onSelect={() => {}}
                readonly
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

/* ============ Вкладки «Проект» и «Протокол» — общие секции ============ */

function ProjectInfoSection({
  project,
  compact,
}: {
  project: ReturnType<typeof api.getProject> extends Promise<infer T> ? (T | undefined) : never;
  compact?: boolean;
}) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <h2 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-500">
        Информация о проекте
      </h2>
      {project ? (
        <dl className="space-y-1 text-sm">
          <Row label="Название объекта" value={project.name} />
          <Row label="Шифр" value={project.code} mono />
          {!compact && <Row label="Дата" value={project.obj_date} />}
          {!compact && <Row label="Ценовая зона" value={project.price_zone} />}
          {!compact && <Row label="Адрес" value={project.address} />}
        </dl>
      ) : (
        <div className="flex items-center gap-2 text-sm text-slate-500">
          <Loader2 className="size-4 animate-spin" /> Загрузка…
        </div>
      )}
    </section>
  );
}

function DocumentsTreeSection({
  tree,
  documentsQuery,
  hasStoredFiles,
  selectedDocKey,
  onSelect,
  readonly,
}: {
  tree: DocTreeGroup[];
  documentsQuery: ReturnType<typeof useQuery<{ documents: PackageDocument[] }>>;
  hasStoredFiles: boolean;
  selectedDocKey: string | null;
  onSelect: (key: string) => void;
  readonly?: boolean;
}) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <h2 className="mb-2 flex items-center gap-2 text-sm font-semibold uppercase tracking-wide text-slate-500">
        <FolderTree className="size-4" /> Структура проекта
      </h2>
      {!hasStoredFiles ? (
        <p className="text-sm italic text-slate-500">
          Файлы не загружены. Перейдите на вкладку «Загруженные файлы».
        </p>
      ) : documentsQuery.isFetching ? (
        <div className="flex items-center gap-2 text-sm text-slate-500">
          <Loader2 className="size-4 animate-spin" /> Разбор документов…
        </div>
      ) : tree.length === 0 ? (
        <p className="text-sm italic text-slate-500">
          Документы не распознаны. Проверьте, что загружены файлы .gge / .gsfx корректной
          структуры.
        </p>
      ) : (
        <ul className="space-y-0.5">
          {tree.map((g) => (
            <TreeGroupItem
              key={g.label}
              group={g}
              selectedDocKey={selectedDocKey}
              onSelect={onSelect}
              readonly={readonly}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

function TreeGroupItem({
  group,
  selectedDocKey,
  onSelect,
  readonly,
  depth = 0,
}: {
  group: DocTreeGroup;
  selectedDocKey: string | null;
  onSelect: (key: string) => void;
  readonly?: boolean;
  depth?: number;
}) {
  return (
    <li>
      <div
        className="px-2 py-1 text-xs font-semibold uppercase tracking-wide text-slate-500"
        style={{ paddingLeft: depth * 12 + 8 }}
      >
        {group.label}
        {group.docs.length > 0 && (
          <span className="ml-1 text-slate-400">({group.docs.length})</span>
        )}
      </div>
      <ul className="space-y-0.5">
        {group.docs.map((d) => {
          const key = `${d.filename}::${d._idx}`;
          const label = d.short_num || d.full_num || d.filename;
          const isSelected = selectedDocKey === key;
          return (
            <li key={key}>
              <button
                type="button"
                disabled={readonly}
                onClick={() => onSelect(key)}
                className={`flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm ${
                  isSelected
                    ? "bg-emerald-50 text-emerald-900 ring-1 ring-emerald-200"
                    : "text-slate-700 hover:bg-slate-50"
                } ${readonly ? "cursor-default" : ""}`}
                style={{ paddingLeft: depth * 12 + 16 }}
              >
                <FileCode className="size-4 shrink-0 text-slate-400" />
                <span className="font-mono text-[11px] text-slate-500">{d.doc_type}</span>
                <span className="truncate">
                  {label}
                  {d.name ? ` — ${d.name}` : ""}
                </span>
              </button>
            </li>
          );
        })}
        {group.children.map((c, i) => (
          <TreeGroupItem
            key={`${c.label}-${i}`}
            group={c}
            selectedDocKey={selectedDocKey}
            onSelect={onSelect}
            readonly={readonly}
            depth={depth + 1}
          />
        ))}
      </ul>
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
interface DocTreeGroup {
  label: string;
  docs: DocTreeDoc[];
  children: DocTreeGroup[];
}

/**
 * Строит дерево документов в требуемом порядке:
 *   ПЗ проектная → СССРС → ОСР (с подчинёнными ЛСР) →
 *   Конъюнктурный анализ → Ведомости объёмов работ → ПЗ сметная.
 *
 * ЛСР привязываются к ОСР по префиксу номера: первые два сегмента номера
 * ЛСР (например «01-01» из «01-01-01-01») совпадают с номером ОСР.
 */
function buildDocTree(documents: PackageDocument[]): DocTreeGroup[] {
  const docs: DocTreeDoc[] = documents.map((d, i) => ({ ...d, _idx: i }));

  const byType = (t: string) => docs.filter((d) => d.doc_type === t);

  const lsrDocs = byType("ЛСР");
  const osrDocs = byType("ОСР").sort(byNumber);
  const ssrssDocs = byType("ССРСС");
  const kaDocs = byType("КА");
  const vorDocs = byType("ВОР");
  const pzDocs = byType("ПЗ СД");

  // ЛСР без ОСР-родителя попадут в группу «Локальные сметные расчёты».
  const osrNumbers = osrDocs.map((o) => numPrefix(o.short_num || o.full_num || "", 2));
  const orphanLsr = lsrDocs.filter(
    (l) => !osrNumbers.some((n) => n && (l.short_num || l.full_num || "").startsWith(n)),
  );

  const osrGroups: DocTreeGroup[] = osrDocs.map((o) => {
    const prefix = numPrefix(o.short_num || o.full_num || "", 2);
    const children = lsrDocs
      .filter((l) => prefix && (l.short_num || l.full_num || "").startsWith(prefix))
      .sort(byNumber);
    return {
      label: `ОСР ${o.short_num || o.full_num || ""}`,
      docs: [o],
      children: [
        {
          label: `ЛСР (подчинённые)`,
          docs: children,
          children: [],
        },
      ],
    };
  });

  return [
    { label: "ПЗ проектная", docs: pzDocs, children: [] },
    { label: "ССРСС (сводный сметный расчёт)", docs: ssrssDocs, children: [] },
    ...osrGroups,
    { label: "Конъюнктурный анализ", docs: kaDocs, children: [] },
    { label: "Ведомости объёмов работ", docs: vorDocs, children: [] },
    { label: "ПЗ сметная", docs: [], children: [] },
    {
      label: "Локальные сметные расчёты (без ОСР)",
      docs: orphanLsr.sort(byNumber),
      children: [],
    },
  ].filter((g) => g.docs.length > 0 || g.children.length > 0);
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
        <p className="text-sm italic text-slate-500">Позиции в документе не распознаны.</p>
      )}
    </article>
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
