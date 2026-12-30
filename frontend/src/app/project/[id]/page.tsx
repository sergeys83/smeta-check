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
 * Скачивание Excel — только из сформированного протокола (вкладка «Протокол»);
 * выгрузка возможна полная и по установленному фильтру (значимость/правило/документ).
 * повторного запуска проверок.
 */
"use client";
import { buildDocNodes, type DocNode } from "@/lib/docTree";
import { Fragment, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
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
  type OsrPriceEl,
  type OsrPosition,
  type PackageDocument,
  type PzpRefDocument,
  type PzpSectionData,
  type RimData,
  type BimItem,
  type BimSection,
  type RimItem,
  type RimPriceBlock,
  type RimResource,
  type RimSection,
  type SsrChapter,
  type SsrTotals,
  type VorLink,
} from "@/lib/api";
import { AuditDropzone } from "@/components/AuditDropzone";
import { RulesSelector } from "@/components/RulesSelector";
import { ProtocolBrowser } from "@/components/ProtocolBrowser";
import { KacView } from "@/components/KacView";
import { useAuth } from "@/components/AuthProvider";

type TabKey = "files" | "project" | "protocol";

const TABS: { key: TabKey; label: string }[] = [
  { key: "files", label: "Загруженные файлы" },
  { key: "project", label: "Проект" },
  { key: "protocol", label: "Протокол" },
];

export default function ProjectPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { user, loading } = useAuth();

  // Неавторизованных — на страницу входа
  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [user, loading, router]);
  const queryClient = useQueryClient();

  const [tab, setTab] = useState<TabKey>("files");

  const [pendingFiles, setPendingFiles] = useState<File[]>([]);
  const [rules, setRules] = useState<AuditRule[]>([]);
  const [selectedRules, setSelectedRules] = useState<string[]>([]);
  const [isReexamine, setIsReexamine] = useState(false);
  const [loadingRules, setLoadingRules] = useState(true);

  const [selectedDocKey, setSelectedDocKey] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [pageError, setPageError] = useState<string | null>(null);
  const [uploadInfo, setUploadInfo] = useState<string | null>(null);
  const [result, setResult] = useState<AuditResponse | null>(null);
  const [auditElapsed, setAuditElapsed] = useState<number | null>(null);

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
    gcTime: 30 * 60_000,
    staleTime: 30 * 60_000,
  });

  // Автозагрузка последнего завершённого протокола при открытии проекта
  const latestRunQuery = useQuery({
    queryKey: ["project-latest-run", id, storedFiles.length],
    queryFn: async () => {
      const { runs } = await api.listAuditRuns(id);
      const lastDone = runs.find((r) => r.status === "done" && r.has_protocol);
      if (!lastDone) return null;
      return api.getAuditRun(id, lastDone.id);
    },
    enabled: hasStoredFiles && result === null,
    staleTime: 30 * 60_000,
  });

  useEffect(() => {
    if (result === null && latestRunQuery.data) {
      setResult(latestRunQuery.data);
    }
  }, [latestRunQuery.data, result]);

  const documents: PackageDocument[] = documentsQuery.data?.documents ?? [];
  useEffect(() => {
    let alive = true;
    setLoadingRules(true);
    api
      .listRules()
      .then((data) => {
        if (!alive) return;
        setRules(data.rules);
        const disabledByDefault = new Set([
          "KAC-01", "KAC-02", "KAC-03", "KAC-06",
          "KAC-07", "KAC-08", "KAC-09", "KAC-10",
        ]);
        setSelectedRules(
          data.rules.map((r) => r.code).filter((c) => !disabledByDefault.has(c))
        );
      })
      .catch((e: Error) => alive && setPageError(`Не удалось загрузить список правил: ${e.message}`))
      .finally(() => alive && setLoadingRules(false));
    return () => {
      alive = false;
    };
  }, []);

  const splitUploadMutation = useMutation({
    mutationFn: (files: File[]) => api.uploadSplitForms(files),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["project-documents", id] });
      queryClient.invalidateQueries({ queryKey: ["indices-status"] });
      setUploadInfo(
        `Сплит-форма загружена (${res.saved.map((s) => `${s.filename}: ${s.records_count} поз.`).join(", ")})`,
      );
      setPageError(null);
    },
    onError: (e: Error) => setPageError(e.message),
  });


  const missingSplits = documentsQuery.data?.missing_split_forms ?? [];


  const uploadMutation = useMutation({
    mutationFn: () => api.uploadFiles(id, pendingFiles),
    onSuccess: (res) => {
      setResult(null);
      queryClient.invalidateQueries({ queryKey: ["project", id] });
      queryClient.invalidateQueries({ queryKey: ["project-documents", id] });
      queryClient.invalidateQueries({ queryKey: ["project-latest-run", id] });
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
      setResult(null);
      queryClient.invalidateQueries({ queryKey: ["project", id] });
      queryClient.invalidateQueries({ queryKey: ["project-documents", id] });
      queryClient.invalidateQueries({ queryKey: ["project-latest-run", id] });
      queryClient.invalidateQueries({ queryKey: ["projects"] });
    },
    onError: (e: Error) => setPageError(e.message),
  });


  const runAudit = async () => {
    if (!hasStoredFiles || running) return;
    setPageError(null);
    setRunning(true);
    setAuditElapsed(null);
    try {
      // Бэкенд запускает проверку фоново и возвращает run_id;
      // runProjectAudit дожидается готовности и возвращает ПОЛНЫЙ результат.
      const res = await api.runProjectAudit(id, selectedRules, isReexamine, (sec) =>
        setAuditElapsed(sec),
      );
      if (!res.summary) {
        throw new Error("Сервер вернул неполный результат проверки");
      }
      setResult(res);
      setAuditElapsed(null);
      setTab("protocol");
    } catch (e) {
      setPageError(e instanceof Error ? e.message : "Неизвестная ошибка при проверке");
    } finally {
      setRunning(false);
      setAuditElapsed(null);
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
              {project?.fsnb_label && (
                <span
                  className="ml-2 rounded-md bg-emerald-50 px-2 py-0.5 text-xs font-semibold text-emerald-700"
                  title="Сметно-нормативная база, определённая по загруженным сметам"
                >
                  {project.fsnb_label}
                </span>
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
                  {auditElapsed != null && (
                    <span className="tabular-nums"> {Math.floor(auditElapsed / 60)}:{String(auditElapsed % 60).padStart(2, "0")}</span>
                  )}
                </>
              ) : (
                <>
                  <PlayCircle className="size-4" /> Проверить
                </>
              )}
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
              {t.key === "protocol" && result?.summary ? (
                <span className="ml-2 rounded-full bg-rose-100 px-1.5 py-0.5 text-[11px] font-semibold text-rose-700">
                  {result.summary.errors}
                </span>
              ) : null}
            </button>
          ))}
        </nav>
      </header>
      {missingSplits.length > 0 && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950">
          <div>
            <div className="font-semibold">
              Для проверки смет РИМ требуется Сплит-форма ФГИС ЦС
            </div>
            <div className="mt-0.5 text-xs text-amber-800">
              {missingSplits
                .map(
                  (m) =>
                    `${m.region_name} (код ${m.region_code}), период ${m.period || "не указан"} — ${m.lsr_count} ЛСР`,
                )
                .join("; ")}
            </div>
          </div>
          <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-amber-700">
            {splitUploadMutation.isPending ? "Загрузка..." : "Дозагрузить Сплит-форму (.csv / .xlsx)"}
            <input
              type="file"
              accept=".csv,.xlsx,.zip"
              multiple
              className="hidden"
              disabled={splitUploadMutation.isPending}
              onChange={(e) => {
                if (e.target.files && e.target.files.length > 0) {
                  splitUploadMutation.mutate(Array.from(e.target.files));
                }
              }}
            />
          </label>
        </div>
      )}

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
              <ProjectSidebar
                project={project}
                documentsQuery={documentsQuery}
                hasStoredFiles={hasStoredFiles}
                selectedDocKey={selectedDocKey}
                onSelect={setSelectedDocKey}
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
            (result?.summary ? (
              <div className="space-y-4">
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <StatCard label="Всего" value={result.summary.total} icon={Info} tone="text-slate-700" bg="bg-slate-100" />
                  <StatCard label="Ошибки" value={result.summary.errors} icon={CircleAlert} tone="text-rose-700" bg="bg-rose-100" />
                  <StatCard label="Замечания" value={result.summary.remarks} icon={TriangleAlert} tone="text-amber-700" bg="bg-amber-100" />
                  <StatCard label="Уведомления" value={result.summary.notices} icon={Info} tone="text-sky-700" bg="bg-sky-100" />
                </div>
                <ProtocolBrowser projectId={id} result={result} />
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
  documentsQuery: ReturnType<typeof useQuery<Awaited<ReturnType<typeof api.getProjectDocuments>>>>;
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
        {node.doc.changeKind === "add" && (
          <span className="shrink-0 rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800">
            ДОБ
          </span>
        )}
        {node.doc.changeKind === "exclude" && (
          <span className="shrink-0 rounded bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold text-rose-800">
            ИСКЛ
          </span>
        )}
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

/* ============ Вид ОСР (ObjectEstimate-3_01) ============ */

function OsrMoneyRow({
  label,
  totals,
  className,
}: {
  label: string;
  totals?: OsrPriceEl | null;
  className?: string;
}) {
  return (
    <tr className={className}>
      <td colSpan={3} className="border-b border-slate-100 px-2 py-1.5 font-semibold text-slate-800">
        {label}
      </td>
      <td className="border-b border-slate-100 px-2 py-1.5 text-right tabular-nums">{fmt(totals?.building)}</td>
      <td className="border-b border-slate-100 px-2 py-1.5 text-right tabular-nums">{fmt(totals?.mounting)}</td>
      <td className="border-b border-slate-100 px-2 py-1.5 text-right tabular-nums">{fmt(totals?.equipment)}</td>
      <td className="border-b border-slate-100 px-2 py-1.5 text-right tabular-nums">{fmt(totals?.other)}</td>
      <td className="border-b border-slate-100 px-2 py-1.5 text-right font-semibold tabular-nums">{fmt(totals?.total)}</td>
      <td />
    </tr>
  );
}

function OsrLinkedRows({ rows }: { rows?: OsrPosition[] }) {
  if (!rows || rows.length === 0) return null;
  return (
    <>
      {rows.map((r, i) => (
        <tr key={i}>
          <td className="border-b border-slate-50 px-2 py-1 text-xs text-slate-500">{r.num || i + 1}</td>
          <td className="border-b border-slate-50 px-2 py-1 text-slate-900">{r.name || "—"}</td>
          <td className="border-b border-slate-50 px-2 py-1 font-mono text-xs text-slate-600">{r.reason || "—"}</td>
          <td className="border-b border-slate-50 px-2 py-1 text-right tabular-nums">{fmt(r.building)}</td>
          <td className="border-b border-slate-50 px-2 py-1 text-right tabular-nums">{fmt(r.mounting)}</td>
          <td className="border-b border-slate-50 px-2 py-1 text-right tabular-nums">{fmt(r.equipment)}</td>
          <td className="border-b border-slate-50 px-2 py-1 text-right tabular-nums">{fmt(r.other)}</td>
          <td className="border-b border-slate-50 px-2 py-1 text-right font-semibold tabular-nums">{fmt(r.total)}</td>
          <td className="max-w-48 truncate border-b border-slate-50 px-2 py-1 text-xs text-slate-500" title={r.link}>
            {r.link || ""}
          </td>
        </tr>
      ))}
    </>
  );
}

function OsrView({ doc }: { doc: PackageDocument }) {
  const osr = doc.osr;
  if (!osr) return null;
  const sub = osr.subtotals;
  const pl = osr.price_level;
  const sum = osr.summary;

  return (
    <>
      {/* Шапка: уровень цен, регион, показатели объекта */}
      <div className="mb-4 grid gap-3 md:grid-cols-3">
        <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
          <div className="text-xs font-medium uppercase tracking-wide text-slate-400">Уровень цен</div>
          <div className="mt-1 text-sm text-slate-900">
            {pl?.year && <>{pl.year} год</>}
            {pl?.quarter && <>, {pl.quarter} квартал — </>}
            <b>{pl?.basic_price ? "базисный" : "текущий"}</b>
          </div>
          {(osr.created || osr.approved) && (
            <div className="mt-0.5 text-xs text-slate-500">
              {osr.created && <>Составлен: {osr.created}</>}
              {osr.created && osr.approved && " · "}
              {osr.approved && <>Утверждён: {osr.approved}</>}
            </div>
          )}
        </div>
        <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
          <div className="text-xs font-medium uppercase tracking-wide text-slate-400">Регион</div>
          <div className="mt-1 text-sm text-slate-900">
            {osr.region ? `${osr.region}${osr.sub_region ? `-${osr.sub_region}` : ""}` : "—"}
          </div>
          <div className="mt-0.5 text-xs text-slate-500">Регион / субрегион ФГИС ЦС</div>
        </div>
        <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
          <div className="text-xs font-medium uppercase tracking-wide text-slate-400">Показатели объекта</div>
          <div className="mt-1 text-sm text-slate-900">
            {osr.quantity ? (
              <>
                {fmt(osr.quantity)} {osr.quantity_unit || ""} × {fmt(osr.price_per_unit)} тыс. ={" "}
                <b>{fmt(osr.quantity && osr.price_per_unit ? osr.quantity * osr.price_per_unit : undefined)}</b> тыс. руб.
              </>
            ) : (
              "—"
            )}
          </div>
        </div>
      </div>

      {osr.reason && (
        <p className="mb-3 text-xs text-slate-500">
          <span className="font-medium uppercase tracking-wide text-slate-400">Основание: </span>
          {osr.reason}
        </p>
      )}

      {/* Форма ОСР: позиции и итоги, графы 4–8 */}
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-sm">
          <thead>
            <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="w-12 border-b border-slate-100 px-2 py-2">№</th>
              <th className="border-b border-slate-100 px-2 py-2">Наименование</th>
              <th className="w-44 border-b border-slate-100 px-2 py-2">Обоснование</th>
              <th className="w-28 border-b border-slate-100 px-2 py-2 text-right">Строит. работы</th>
              <th className="w-28 border-b border-slate-100 px-2 py-2 text-right">Монтажные работы</th>
              <th className="w-28 border-b border-slate-100 px-2 py-2 text-right">Оборудование</th>
              <th className="w-24 border-b border-slate-100 px-2 py-2 text-right">Прочие</th>
              <th className="w-28 border-b border-slate-100 px-2 py-2 text-right">Всего</th>
              <th className="w-48 border-b border-slate-100 px-2 py-2">Файл ЛСР</th>
            </tr>
          </thead>
          <tbody>
            {osr.positions.map((p, i) => (
              <tr key={i}>
                <td className="border-b border-slate-50 px-2 py-1.5 text-slate-900">{p.num || i + 1}</td>
                <td className="border-b border-slate-50 px-2 py-1.5 text-slate-900">
                  {p.row_type && p.row_type !== "ЛСР" && (
                    <span className="mr-1.5 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">
                      {p.row_type}
                    </span>
                  )}
                  {p.name || "—"}
                </td>
                <td className="border-b border-slate-50 px-2 py-1.5 font-mono text-xs text-slate-600">
                  {p.reason || "—"}
                </td>
                <td className="border-b border-slate-50 px-2 py-1.5 text-right tabular-nums">{fmt(p.building)}</td>
                <td className="border-b border-slate-50 px-2 py-1.5 text-right tabular-nums">{fmt(p.mounting)}</td>
                <td className="border-b border-slate-50 px-2 py-1.5 text-right tabular-nums">{fmt(p.equipment)}</td>
                <td className="border-b border-slate-50 px-2 py-1.5 text-right tabular-nums">{fmt(p.other)}</td>
                <td className="border-b border-slate-50 px-2 py-1.5 text-right font-semibold tabular-nums">{fmt(p.total)}</td>
                <td className="max-w-48 truncate border-b border-slate-50 px-2 py-1.5 text-xs text-slate-500" title={p.link}>
                  {p.link || ""}
                </td>
              </tr>
            ))}

            <OsrMoneyRow label="Итого по локальным сметным расчетам (подраздел 1)" totals={sub.sub_summary_1} className="bg-slate-50" />
            <OsrLinkedRows rows={sub.temp_buildings} />
            <OsrMoneyRow label="Итого с временными зданиями и сооружениями (подраздел 2)" totals={sub.sub_summary_2} className="bg-slate-50" />
            <OsrLinkedRows rows={sub.additions} />
            <OsrMoneyRow label="Итого с дополнительными затратами (подраздел 3)" totals={sub.sub_summary_3} className="bg-slate-50" />
            <OsrLinkedRows rows={sub.extra} />
            <OsrMoneyRow label="Итого с прочими затратами (подраздел 4)" totals={sub.sub_summary_4} className="bg-slate-100" />
            {sum && <OsrMoneyRow label="ВСЕГО по объектному сметному расчету" totals={sum} className="bg-emerald-50" />}
          </tbody>
        </table>
      </div>

      {/* Подписи */}
      {(osr.signatures ?? []).length > 0 && (
        <PzSection title="Подписи">
          <div className="grid gap-1 text-sm md:grid-cols-2">
            {osr.signatures!.map((s, i) => (
              <div key={i} className="text-slate-700">
                <span className="text-xs uppercase tracking-wide text-slate-400">{s.role}</span>:{" "}
                <b className="text-slate-900">{s.name}</b>
                {s.position && ` — ${s.position}`}
                {s.department && `, ${s.department}`}
              </div>
            ))}
          </div>
        </PzSection>
      )}
    </>
  );
}

/* ============ Вид ВОР (QuantityTakeoff-3_01) ============ */

const VOR_TYPE_TONE: Record<string, string> = {
  "работа": "bg-sky-50 text-sky-700",
  "оборудование": "bg-violet-50 text-violet-700",
  "материал": "bg-amber-50 text-amber-700",
  "машина": "bg-slate-100 text-slate-600",
  "перевозка": "bg-teal-50 text-teal-700",
  "прочее": "bg-slate-100 text-slate-600",
};

function VorTypeBadge({ type }: { type?: string }) {
  if (!type) return null;
  return (
    <span className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${VOR_TYPE_TONE[type] ?? "bg-slate-100 text-slate-600"}`}>
      {type}
    </span>
  );
}

function VorLinks({ links }: { links: VorLink[] }) {
  if (!links || links.length === 0) return null;
  return (
    <div className="space-y-0.5">
      {links.map((l, i) => (
        <div key={i} className="text-[11px] leading-snug text-slate-500">
          <span className="font-medium text-slate-600">{l.file || "—"}</span>
          {l.page && <> · стр. {l.page}</>}
          {l.page_desc && (
            <div className="pl-2 text-slate-400" title={l.page_desc}>
              {l.page_desc}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

function VorView({ doc }: { doc: PackageDocument }) {
  const vor = doc.vor;
  if (!vor) return null;

  return (
    <>
      {/* Шапка документа */}
      <div className="mb-4 grid gap-3 md:grid-cols-3">
        <div className="rounded-lg border border-slate-100 bg-slate-50 p-3 md:col-span-2">
          <div className="text-xs font-medium uppercase tracking-wide text-slate-400">Объект</div>
          <div className="mt-1 text-sm text-slate-900">{vor.object_name || doc.object_name || "—"}</div>
          {vor.construction_name && (
            <div className="mt-0.5 text-xs text-slate-500">Стройка: {vor.construction_name}</div>
          )}
        </div>
        <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
          <div className="text-xs font-medium uppercase tracking-wide text-slate-400">Реквизиты</div>
          <div className="mt-1 text-sm text-slate-900">
            {vor.full_num || doc.full_num} {vor.date ? `· от ${vor.date}` : ""}
          </div>
        </div>
      </div>

      {vor.reason && (
        <p className="mb-3 text-xs text-slate-500">
          <span className="font-medium uppercase tracking-wide text-slate-400">Основание: </span>
          {vor.reason}
        </p>
      )}

      {(vor.files ?? []).length > 0 && (
        <div className="mb-4 rounded-lg border border-slate-100 bg-white p-3">
          <div className="text-xs font-medium uppercase tracking-wide text-slate-400">
            Файлы обоснований (на них ссылаются позиции)
          </div>
          <ul className="mt-1 list-inside list-disc text-sm text-slate-800">
            {vor.files!.map((f, i) => (
              <li key={i}>{f.filename}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Разделы и позиции */}
      <div className="space-y-4">
        {(vor.sections ?? []).map((sec, si) => (
          <div key={si}>
            <h4 className="mb-1.5 text-sm font-semibold text-slate-800">
              {sec.num ? <>Раздел {sec.num}. </> : null}
              {sec.name}
            </h4>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-sm">
                <thead>
                  <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
                    <th className="w-12 border-b border-slate-100 px-2 py-2">№</th>
                    <th className="w-28 border-b border-slate-100 px-2 py-2">Тип</th>
                    <th className="border-b border-slate-100 px-2 py-2">Наименование</th>
                    <th className="w-16 border-b border-slate-100 px-2 py-2">Ед.</th>
                    <th className="w-28 border-b border-slate-100 px-2 py-2 text-right">Кол-во</th>
                    <th className="w-72 border-b border-slate-100 px-2 py-2">Обоснование (лист/страница)</th>
                    <th className="w-56 border-b border-slate-100 px-2 py-2">Комментарий</th>
                  </tr>
                </thead>
                <tbody>
                  {sec.items.map((it, i) => (
                    <tr
                      key={i}
                      className={it.is_sub_resource ? "bg-slate-50/60 text-xs text-slate-600" : "text-slate-900"}
                    >
                      <td className="border-b border-slate-50 px-2 py-1.5">
                        {it.is_sub_resource ? <span className="pl-2 text-slate-400">↳ {it.num}</span> : it.num || i + 1}
                      </td>
                      <td className="border-b border-slate-50 px-2 py-1.5">
                        <VorTypeBadge type={it.type} />
                      </td>
                      <td className="border-b border-slate-50 px-2 py-1.5">{it.name || "—"}</td>
                      <td className="border-b border-slate-50 px-2 py-1.5">{it.unit || "—"}</td>
                      <td className="border-b border-slate-50 px-2 py-1.5 text-right tabular-nums">
                        {fmt(it.qty)}
                        {it.formula && it.formula !== String(it.qty) && (
                          <div className="text-[10px] text-slate-400">= {it.formula}</div>
                        )}
                      </td>
                      <td className="border-b border-slate-50 px-2 py-1.5">
                        {!it.is_sub_resource && <VorLinks links={it.raw_links ?? it.linked_files ?? []} />}
                      </td>
                      <td className="border-b border-slate-50 px-2 py-1.5 text-xs text-slate-500">{it.comment || ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ))}
        {(vor.sections ?? []).length === 0 && (
          <p className="text-sm italic text-slate-500">Разделы в документе не распознаны.</p>
        )}
      </div>

      {/* Подписи */}
      {(vor.signatures ?? []).length > 0 && (
        <PzSection title="Подписи">
          <div className="grid gap-1 text-sm md:grid-cols-2">
            {vor.signatures!.map((s, i) => (
              <div key={i} className="text-slate-700">
                <span className="text-xs uppercase tracking-wide text-slate-400">{s.role}</span>:{" "}
                <b className="text-slate-900">{s.name}</b>
                {s.position && ` — ${s.position}`}
              </div>
            ))}
          </div>
        </PzSection>
      )}
    </>
  );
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

      {doc.doc_type === "КА" && <KacView doc={doc} />}

      {doc.doc_type === "ОСР" && doc.osr && <OsrView doc={doc} />}

      {doc.doc_type === "ВОР" && <VorView doc={doc} />}

      {doc.ssr && <SsrssView doc={doc} />}

      {!doc.ssr && doc.rim && <LsrRimView doc={doc} />}

      {/* ЛСР БИМ: выходная форма (СМР/ПНР) */}
      {!doc.ssr && !doc.rim && doc.method === "БИМ" && <LsrBimView doc={doc} />}

      {!doc.ssr && !doc.rim && doc.method !== "БИМ" && costs && (
        <div className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
          <CostCell label="Всего" value={costs.total} />
          <CostCell label="Строит." value={costs.building} />
          <CostCell label="Монтаж" value={costs.mounting} />
          <CostCell label="Оборуд." value={costs.equipment} />
          <CostCell label="Прочие" value={costs.other} />
          {costs.has_idle && <CostCell label="ПНР (вхолостую)" value={costs.idle_total} />}
        </div>
      )}

      {!doc.ssr &&
      !doc.rim &&
      doc.method !== "БИМ" &&
      doc.doc_type !== "КА" &&
      !doc.osr &&
      doc.doc_type !== "ВОР" &&
      items.length > 0 ? (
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
        !doc.rim &&
        doc.method !== "БИМ" &&
        doc.doc_type !== "ПЗ проектная" &&
        doc.doc_type !== "КА" &&
        !doc.osr &&
        doc.doc_type !== "ВОР" && (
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

/* ============ ЛСР БИМ: выходная форма (LocalEstimateBaseIndexMethod-3_01) ============ */

/** Итоговая строка концевика раздела / итогов по смете: метрика слева,
 *  сумма — в графе 12 (деньги) или графе 7 (затраты труда, чел.-ч). */
function BimTotalRow({
  label,
  base,
  cur,
  zt,
  bold = false,
  italic = false,
  indent = 0,
}: {
  label: string;
  base?: number;
  cur?: number;
  zt?: number;
  bold?: boolean;
  italic?: boolean;
  indent?: number;
}) {
  const cls = RIM_TDL + (bold ? " font-bold" : "") + (italic ? " italic" : "") + (indent === 1 ? " pl-5" : indent === 2 ? " pl-9" : "");
  return (
    <tr>
      <td className={RIM_TDC} colSpan={2} />
      <td className={cls}>{label}</td>
      <td className={RIM_TD} colSpan={3} />
      <td className={RIM_TD + (bold ? " font-bold" : "")}>{rimNum(zt)}</td>
      <td className={RIM_TD} colSpan={2} />
      <td className={RIM_TD + (bold ? " font-bold" : "")}>{rimMoney(base)}</td>
      <td className={RIM_TD} />
      <td className={RIM_TD + (bold ? " font-bold" : "")}>{rimMoney(cur)}</td>
    </tr>
  );
}

/** Ненулевая проверка: 0 не печатаем (как в ГРАНД-экспорте). */
function bimHas(v?: number): boolean {
  return !!v && Math.abs(v) > 1e-9;
}

/** Все строки одной расценки ЛСР БИМ: подстроки элементов затрат, как в
 *  форме Минстроя (1 ОТ, 2 ЭМ, 3 в т.ч. ОТм, 4 М, ЗТ/ЗТм, Итого по расценке,
 *  ФОТ, НР, СП, Всего по позиции). Работает и для СМР, и для ПНР — различие
 *  только в данных (названия НР/СП, состав элементов). */
function BimItemRows({ item }: { item: BimItem }) {
  const qtyCoef =
    item.final_coefs && bimHas(item.final_coefs["Расход"]) ? item.final_coefs["Расход"] : 1;

  const elemRow = (
    num: string,
    title: string,
    unitVal: number | undefined,
    baseVal: number | undefined,
    curVal: number | undefined,
    idxVal: number | undefined,
    bold = false,
  ) => (
    <tr>
      <td className={RIM_TDC} />
      <td className={RIM_TDC}>{num}</td>
      <td className={RIM_TDL + (bold ? " font-medium" : "")}>{title}</td>
      <td className={RIM_TDC} />
      <td className={RIM_TD} />
      <td className={RIM_TD} />
      <td className={RIM_TD} />
      <td className={RIM_TD}>{rimNum(unitVal)}</td>
      <td className={RIM_TD} />
      <td className={RIM_TD + (bold ? " font-semibold" : "")}>{rimMoney(baseVal)}</td>
      <td className={RIM_TD}>{rimNum(idxVal)}</td>
      <td className={RIM_TD + (bold ? " font-semibold" : "")}>{rimMoney(curVal)}</td>
    </tr>
  );

  return (
    <>
      {/* Расценка (графы 1-7) */}
      <tr className="bg-slate-50/60">
        <td className={RIM_TDC}>{item.num}</td>
        <td className={RIM_TDL + " font-mono"}>{item.code}</td>
        <td className={RIM_TDL + " font-semibold"}>{item.name}</td>
        <td className={RIM_TDC}>{item.unit}</td>
        <td className={RIM_TD}>{rimNum(item.qty_unit ?? item.qty)}</td>
        <td className={RIM_TD}>{rimNum(qtyCoef)}</td>
        <td className={RIM_TD}>{rimNum(item.qty)}</td>
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
      </tr>

      {/* Формула объёма («Объем=Расчет / 100», «Объем=90*1.02») */}
      {!!item.qty_formula && (
        <tr>
          <td className={RIM_TDC} />
          <td className={RIM_TDC} />
          <td className={RIM_TDL + " italic text-slate-500"}>Объем={item.qty_formula}</td>
          <td className={RIM_TDC} colSpan={9} />
        </tr>
      )}

      {/* 1. ОТ — оплата труда рабочих */}
      {(bimHas(item.ot_base) || bimHas(item.ot_cur)) &&
        elemRow("1", "ОТ", item.unit_ot, item.ot_base, item.ot_cur, item.indices_map?.ot)}

      {/* 2. ЭМ — эксплуатация машин и механизмов */}
      {(bimHas(item.em_base) || bimHas(item.em_cur)) &&
        elemRow("2", "ЭМ", item.unit_em, item.em_base, item.em_cur, item.indices_map?.em)}

      {/* 3. в т.ч. ОТм — оплата труда машинистов */}
      {(bimHas(item.otm_base) || bimHas(item.otm_cur)) &&
        elemRow("3", "в т.ч. ОТм", item.unit_otm, item.otm_base, item.otm_cur, item.indices_map?.ot)}

      {/* 4. М — материальные ресурсы */}
      {(bimHas(item.mat_base) || bimHas(item.mat_cur)) &&
        elemRow("4", "М", item.unit_mat, item.mat_base, item.mat_cur, item.indices_map?.mat)}

      {/* ЗТ / ЗТм — нормативные затраты труда */}
      {(bimHas(item.unit_zt) || bimHas(item.zt)) && (
        <tr>
          <td className={RIM_TDC} />
          <td className={RIM_TDC} />
          <td className={RIM_TDL}>ЗТ</td>
          <td className={RIM_TDC}>чел.-ч</td>
          <td className={RIM_TD}>{rimNum(item.unit_zt ?? (item.qty ? item.zt && item.zt / item.qty : item.zt))}</td>
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimNum(item.zt)}</td>
          <td className={RIM_TD} colSpan={5} />
        </tr>
      )}
      {(bimHas(item.unit_ztm) || bimHas(item.ztm)) && (
        <tr>
          <td className={RIM_TDC} />
          <td className={RIM_TDC} />
          <td className={RIM_TDL}>ЗТм</td>
          <td className={RIM_TDC}>чел.-ч</td>
          <td className={RIM_TD}>{rimNum(item.unit_ztm ?? (item.qty ? item.ztm && item.ztm / item.qty : item.ztm))}</td>
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimNum(item.ztm)}</td>
          <td className={RIM_TD} colSpan={5} />
        </tr>
      )}

      {/* Итого по расценке (прямые затраты) */}
      <tr>
        <td className={RIM_TDC} />
        <td className={RIM_TDC} />
        <td className={RIM_TDL + " border-t border-slate-300 font-medium"}>Итого по расценке</td>
        <td className={RIM_TDC} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD}>{rimNum(item.unit_pz)}</td>
        <td className={RIM_TD} />
        <td className={RIM_TD + " border-t border-slate-300 font-medium"}>{rimMoney(item.direct_base)}</td>
        <td className={RIM_TD} />
        <td className={RIM_TD} />
      </tr>

      {/* ФОТ */}
      {(bimHas(item.fot_base) || bimHas(item.fot_cur)) && (
        <tr>
          <td className={RIM_TDC} />
          <td className={RIM_TDC} />
          <td className={RIM_TDL}>ФОТ</td>
          <td className={RIM_TDC} colSpan={7} />
          <td className={RIM_TD}>{rimMoney(item.fot_base)}</td>
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimMoney(item.fot_cur)}</td>
        </tr>
      )}

      {/* НР и СП */}
      {item.nr && (
        <tr>
          <td className={RIM_TDC} />
          <td className={RIM_TDL}>
            {item.nr.code}
            {item.nr.coeff_reasons ? `_${item.nr.coeff_reasons}` : ""}
          </td>
          <td className={RIM_TDL}>
            НР <i>({item.nr.name})</i>
          </td>
          <td className={RIM_TDC}>%</td>
          <td className={RIM_TD}>{rimNum(item.nr.base_rate)}</td>
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimNum(item.nr.rate)}</td>
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimMoney(item.nr.value_base)}</td>
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimMoney(item.nr.value_cur)}</td>
        </tr>
      )}
      {item.sp && (
        <tr>
          <td className={RIM_TDC} />
          <td className={RIM_TDL}>
            {item.sp.code}
            {item.sp.coeff_reasons ? `_${item.sp.coeff_reasons}` : ""}
          </td>
          <td className={RIM_TDL}>
            СП <i>({item.sp.name})</i>
          </td>
          <td className={RIM_TDC}>%</td>
          <td className={RIM_TD}>{rimNum(item.sp.base_rate)}</td>
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimNum(item.sp.rate)}</td>
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimMoney(item.sp.value_base)}</td>
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimMoney(item.sp.value_cur)}</td>
        </tr>
      )}

      {/* Всего по позиции */}
      <tr className="bg-slate-50/60">
        <td className={RIM_TDC} />
        <td className={RIM_TDC} />
        <td className={RIM_TDL + " font-bold"}>Всего по позиции</td>
        <td className={RIM_TDC} colSpan={6} />
        <td className={RIM_TD + " font-bold"}>{rimMoney(item.total_base)}</td>
        <td className={RIM_TD} />
        <td className={RIM_TD + " font-bold"}>{rimMoney(item.total_cur)}</td>
      </tr>
    </>
  );
}

/** Отдельная ресурсная позиция БИМ (материал / оборудование / перевозка):
 *  строка ресурса + формула объёма + «Всего по позиции». */
function BimMatItemRow({ item }: { item: BimItem }) {
  const qtyCoef =
    item.final_coefs && bimHas(item.final_coefs["Расход"]) ? item.final_coefs["Расход"] : 1;
  const totalBase = item.item_total_base ?? item.total_base;
  const totalCur = item.item_total_cur ?? item.total_cur;
  return (
    <>
      <tr>
        <td className={RIM_TDC}>{item.num}</td>
        <td className={RIM_TDL + " font-mono"}>{item.code}</td>
        <td className={RIM_TDL}>{item.name}</td>
        <td className={RIM_TDC}>{item.unit}</td>
        <td className={RIM_TD}>{rimNum(item.qty_per_unit ?? item.qty)}</td>
        <td className={RIM_TD}>{rimNum(qtyCoef)}</td>
        <td className={RIM_TD}>{rimNum(item.qty)}</td>
        <td className={RIM_TD}>{rimMoney(item.price_base_unit)}</td>
        <td className={RIM_TD} />
        <td className={RIM_TD}>{rimMoney(item.total_base)}</td>
        <td className={RIM_TD}>{rimNum(item.index)}</td>
        <td className={RIM_TD}>{rimMoney(item.total_cur)}</td>
      </tr>
      {!!item.qty_formula && (
        <tr>
          <td className={RIM_TDC} />
          <td className={RIM_TDC} />
          <td className={RIM_TDL + " italic text-slate-500"}>Объем={item.qty_formula}</td>
          <td className={RIM_TDC} colSpan={9} />
        </tr>
      )}
      <tr className="bg-slate-50/60">
        <td className={RIM_TDC} />
        <td className={RIM_TDC} />
        <td className={RIM_TDL + " font-bold"}>Всего по позиции</td>
        <td className={RIM_TDC} colSpan={6} />
        <td className={RIM_TD + " font-bold"}>{rimMoney(totalBase)}</td>
        <td className={RIM_TD} />
        <td className={RIM_TD + " font-bold"}>{rimMoney(totalCur)}</td>
      </tr>
    </>
  );
}

/** Концевик раздела ЛСР БИМ (SectionPrice): прямые затраты, элементы,
 *  ПНР (прочие затраты), ФОТ/НР/СП, всего по разделу, справочно ЗТ. */
function BimSectionEndRows({ section }: { section: BimSection }) {
  const isPnr = bimHas(section.other_base) || bimHas(section.other_cur);
  return (
    <>
      <tr className="bg-slate-100">
        <td className={RIM_TDL + " font-bold"} colSpan={12}>
          Итоги по разделу {section.num} {section.name ?? ""}
        </td>
      </tr>
      <BimTotalRow label="Всего прямые затраты (справочно)" base={section.direct_base} cur={section.direct_cur} />
      <BimTotalRow label="в том числе" italic />
      <BimTotalRow label="Оплата труда рабочих" base={section.ot_base} cur={section.ot_cur} indent={1} />
      {bimHas(section.mach_base) && <BimTotalRow label="Эксплуатация машин и механизмов" base={section.mach_base} cur={section.mach_cur} indent={1} />}
      {bimHas(section.mat_base) && <BimTotalRow label="Материальные ресурсы" base={section.mat_base} cur={section.mat_cur} indent={1} />}
      {isPnr && (
        <>
          <BimTotalRow label="Прочие затраты" base={section.other_base} cur={section.other_cur} />
          <BimTotalRow label="Пусконаладочные работы" base={section.other_base} cur={section.other_cur} />
          <BimTotalRow label="в том числе" italic />
          <BimTotalRow label="оплата труда" base={section.ot_base} cur={section.ot_cur} indent={1} />
          <BimTotalRow label="накладные расходы" base={section.nr_base} cur={section.nr_cur} indent={1} />
          <BimTotalRow label="сметная прибыль" base={section.sp_base} cur={section.sp_cur} indent={1} />
        </>
      )}
      <BimTotalRow label="Всего ФОТ (справочно)" base={section.fot_base} cur={section.fot_cur} />
      <BimTotalRow label="Всего накладные расходы (справочно)" base={section.nr_base} cur={section.nr_cur} />
      <BimTotalRow label="Всего сметная прибыль (справочно)" base={section.sp_base} cur={section.sp_cur} />
      <BimTotalRow label={`Всего по разделу ${section.num} ${section.name ?? ""}`} base={section.total_base} cur={section.total_cur} bold />
      <BimTotalRow label="справочно:" bold />
      <BimTotalRow label="Затраты труда рабочих" zt={section.zt} indent={1} />
      <BimTotalRow label="Затраты труда машинистов" zt={section.ztm} indent={1} />
    </>
  );
}

/** «ИТОГИ ПО СМЕТЕ» (EstimatePrice → Summary + виды работ). */
function BimCommonTotals({ doc }: { doc: PackageDocument }) {
  const p = doc.estimate_price;
  if (!p) return null;
  const isPnr = bimHas(p.other_base) || bimHas(p.other_cur);
  return (
    <tbody>
      <tr className="bg-slate-100">
        <td className={RIM_TDL + " font-bold"} colSpan={12}>
          ИТОГИ ПО СМЕТЕ
        </td>
      </tr>
      {bimHas(p.building_cur) && <BimTotalRow label="ВСЕГО строительные работы" base={p.building_base} cur={p.building_cur} bold />}
      {bimHas(p.mounting_cur) && <BimTotalRow label="ВСЕГО монтажные работы" base={p.mounting_base} cur={p.mounting_cur} bold />}
      {bimHas(p.equip_cur) && <BimTotalRow label="ВСЕГО оборудование" base={p.equip_base} cur={p.equip_cur} bold />}
      <BimTotalRow label="Всего прямые затраты (справочно)" base={p.direct_base} cur={p.direct_cur} />
      <BimTotalRow label="в том числе" italic />
      <BimTotalRow label="Оплата труда рабочих" base={p.ot_base} cur={p.ot_cur} indent={1} />
      {bimHas(p.mach_base) && <BimTotalRow label="Эксплуатация машин и механизмов" base={p.mach_base} cur={p.mach_cur} indent={1} />}
      {bimHas(p.mat_base) && <BimTotalRow label="Материальные ресурсы" base={p.mat_base} cur={p.mat_cur} indent={1} />}
      {isPnr && (
        <>
          <BimTotalRow label="Прочие затраты" base={p.other_base} cur={p.other_cur} />
          <BimTotalRow label="Пусконаладочные работы" base={p.other_base} cur={p.other_cur} />
          <BimTotalRow label="в том числе" italic />
          <BimTotalRow label="оплата труда" base={p.ot_base} cur={p.ot_cur} indent={1} />
          <BimTotalRow label="накладные расходы" base={p.nr_base} cur={p.nr_cur} indent={1} />
          <BimTotalRow label="сметная прибыль" base={p.sp_base} cur={p.sp_cur} indent={1} />
        </>
      )}
      <BimTotalRow label="ВСЕГО ПО СМЕТЕ" base={p.total_base} cur={p.total_cur} bold />
      <BimTotalRow label="Всего ФОТ (справочно)" base={p.fot_base} cur={p.fot_cur} />
      <BimTotalRow label="Всего накладные расходы (справочно)" base={p.nr_base} cur={p.nr_cur} />
      <BimTotalRow label="Всего сметная прибыль (справочно)" base={p.sp_base} cur={p.sp_cur} />
      <BimTotalRow label="Справочно" bold />
      <BimTotalRow label="Затраты труда рабочих" zt={p.zt} indent={1} />
      <BimTotalRow label="Затраты труда машинистов" zt={p.ztm} indent={1} />
      {(bimHas(p.idle_base) || bimHas(p.idle_cur)) && <BimTotalRow label="ПНР «вхолостую»" base={p.idle_base} cur={p.idle_cur} bold />}
      {(bimHas(p.load_base) || bimHas(p.load_cur)) && <BimTotalRow label="ПНР «под нагрузкой»" base={p.load_base} cur={p.load_cur} bold />}
    </tbody>
  );
}

/** Шапка выходной формы ЛСР БИМ (реквизиты — те же блоки Legal, что у РИМ). */
function BimHeader({ doc }: { doc: PackageDocument }) {
  const legalNames = [
    doc.legal_main?.name,
    doc.legal_metodology?.name,
    doc.legal_overheads?.name,
    doc.legal_profits?.name,
  ]
    .filter(Boolean)
    .join(" ");
  const legalOrders = [
    doc.legal_main?.orders,
    doc.legal_metodology?.orders,
    doc.legal_overheads?.orders,
    doc.legal_profits?.orders,
  ]
    .filter(Boolean)
    .join("; ");
  const costs = doc.costs ?? {};
  const th = (v?: number) => (v ? rimThousand(v) : "");
  const thPair = (v?: number, b?: number) =>
    v ? `${rimThousand(v)}${b ? ` (${rimThousand(b)})` : ""}` : "";

  return (
    <div className="mb-5">
      <RimHeadRow label="Наименование программного продукта" value={doc.soft} />
      <RimHeadRow label="Наименование редакции сметных нормативов" value={legalNames} />
      <RimHeadRow
        label="Реквизиты приказа Минстроя России об утверждении дополнений и изменений к сметным нормативам"
        value={legalOrders}
      />
      <RimHeadRow
        label="Реквизиты письма Минстроя России об индексах изменения сметной стоимости строительства, включаемые в федеральный реестр сметных нормативов и размещаемые в ФГИС ценообразования в строительстве"
        value={[doc.legal_indexes?.name, doc.legal_indexes?.orders].filter(Boolean).join("; ")}
      />
      <RimHeadRow
        label="Реквизиты нормативного правового акта об утверждении оплаты труда"
        value={doc.salary}
      />
      <RimHeadRow label="Наименование субъекта Российской Федерации" value={doc.region} />
      <RimHeadRow label="Наименование зоны субъекта Российской Федерации" value={doc.price_zone} />

      <div className="mt-4 text-center text-base font-semibold text-slate-900">{doc.construction_name || doc.name}</div>
      <div className="text-center text-xs italic text-slate-400">(наименование стройки)</div>
      <div className="mt-2 text-center text-sm text-slate-900">{doc.object_name}</div>
      <div className="text-center text-xs italic text-slate-400">(наименование объекта капитального строительства)</div>

      <h3 className="mt-4 text-center text-lg font-bold text-slate-900">
        {String(doc.full_num || "").startsWith("ЛОКАЛЬНЫЙ")
          ? doc.full_num
          : `ЛОКАЛЬНЫЙ СМЕТНЫЙ РАСЧЕТ (СМЕТА) № ${doc.full_num || doc.short_num || ""}`}
      </h3>
      <div className="text-center text-sm text-slate-900">{doc.name}</div>
      <div className="text-center text-xs italic text-slate-400">(наименование работ и затрат)</div>

      <div className="mt-4 grid gap-x-8 gap-y-1 text-sm md:grid-cols-2">
        <div className="flex gap-2">
          <span className="shrink-0 text-slate-500">Составлен</span>
          <span className="flex-1 border-b border-slate-300 pb-0.5 text-center font-medium">базисно-индексным</span>
          <span className="shrink-0 text-slate-500">методом</span>
        </div>
        <div />
        <div className="flex gap-2">
          <span className="shrink-0 text-slate-500">Основание</span>
          <span className="flex-1 border-b border-slate-300 pb-0.5 text-slate-900">{doc.reason || "—"}</span>
        </div>
        <div className="text-xs italic text-slate-400">(проектная и (или) иная техническая документация)</div>
      </div>

      <div className="mt-4 grid gap-x-8 text-sm md:grid-cols-2">
        <div>
          <div className="flex gap-2">
            <span className="shrink-0 font-semibold">Составлен(а) в текущем (базисном) уровне цен</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">
              {doc.current_price_level}
              {doc.base_price_date ? ` (${doc.base_price_date})` : ""}
            </span>
          </div>
          <div className="mt-3 flex gap-2">
            <span className="shrink-0 font-semibold">Сметная стоимость</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">
              {thPair(costs.total_rub, costs.total_base_rub)}
            </span>
            <span className="shrink-0 text-slate-500">тыс. руб.</span>
          </div>
          <div className="mt-1 pl-4 italic text-slate-500">в том числе:</div>
          <div className="mt-1 flex gap-2">
            <span className="shrink-0 font-semibold">строительных работ</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">
              {thPair(costs.building_rub, costs.building_base_rub)}
            </span>
            <span className="shrink-0 text-slate-500">тыс. руб.</span>
          </div>
          <div className="mt-1 flex gap-2">
            <span className="shrink-0 font-semibold">монтажных работ</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">
              {thPair(costs.mounting_rub, costs.mounting_base_rub)}
            </span>
            <span className="shrink-0 text-slate-500">тыс. руб.</span>
          </div>
          <div className="mt-1 flex gap-2">
            <span className="shrink-0 font-semibold">оборудования</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">
              {thPair(costs.equipment_rub, costs.equipment_base_rub)}
            </span>
            <span className="shrink-0 text-slate-500">тыс. руб.</span>
          </div>
          <div className="mt-1 flex gap-2">
            <span className="shrink-0 font-semibold">прочих затрат</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">
              {thPair(costs.other_rub, costs.other_base_rub)}
            </span>
            <span className="shrink-0 text-slate-500">тыс. руб.</span>
          </div>
        </div>
        <div>
          <div className="flex gap-2">
            <span className="shrink-0 text-slate-500">Средства на оплату труда рабочих</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">
              {th(costs.ot_rub)}
              {costs.ot_base_rub ? ` (${th(costs.ot_base_rub)})` : ""} тыс. руб.
            </span>
          </div>
          <div className="mt-1 flex gap-2">
            <span className="shrink-0 text-slate-500">Нормативные затраты труда рабочих</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">
              {rimNum(costs.zt_total)} чел.час.
            </span>
          </div>
          <div className="mt-1 flex gap-2">
            <span className="shrink-0 text-slate-500">Нормативные затраты труда машинистов</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">
              {rimNum(costs.ztm_total)} чел.час.
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}

/** Полная выходная форма ЛСР БИМ: шапка, 12-графная таблица с подстроками
 *  элементов затрат (СМР и ПНР), концевики разделов, итоги по смете, подписи. */
function LsrBimView({ doc }: { doc: PackageDocument }) {
  const sections = (doc.sections ?? []) as BimSection[];

  return (
    <div className="mt-2">
      <BimHeader doc={doc} />

      <div className="overflow-x-auto">
        <table className="w-full min-w-[1020px] border-collapse text-xs">
          <thead>
            <tr className="bg-slate-50 text-center text-[11px] uppercase tracking-wide text-slate-500">
              <th className="border border-slate-200 px-1.5 py-1.5" rowSpan={2}>
                № п/п
              </th>
              <th className="border border-slate-200 px-1.5 py-1.5" rowSpan={2}>
                Обоснование
              </th>
              <th className="border border-slate-200 px-1.5 py-1.5" rowSpan={2}>
                Наименование работ и затрат
              </th>
              <th className="border border-slate-200 px-1.5 py-1.5" rowSpan={2}>
                Единица измерения
              </th>
              <th className="border border-slate-200 px-1.5 py-1.5" colSpan={3}>
                Количество
              </th>
              <th className="border border-slate-200 px-1.5 py-1.5" colSpan={3}>
                Сметная стоимость в базисном уровне цен (в текущем уровне цен (гр. 8) для ресурсов, отсутствующих в ФРСН), руб.
              </th>
              <th className="border border-slate-200 px-1.5 py-1.5" rowSpan={2}>
                Индексы
              </th>
              <th className="border border-slate-200 px-1.5 py-1.5" rowSpan={2}>
                Сметная стоимость в текущем уровне цен, руб.
              </th>
            </tr>
            <tr className="bg-slate-50 text-center text-[11px] text-slate-500">
              <th className="border border-slate-200 px-1.5 py-1.5">на единицу</th>
              <th className="border border-slate-200 px-1.5 py-1.5">коэффициенты</th>
              <th className="border border-slate-200 px-1.5 py-1.5">всего с учетом коэффициентов</th>
              <th className="border border-slate-200 px-1.5 py-1.5">на единицу</th>
              <th className="border border-slate-200 px-1.5 py-1.5">коэффициенты</th>
              <th className="border border-slate-200 px-1.5 py-1.5">всего</th>
            </tr>
            <tr className="bg-slate-50 text-center text-[11px] text-slate-400">
              {Array.from({ length: 12 }, (_, i) => (
                <th key={i} className="border border-slate-200 px-1.5 py-0.5 font-medium">
                  {i + 1}
                </th>
              ))}
            </tr>
          </thead>
          {sections.length > 0 ? (
            sections.map((sec) => (
              <tbody key={sec.num}>
                <tr>
                  <td className={RIM_TDL + " bg-slate-100 font-bold"} colSpan={12}>
                    Раздел {sec.num}. {sec.name ?? ""}
                  </td>
                </tr>
                {(sec.items ?? []).map((it, i) =>
                  it.is_work ? <BimItemRows key={i} item={it} /> : <BimMatItemRow key={i} item={it} />
                )}
                <BimSectionEndRows section={sec} />
              </tbody>
            ))
          ) : (
            <tbody>
              {((doc.items ?? []) as BimItem[]).map((it, i) =>
                it.is_work ? <BimItemRows key={i} item={it} /> : <BimMatItemRow key={i} item={it} />
              )}
            </tbody>
          )}
          <BimCommonTotals doc={doc} />
        </table>
      </div>

      {/* Подписи */}
      {(doc.compose_fio || doc.verify_fio) && (
        <div className="mt-6 grid gap-x-8 gap-2 text-sm md:grid-cols-2">
          <div>
            <div className="flex gap-2">
              <span className="shrink-0 text-slate-500">Составил</span>
              <span className="flex-1 border-b border-slate-300 pb-0.5 text-center">{doc.compose_fio || ""}</span>
            </div>
            <div className="text-xs italic text-slate-400">[должность, подпись (инициалы, фамилия)]</div>
          </div>
          <div>
            <div className="flex gap-2">
              <span className="shrink-0 text-slate-500">Проверил</span>
              <span className="flex-1 border-b border-slate-300 pb-0.5 text-center">{doc.verify_fio || ""}</span>
            </div>
            <div className="text-xs italic text-slate-400">[должность, подпись (инициалы, фамилия)]</div>
          </div>
        </div>
      )}
    </div>
  );
}

/* ============ Вид локального сметного расчета РИМ (выходная форма по шаблону LocalEstimateResourceIndexMethod-3_01) ============ */

/** Деньги в рублях с двумя знаками; ноль — пусто (как в бумажной форме). */
function rimMoney(v: number | undefined): string {
  if (!v) return "";
  return v.toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

/** Сумма в тыс. руб. (как в шапке формы: значение / 1000). */
function rimThousand(v: number | undefined): string {
  if (!v) return "";
  return (v / 1000).toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

/** Число (количество, коэффициент, индекс) без лишних нулей, с запятой-разделителем. */
function rimNum(v: number | string | undefined): string {
  if (v === undefined || v === null || v === "") return "";
  if (typeof v === "number") {
    if (!v) return "";
    return String(Number(v.toFixed(7))).replace(".", ",");
  }
  return v;
}

const RIM_TD = "border border-slate-200 px-1.5 py-1 text-right align-top text-xs tabular-nums text-slate-900";
const RIM_TDL = "border border-slate-200 px-1.5 py-1 text-left align-top text-xs text-slate-900";
const RIM_TDC = "border border-slate-200 px-1.5 py-1 text-center align-top text-xs text-slate-900";

/** Строка шапки формы: подпись слева, значение с подчёркиванием справа. */
function RimHeadRow({ label, value }: { label: string; value?: string | null }) {
  if (!value) return null;
  return (
    <div className="mt-2 grid grid-cols-[minmax(240px,34%)_1fr] gap-2 text-sm">
      <div className="text-slate-500">{label}</div>
      <div className="border-b border-slate-300 pb-0.5 text-slate-900">{value}</div>
    </div>
  );
}

/** Ненулевые значения с подписью (по аналогии с <SummaryElement>). */
function RimVal({ v }: { v?: number }) {
  return <>{rimMoney(v)}</>;
}

/** Ресурс позиции: рабочий / машина / материал (графы 1–12 ресурсной строки). */
function RimResourceRow({ res, num }: { res: RimResource; num?: string }) {
  return (
    <>
      <tr>
        <td className={RIM_TDC}>{num ?? res.num ?? ""}</td>
        <td className={RIM_TD}>{res.code}</td>
        <td className={RIM_TDL}>{res.name}</td>
        <td className={RIM_TDC}>{res.unit}</td>
        <td className={RIM_TD}>{rimNum(res.qty_per_unit)}</td>
        <td className={RIM_TD}>{rimNum(res.coeff_qty)}</td>
        <td className={RIM_TD}>{rimNum(res.qty)}</td>
        <td className={RIM_TD}>{rimNum(res.price_base_unit)}</td>
        <td className={RIM_TD}>{rimNum(res.index)}</td>
        <td className={RIM_TD}>{rimNum(res.price_cur_unit)}</td>
        <td className={RIM_TD}>{rimNum(res.coeff_price)}</td>
        <td className={RIM_TD}>{rimMoney(res.total_cur)}</td>
      </tr>
      {res.machinist && (
        <tr>
          <td className={RIM_TDC} />
          <td className={RIM_TD}>{res.machinist.code}</td>
          <td className={RIM_TDL}>
            ОТм (ЗТм) Средний разряд машинистов {res.machinist.grade}
          </td>
          <td className={RIM_TDC}>{res.machinist.unit}</td>
          <td className={RIM_TD}>{rimNum(res.machinist.qty_per_unit)}</td>
          <td className={RIM_TD}>{rimNum(res.machinist.coeff_qty)}</td>
          <td className={RIM_TD}>{rimNum(res.machinist.qty)}</td>
          <td className={RIM_TD}>{rimNum(res.machinist.price_base_unit)}</td>
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimNum(res.machinist.price_cur_unit)}</td>
          <td className={RIM_TD}>{rimNum(res.machinist.coeff_price)}</td>
          <td className={RIM_TD}>{rimMoney(res.machinist.total_cur)}</td>
        </tr>
      )}
    </>
  );
}

/** Строка НР / СП позиции: обоснование, норма %, коэффициент, итог. */
function RimNrSpRow({ kind, info }: { kind: "НР" | "СП"; info?: RimItem["nr"] }) {
  if (!info) return null;
  return (
    <tr>
      <td className={RIM_TDC} />
      <td className={RIM_TDL}>
        {info.code}
        {info.coeff_reasons ? `_${info.coeff_reasons}` : ""}
      </td>
      <td className={RIM_TDL}>
        {kind} <i>({info.name})</i>
      </td>
      <td className={RIM_TDC}>%</td>
      <td className={RIM_TD}>{rimNum(info.base_rate)}</td>
      <td className={RIM_TD}>{rimNum(info.final_coef)}</td>
      <td className={RIM_TD}>{rimNum(info.rate)}</td>
      <td className={RIM_TD} />
      <td className={RIM_TD} />
      <td className={RIM_TD} />
      <td className={RIM_TD} />
      <td className={RIM_TD}>{rimMoney(info.value_cur)}</td>
    </tr>
  );
}

/** Все строки одной позиции ЛСР РИМ (расценка + ресурсы + НР/СП + итог). */
function RimItemRows({ item }: { item: RimItem }) {
  const resList = item.resources ?? [];
  const workers = resList.filter((r) => r.res_type === "Worker" && !r.is_unaccounted);
  const machines = resList.filter((r) => r.res_type === "Machine" && !r.is_unaccounted);
  const materials = resList.filter((r) => r.res_type === "Material" && !r.is_unaccounted);
  const replaced = resList.filter((r) => r.is_refined_override);

  const formulaCoef = item.qty_formula
    ? String(item.qty_formula).includes("*")
      ? rimNum(String(item.qty_formula).split("*")[1] || "0")
      : ""
    : "";

  return (
    <>
      {/* Расценка (графы 1–7) */}
      <tr className="bg-slate-50/60">
        <td className={RIM_TDC}>{item.num}</td>
        <td className={RIM_TDL + " font-mono"}>{item.code}</td>
        <td className={RIM_TDL + " font-semibold"}>{item.name}</td>
        <td className={RIM_TDC}>{item.unit}</td>
        <td className={RIM_TD}>{rimNum(item.qty_unit ?? item.qty)}</td>
        <td className={RIM_TD}>{formulaCoef}</td>
        <td className={RIM_TD}>{rimNum(item.qty)}</td>
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
      </tr>

      {/* Применённые коэффициенты */}
      {(item.coef_rows ?? []).map((c, i) => (
        <tr key={`coef-${i}`}>
          <td className={RIM_TDC} />
          <td className={RIM_TDL}>{c.reason}</td>
          <td className={RIM_TDL}>
            {c.name}
            {item.qty_formula && (
              <span className="text-slate-500"> Кол-во ={item.qty_formula}</span>
            )}
            {c.values.length > 0 && (
              <span className="text-slate-500">
                {" "}
                {c.values.map((v) => `${v.target}=${rimNum(v.value)}; `).join("")}
              </span>
            )}
          </td>
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
        </tr>
      ))}

      {/* Результирующие коэффициенты */}
      {(item.final_coef_formulas ?? []).length > 0 && (
        <>
          <tr>
            <td className={RIM_TDC} />
            <td className={RIM_TDC} />
            <td className={RIM_TDL}>Результирующие коэффициенты:</td>
            <td className={RIM_TD} />
            <td className={RIM_TD} />
            <td className={RIM_TD} />
            <td className={RIM_TD} />
            <td className={RIM_TD} />
            <td className={RIM_TD} />
            <td className={RIM_TD} />
            <td className={RIM_TD} />
            <td className={RIM_TD} />
          </tr>
          <tr>
            <td className={RIM_TDC} />
            <td className={RIM_TDC} />
            <td className={RIM_TDL}>
              {(item.final_coef_formulas ?? []).map((f, i) => (
                <div key={i}>{f}</div>
              ))}
            </td>
            <td className={RIM_TD} />
            <td className={RIM_TD} />
            <td className={RIM_TD} />
            <td className={RIM_TD} />
            <td className={RIM_TD} />
            <td className={RIM_TD} />
            <td className={RIM_TD} />
            <td className={RIM_TD} />
            <td className={RIM_TD} />
          </tr>
        </>
      )}

      {/* ОТ — оплата труда рабочих */}
      {!!item.ot_cur && (
        <tr>
          <td className={RIM_TDC} />
          <td className={RIM_TDC}>1</td>
          <td className={RIM_TDL}>ОТ</td>
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimNum(item.zt)}</td>
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD + " font-semibold"}>{rimMoney(item.ot_cur)}</td>
        </tr>
      )}
      {workers.map((r, i) => (
        <RimResourceRow key={`w-${i}`} res={r} />
      ))}

      {/* ЭМ — эксплуатация машин и механизмов */}
      {!!item.em_cur && (
        <tr>
          <td className={RIM_TDC} />
          <td className={RIM_TDC}>2</td>
          <td className={RIM_TDL}>ЭМ</td>
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD + " font-semibold"}>{rimMoney(item.em_cur)}</td>
        </tr>
      )}
      {machines.map((r, i) => (
        <RimResourceRow key={`m-${i}`} res={r} />
      ))}

      {/* ОТм — оплата труда машинистов */}
      {!!item.otm_cur && (
        <tr>
          <td className={RIM_TDC} />
          <td className={RIM_TDC} />
          <td className={RIM_TDL}>в т.ч. ОТм</td>
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimNum(item.ztm)}</td>
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimMoney(item.otm_cur)}</td>
        </tr>
      )}

      {/* М — материальные ресурсы */}
      {!!item.mat_cur && (
        <tr>
          <td className={RIM_TDC} />
          <td className={RIM_TDC}>4</td>
          <td className={RIM_TDL}>М</td>
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD + " font-semibold"}>{rimMoney(item.mat_cur)}</td>
        </tr>
      )}
      {materials.map((r, i) => (
        <RimResourceRow key={`mat-${i}`} res={r} />
      ))}

      {/* Замененные ресурсы (Item/Resources с привязкой) */}
      {replaced.map((r, i) => (
        <RimResourceRow key={`rep-${i}`} res={r} num={`${item.num}.${r.num ?? i + 1}`} />
      ))}

      {/* ЗТ / ЗТм — нормативные затраты труда */}
      {!!item.unit_zt && (
        <tr>
          <td className={RIM_TDC} />
          <td className={RIM_TDC} />
          <td className={RIM_TDL}>ЗТ</td>
          <td className={RIM_TDC}>чел.-ч</td>
          <td className={RIM_TD}>{rimNum(item.unit_zt)}</td>
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimNum(item.zt)}</td>
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
        </tr>
      )}
      {!!item.unit_ztm && (
        <tr>
          <td className={RIM_TDC} />
          <td className={RIM_TDC} />
          <td className={RIM_TDL}>ЗТм</td>
          <td className={RIM_TDC}>чел.-ч</td>
          <td className={RIM_TD}>{rimNum(item.unit_ztm)}</td>
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimNum(item.ztm)}</td>
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
        </tr>
      )}

      {/* Итого прямые затраты */}
      <tr>
        <td className={RIM_TDC} />
        <td className={RIM_TDC} />
        <td className={RIM_TDL + " border-t border-slate-300 font-medium"}>Итого прямые затраты</td>
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD + " border-t border-slate-300 font-medium"}>
          <RimVal v={item.direct_cur} />
        </td>
      </tr>

      {/* Отдельные ресурсы позиции — перевозка */}
      {!!item.transport_cur && (
        <tr>
          <td className={RIM_TDC}>{item.num}</td>
          <td className={RIM_TD}>{item.code}</td>
          <td className={RIM_TDL}>перевозка</td>
          <td className={RIM_TDC} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimMoney(item.transport_cur)}</td>
        </tr>
      )}

      {/* ФОТ */}
      {!!item.fot_cur && (
        <tr>
          <td className={RIM_TDC} />
          <td className={RIM_TDC} />
          <td className={RIM_TDL}>ФОТ</td>
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimMoney(item.fot_cur)}</td>
        </tr>
      )}

      {/* НР и СП */}
      <RimNrSpRow kind="НР" info={item.nr} />
      <RimNrSpRow kind="СП" info={item.sp} />

      {/* Всего по позиции */}
      <tr className="bg-slate-50/60">
        <td className={RIM_TDC} />
        <td className={RIM_TDC} />
        <td className={RIM_TDL + " font-bold"}>Всего по позиции</td>
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD} />
        <td className={RIM_TD + " font-bold"}>{rimMoney(item.total_cur)}</td>
      </tr>
    </>
  );
}

/** Отдельная ресурсная позиция (материал / оборудование / перевозка вне расценки). */
function RimExtItemRow({ item }: { item: RimItem }) {
  return (
    <>
      <tr>
        <td className={RIM_TDC}>{item.num}</td>
        <td className={RIM_TDL}>{item.code}</td>
        <td className={RIM_TDL}>{item.name}</td>
        <td className={RIM_TDC}>{item.unit}</td>
        <td className={RIM_TD}>{rimNum(item.qty_per_unit)}</td>
        <td className={RIM_TD}>{rimNum(item.coeff_qty)}</td>
        <td className={RIM_TD}>{rimNum(item.qty)}</td>
        <td className={RIM_TD}>{rimNum(item.price_base_unit)}</td>
        <td className={RIM_TD}>{rimNum(item.index)}</td>
        <td className={RIM_TD}>{rimNum(item.price_cur_unit)}</td>
        <td className={RIM_TD}>{rimNum(item.coeff_price)}</td>
        <td className={RIM_TD}>{rimMoney(item.total_cur)}</td>
      </tr>
      {!!item.transport_cur && (
        <tr>
          <td className={RIM_TDC}>{item.num}</td>
          <td className={RIM_TDL}>{item.code}</td>
          <td className={RIM_TDL}>перевозка</td>
          <td className={RIM_TDC} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD} />
          <td className={RIM_TD}>{rimMoney(item.transport_cur)}</td>
        </tr>
      )}
    </>
  );
}

/** Итоговая строка концевика раздела / итогов по смете: метрика слева, сумма в графе 12. */
function RimTotalRow({
  label,
  value,
  bold = false,
  italic = false,
  indent = 0,
}: {
  label: string;
  value?: number;
  bold?: boolean;
  italic?: boolean;
  indent?: number;
}) {
  return (
    <tr>
      <td className={RIM_TDC} colSpan={2} />
      <td
        className={
          RIM_TDL +
          (bold ? " font-bold" : "") +
          (italic ? " italic" : "") +
          (indent === 1 ? " pl-5" : indent === 2 ? " pl-9" : "")
        }
      >
        {label}
      </td>
      <td className={RIM_TD} colSpan={8} />
      <td className={RIM_TD + (bold ? " font-bold" : "")}>{rimMoney(value)}</td>
    </tr>
  );
}

/** Расшифровка по элементам затрат (прямые затраты, ОТ, ЭМ, ОТм, МР, перевозка, ФОТ, НР, СП). */
function RimBreakdownRows({ block, transportIncl }: { block?: RimPriceBlock; transportIncl?: boolean }) {
  if (!block) return null;
  return (
    <>
      <RimTotalRow label="Всего прямые затраты" value={block.direct} indent={0} />
      <RimTotalRow label="в том числе" italic indent={0} />
      <RimTotalRow label="оплата труда (ОТ)" value={block.ot} indent={1} />
      <RimTotalRow label="эксплуатация машин и механизмов" value={block.em} indent={1} />
      <RimTotalRow label="оплата труда машинистов (ОТм)" value={block.otm} indent={1} />
      <RimTotalRow label="материальные ресурсы" value={block.mat} indent={1} />
      {!!block.mat_transport && (
        <>
          <RimTotalRow label="в том числе" italic indent={2} />
          <RimTotalRow
            label="материальные ресурсы без учета дополнительной перевозки"
            value={block.mat_price}
            indent={2}
          />
          <RimTotalRow label="дополнительная перевозка материальных ресурсов" value={block.mat_transport} indent={2} />
        </>
      )}
      {transportIncl && <RimTotalRow label="перевозка" value={block.transport} indent={1} />}
      <RimTotalRow label="Всего ФОТ (справочно)" value={block.fot} indent={0} />
      <RimTotalRow label="Всего накладные расходы" value={block.nr} indent={0} />
      <RimTotalRow label="Всего сметная прибыль" value={block.sp} indent={0} />
    </>
  );
}

/** Концевик раздела (SectionPrice). */
function RimSectionEndRows({ section }: { section: RimSection }) {
  const p = section.rim_price;
  if (!p) return null;
  return (
    <>
      <RimTotalRow label={`Всего прямые затраты по разделу ${section.num}. ${section.name ?? ""}`} value={p.direct} />
      <RimTotalRow label="в том числе" italic />
      <RimTotalRow label="оплата труда (ОТ)" value={p.ot} indent={1} />
      <RimTotalRow label="эксплуатация машин и механизмов" value={p.em} indent={1} />
      <RimTotalRow label="оплата труда машинистов (ОТм)" value={p.otm} indent={1} />
      <RimTotalRow label="материальные ресурсы" value={p.mat} indent={1} />
      <RimTotalRow label="перевозка" value={p.transport} indent={1} />
      <RimTotalRow label="Итого ФОТ" value={p.fot} />
      <RimTotalRow label="Итого накладные расходы" value={p.nr} />
      <RimTotalRow label="Итого сметная прибыль" value={p.sp} />
      <RimTotalRow label="Итого оборудование" value={p.equip_total} />
      <RimTotalRow label="Итого прочие затраты" value={p.other_total} />
      <RimTotalRow label={`Итого по разделу ${section.num}. ${section.name ?? ""}`} value={p.total} bold />
      <RimTotalRow label="Справочно" bold />
      <RimTotalRow label="материальные ресурсы, отсутствующие в ФРСН" value={p.mat_external} indent={1} />
      <RimTotalRow label="оборудование, отсутствующее в ФРСН" value={p.equip_external} indent={1} />
      <RimTotalRow label="затраты труда рабочих" value={p.zt} indent={1} />
      <RimTotalRow label="затраты труда машинистов" value={p.ztm} indent={1} />
    </>
  );
}

/** Шапка выходной формы ЛСР РИМ. */
function RimHeader({ doc, rim }: { doc: PackageDocument; rim: RimData }) {
  const legalNames = [
    rim.legal_main?.name,
    rim.legal_metodology?.name,
    rim.legal_overheads?.name,
    rim.legal_profits?.name,
  ]
    .filter(Boolean)
    .join(" ");
  const legalOrders = [
    rim.legal_main?.orders,
    rim.legal_metodology?.orders,
    rim.legal_overheads?.orders,
    rim.legal_profits?.orders,
  ]
    .filter(Boolean)
    .join("; ");
  const idxDate = rim.legal_indexes?.reg_date;
  const exportDt = rim.export_datetime
    ? `${rim.export_datetime.slice(8, 10)}.${rim.export_datetime.slice(5, 7)}.${rim.export_datetime.slice(0, 4)} ${rim.export_datetime.slice(11, 16)}`
    : "";
  const price = rim.price ?? {};

  return (
    <div className="mb-5">
      <RimHeadRow label="Дата и время выгрузки файла из сметного программного комплекса" value={exportDt} />
      <RimHeadRow label="Наименование программного продукта" value={rim.soft} />
      <RimHeadRow label="Наименование редакции сметных нормативов" value={legalNames} />
      <RimHeadRow
        label="Реквизиты приказа Минстроя России об утверждении дополнений и изменений к сметным нормативам"
        value={legalOrders}
      />
      <RimHeadRow
        label="Реквизиты письма Минстроя России об индексах изменения сметной стоимости строительства, включаемые в федеральный реестр сметных нормативов и размещаемые в ФГИС ценообразования в строительстве"
        value={[rim.legal_indexes?.name, rim.legal_indexes?.orders].filter(Boolean).join("; ")}
      />
      <RimHeadRow
        label="Реквизиты нормативного правового акта об утверждении оплаты труда"
        value={rim.salary}
      />
      <RimHeadRow
        label="Обоснование принятых текущих цен на строительные ресурсы"
        value={idxDate ? `ФГИС ЦС ${idxDate}` : ""}
      />
      <RimHeadRow label="Наименование субъекта Российской Федерации" value={rim.region} />
      <RimHeadRow label="Наименование зоны субъекта Российской Федерации" value={rim.subregion} />

      <div className="mt-4 text-center text-base font-semibold text-slate-900">{doc.construction_name || doc.name}</div>
      <div className="text-center text-xs italic text-slate-400">(наименование стройки)</div>
      <div className="mt-2 text-center text-sm text-slate-900">{doc.object_name || rim.estimate_name}</div>
      <div className="text-center text-xs italic text-slate-400">(наименование объекта капитального строительства)</div>

      <h3 className="mt-4 text-center text-lg font-bold text-slate-900">
        ЛОКАЛЬНЫЙ СМЕТНЫЙ РАСЧЕТ (СМЕТА) №{rim.estimate_num || doc.short_num}
      </h3>
      <div className="text-center text-sm text-slate-900">{rim.estimate_name}</div>
      <div className="text-center text-xs italic text-slate-400">(наименование работ и затрат)</div>

      <div className="mt-4 grid gap-x-8 gap-y-1 text-sm md:grid-cols-2">
        <div className="flex gap-2">
          <span className="shrink-0 text-slate-500">Составлен</span>
          <span className="flex-1 border-b border-slate-300 pb-0.5 text-center font-medium">ресурсно-индексным</span>
          <span className="shrink-0 text-slate-500">методом</span>
        </div>
        <div />
        <div className="flex gap-2">
          <span className="shrink-0 text-slate-500">Основание</span>
          <span className="flex-1 border-b border-slate-300 pb-0.5 text-slate-900">{rim.reason || "—"}</span>
        </div>
        <div className="text-xs italic text-slate-400">(техническая документация)</div>
      </div>

      <div className="mt-4 grid gap-x-8 text-sm md:grid-cols-2">
        <div>
          <div className="flex gap-2">
            <span className="shrink-0 font-semibold">Составлен в уровне цен</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">
              {rim.price_level_cur}
              {rim.price_level_base && rim.price_level_cur ? ` (${rim.price_level_base})` : rim.price_level_base}
            </span>
          </div>
          <div className="mt-3 flex gap-2">
            <span className="shrink-0 font-semibold">Сметная стоимость</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">{rimThousand(price.total)}</span>
            <span className="shrink-0 text-slate-500">тыс. руб.</span>
          </div>
          <div className="mt-1 pl-4 italic text-slate-500">в том числе:</div>
          <div className="mt-1 flex gap-2">
            <span className="shrink-0 font-semibold">строительных работ</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">
              {rimThousand(price.building?.total ?? price.building_total)}
            </span>
            <span className="shrink-0 text-slate-500">тыс. руб.</span>
          </div>
          <div className="mt-1 flex gap-2">
            <span className="shrink-0 font-semibold">монтажных работ</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">
              {rimThousand(price.mounting?.total ?? price.mounting_total)}
            </span>
            <span className="shrink-0 text-slate-500">тыс. руб.</span>
          </div>
          <div className="mt-1 flex gap-2">
            <span className="shrink-0 font-semibold">оборудования</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">
              {rimThousand(price.equipment?.total ?? price.equip_total)}
            </span>
            <span className="shrink-0 text-slate-500">тыс. руб.</span>
          </div>
          <div className="mt-1 flex gap-2">
            <span className="shrink-0 font-semibold">прочих затрат</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">
              {rimThousand(price.other_total)}
            </span>
            <span className="shrink-0 text-slate-500">тыс. руб.</span>
          </div>
        </div>
        <div>
          <div className="flex gap-2">
            <span className="shrink-0 text-slate-500">Средства на оплату труда рабочих</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">
              {rimThousand(price.ot)} тыс. руб.
            </span>
          </div>
          <div className="mt-1 flex gap-2">
            <span className="shrink-0 text-slate-500">Средства на оплату труда машинистов</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">
              {rimThousand(price.otm)} тыс. руб.
            </span>
          </div>
          <div className="mt-1 flex gap-2">
            <span className="shrink-0 text-slate-500">Нормативные затраты труда рабочих</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">{rimNum(price.zt)} чел.-ч.</span>
          </div>
          <div className="mt-1 flex gap-2">
            <span className="shrink-0 text-slate-500">Нормативные затраты труда машинистов</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-right">{rimNum(price.ztm)} чел.-ч.</span>
          </div>
        </div>
      </div>
    </div>
  );
}

/** Итоги по смете (EstimatePrice → «ИТОГИ ПО СМЕТЕ»). */
function RimCommonTotals({ rim }: { rim: RimData }) {
  const p = rim.price ?? {};
  const comm = rim.commissioning ?? {};

  return (
    <tbody>
      <tr className="bg-slate-50">
        <td className={RIM_TDL + " font-bold"} colSpan={12}>
          ИТОГИ ПО СМЕТЕ
        </td>
      </tr>

      {!!(p.building?.total ?? p.building_total) && (
        <>
          <RimTotalRow label="ВСЕГО строительные работы" value={p.building?.total ?? p.building_total} bold />
          <RimTotalRow label="в том числе" italic />
          <RimBreakdownRows block={p.building} transportIncl />
        </>
      )}

      {!!(p.mounting?.total ?? p.mounting_total) && (
        <>
          <RimTotalRow label="ВСЕГО монтажные работы" value={p.mounting?.total ?? p.mounting_total} bold />
          <RimTotalRow label="в том числе" italic />
          <RimBreakdownRows block={p.mounting} transportIncl />
        </>
      )}

      {!!(p.equipment?.total ?? p.equip_total) && (
        <RimTotalRow label="ВСЕГО оборудование" value={p.equipment?.total ?? p.equip_total} bold />
      )}

      {!!p.other_total && (
        <>
          <RimTotalRow label="ВСЕГО прочие затраты" value={p.other_total} bold />
          <RimTotalRow label="в том числе" italic />
          <RimTotalRow label="прочие затраты" value={p.other} indent={0} />
          <RimTotalRow label="прочие работы" value={p.other_works?.total} indent={0} />
          <RimBreakdownRows block={p.other_works} transportIncl />
        </>
      )}

      <RimTotalRow label="ВСЕГО по смете" value={p.total} bold />
      <RimBreakdownRows block={p.summary} transportIncl />

      {!!(p.equipment?.total ?? p.equip_total) && (
        <>
          <RimTotalRow label="Всего оборудование" value={p.equipment?.total ?? p.equip_total} />
          <RimTotalRow label="в том числе" italic />
          <RimTotalRow label="оборудование без учета дополнительной перевозки" value={p.equipment?.price ?? p.equip_price} indent={1} />
          <RimTotalRow label="дополнительная перевозка оборудования" value={p.equipment?.transport ?? p.equip_transport} indent={1} />
        </>
      )}

      <RimTotalRow label="Всего прочие затраты" value={p.other_total} />

      <RimTotalRow label="Справочно" bold italic />
      <RimTotalRow label="материальные ресурсы, отсутствующие в ФРСН" value={p.summary?.mat_external ?? p.mat_external} indent={1} />
      <RimTotalRow label="оборудование, отсутствующее в ФРСН" value={p.equipment?.external ?? p.equip_external} indent={1} />
      <RimTotalRow label="затраты труда рабочих" value={p.summary?.zt ?? p.zt} indent={1} />
      <RimTotalRow label="затраты труда машинистов" value={p.summary?.ztm ?? p.ztm} indent={1} />

      {!!comm.idle?.total && (
        <>
          <RimTotalRow label="ПНР «вхолостую»" value={comm.idle.total} bold />
          <RimTotalRow label="в том числе" italic />
          {comm.idle.items.map((it, i) => (
            <RimTotalRow key={`idle-${i}`} label={`${it.code} ${it.name}, ${it.qty} %`} value={it.price} indent={1} />
          ))}
        </>
      )}
      {!!comm.underload?.total && (
        <>
          <RimTotalRow label="ПНР «под нагрузкой»" value={comm.underload.total} bold />
          <RimTotalRow label="в том числе" italic />
          {comm.underload.items.map((it, i) => (
            <RimTotalRow key={`ul-${i}`} label={`${it.code} ${it.name}, ${it.qty} %`} value={it.price} indent={1} />
          ))}
        </>
      )}
    </tbody>
  );
}

/** Полная выходная форма ЛСР РИМ: шапка, 12-графная таблица, итоги, подписи. */
function LsrRimView({ doc }: { doc: PackageDocument }) {
  const rim = doc.rim;
  if (!rim) return null;
  const sections = (doc.sections ?? []) as RimSection[];

  return (
    <div className="mt-2">
      <RimHeader doc={doc} rim={rim} />

      <div className="overflow-x-auto">
        <table className="w-full min-w-[980px] border-collapse text-xs">
          <thead>
            <tr className="bg-slate-50 text-center text-[11px] uppercase tracking-wide text-slate-500">
              <th className="border border-slate-200 px-1.5 py-1.5" rowSpan={2}>
                № п.п.
              </th>
              <th className="border border-slate-200 px-1.5 py-1.5" rowSpan={2}>
                Обоснование
              </th>
              <th className="border border-slate-200 px-1.5 py-1.5" rowSpan={2}>
                Наименование работ и затрат
              </th>
              <th className="border border-slate-200 px-1.5 py-1.5" rowSpan={2}>
                Ед. изм.
              </th>
              <th className="border border-slate-200 px-1.5 py-1.5" colSpan={3}>
                Количество
              </th>
              <th className="border border-slate-200 px-1.5 py-1.5" colSpan={5}>
                Сметная стоимость, руб.
              </th>
            </tr>
            <tr className="bg-slate-50 text-center text-[11px] text-slate-500">
              <th className="border border-slate-200 px-1.5 py-1.5">на ед.</th>
              <th className="border border-slate-200 px-1.5 py-1.5">коэф.</th>
              <th className="border border-slate-200 px-1.5 py-1.5">всего</th>
              <th className="border border-slate-200 px-1.5 py-1.5">базис</th>
              <th className="border border-slate-200 px-1.5 py-1.5">индекс</th>
              <th className="border border-slate-200 px-1.5 py-1.5">текущ.</th>
              <th className="border border-slate-200 px-1.5 py-1.5">коэф.</th>
              <th className="border border-slate-200 px-1.5 py-1.5">всего тек.</th>
            </tr>
            <tr className="bg-slate-50 text-center text-[11px] text-slate-400">
              {Array.from({ length: 12 }, (_, i) => (
                <th key={i} className="border border-slate-200 px-1.5 py-0.5 font-medium">
                  {i + 1}
                </th>
              ))}
            </tr>
          </thead>
          {sections.length > 0 ? (
            sections.map((sec) => (
              <tbody key={sec.num}>
                <tr>
                  <td className={RIM_TDL + " bg-slate-100 font-bold"} colSpan={12}>
                    Раздел: {sec.num} {sec.name}
                  </td>
                </tr>
                {(sec.items ?? []).map((it, i) =>
                  it.is_work ? <RimItemRows key={i} item={it} /> : <RimExtItemRow key={i} item={it} />
                )}
                <RimSectionEndRows section={sec} />
              </tbody>
            ))
          ) : (
            <tbody>
              {((doc.items ?? []) as RimItem[]).map((it, i) =>
                it.is_work ? <RimItemRows key={i} item={it} /> : <RimExtItemRow key={i} item={it} />
              )}
            </tbody>
          )}
          <RimCommonTotals rim={rim} />
        </table>
      </div>

      {/* Подписи */}
      <div className="mt-6 grid gap-x-8 gap-2 text-sm md:grid-cols-2">
        <div>
          <div className="flex gap-2">
            <span className="shrink-0 text-slate-500">Составил</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-center">{rim.compose_fio || ""}</span>
          </div>
          <div className="text-xs italic text-slate-400">[должность, подпись (инициалы, фамилия)]</div>
        </div>
        <div>
          <div className="flex gap-2">
            <span className="shrink-0 text-slate-500">Проверил</span>
            <span className="flex-1 border-b border-slate-300 pb-0.5 text-center">{rim.verify_fio || ""}</span>
          </div>
          <div className="text-xs italic text-slate-400">[должность, подпись (инициалы, фамилия)]</div>
        </div>
      </div>
    </div>
  );
}

/* ============ Вид локального сметного расчета РИМ (выходная форма по шаблону LocalEstimateResourceIndexMethod-3_01) ============ */



/** Шапка выходной формы ЛСР РИМ. */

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
