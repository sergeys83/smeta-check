/**
 * API-клиент для нового бэкенда СметаЭксперт v2.0.
 *
 * Все маршруты бэкенда живут под /api/checks и проксируются на FastAPI
 * через next.config.ts rewrites, поэтому используем относительные пути.
 */

// ---- Типы ответов бэкенда (соответствуют app/validators/engine.py) ----

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";


export interface AuditRule {
  code: string;
  name: string;
  stage: string;
  group: string;
}

export interface AuditIssue {
  rule_code: string;
  stage: string;
  group: string;
  filename: string;
  doc_type: string; // ЛСР | ОСР | ССРСС | КА | ВОР | ""
  smeta_num: string;
  position: string;
  check_name: string;
  description: string;
  expected: string;
  actual: string;
  severity: "Ошибка" | "Замечание" | "Уведомление";
}

export interface DocCosts {
  total?: number;
  building?: number;
  mounting?: number;
  equipment?: number;
  other?: number;
  idle_total?: number;
  has_idle?: boolean;
}

export interface DocItem {
  num?: string;
  code?: string;
  name?: string;
  unit?: string;
  qty?: number;
  total_base?: number;
  total_cur?: number;
  total?: number;
  is_work?: boolean;
  is_sub_resource?: boolean;
  vor_links?: { file: string; pos: string }[];
  has_unlinked_refined?: boolean;
  reason?: string;
  short_num?: string;
  est_type?: string;
  link_file?: string;
  type?: string;
  res_type?: string;
  offers_count?: number;
  has_client_letter?: boolean;
}

export interface PackageDocument {
  doc_type: "ЛСР" | "ОСР" | "ССРСС" | "ВОР" | "КА" | "ПЗ сметная" | "ПЗ проектная" | string;
  method?: string; // для ЛСР: БИМ | РИМ
  filename: string;
  short_num?: string;
  full_num?: string;
  name?: string;
  reason?: string;
  price_level?: string;
  costs?: DocCosts;
  items?: DocItem[];
  pz?: PzData;
  pzp?: PzpData;
  project_documents?: PzProjectDocument[];
}

/** Проектный документ в составе ПЗ (ProjectDocumentationContent/ProjectDocument). */
export interface PzProjectDocument {
  guid?: string;
  doc_type?: string;
  doc_code?: string;
  doc_name?: string;
  filename?: string;
  total_cost?: number;
}

/** Структурированные данные Пояснительной записки к сметной документации. */
export interface PzData {
  object?: {
    kind?: string;
    name?: string;
    construction_type?: string;
    address?: Record<string, string>;
    functions_note?: string;
    functions_class?: string;
    tei?: { name: string; measure: string; value: string; old_value?: string; unit_cost?: number; main: boolean }[];
    resources?: { name: string; measure: string; value: string }[];
  };
  finance_sources?: { kind: string; level: string; ratio?: number }[];
  legal?: { group: string; name: string; norm_type?: string; num?: string; date?: string; orders?: string; rate?: string; item_number?: string }[];
  coefficients?: { name: string; reason?: string; values: Record<string, string> }[];
  basic_price_level?: string;
  current_price_level?: string;
  calculation_method?: string;
  cost_summary?: Record<string, number>;
  signatures?: { compose?: { name?: string; position?: string }; verify?: { name?: string; position?: string } };
  is_correction?: boolean;
  designer_note?: string[];
  project_documents?: PzProjectDocument[];
}

/** Раздел проектной документации в ПЗ проектной (SectionN). */
export interface PzpSectionData {
  num: string;
  name: string;
  not_developed: boolean;
  groups: { label: string; docs: PzpDocument[] }[];
}

/** Документ в составе раздела ПЗ проектной (tProjectDocument). */
export interface PzpDocument {
  name?: string;
  code?: string;
  files?: string[];
  sign_files?: string[];
  participants?: string[];
}

/** Документ-основание / исходно-разрешительный / изыскания (tDocument). */
export interface PzpRefDocument {
  type?: string;
  name?: string;
  num?: string;
  date?: string;
  author?: string;
  files?: string[];
}

/** Организация / ИП / физлицо в шапке ПЗ проектной. */
export interface PzpParticipant {
  kind?: string;
  name?: string;
  abbreviated?: string;
  ogrn?: string;
  inn?: string;
  kpp?: string;
  email?: string;
  role?: string;
}

/** Структурированные данные ПЗ проектной документации (ExplanatoryNote 01.07). */
export interface PzpData {
  schema_version?: string;
  note_num?: string;
  note_year?: string;
  issue_author?: PzpParticipant;
  participants?: PzpParticipant[];
  signers?: { role: string; fio: string; nopriz?: string; email?: string }[];
  object?: {
    kind?: string;
    name?: string;
    construction_type?: string;
    address?: { region?: string; oktmo_code?: string; oktmo_name?: string; note?: string };
    functions_note?: string;
    functions_class?: string;
    fire_danger?: string;
    responsibility_level?: string;
    people_note?: string;
    renewable_note?: string;
    tei?: { name: string; measure: string; value: string }[];
    resources?: { name: string; measure: string; value: string }[];
  };
  used_norms?: string[];
  decision_docs?: PzpRefDocument[];
  initial_docs?: PzpRefDocument[];
  survey_docs?: PzpRefDocument[];
  sections?: PzpSectionData[];
  designer_notes?: string[];
  assurance?: string;
}

export interface AuditSummary {
  total: number;
  errors: number;
  remarks: number;
  notices: number;
}

export interface AuditResponse {
  documents: PackageDocument[];
  protocol_all: AuditIssue[];
  protocol_by_document: Record<string, AuditIssue[]>;
  summary: AuditSummary;
}

// ---- Проекты ----

export interface Project {
  id: number;
  name: string;
  code?: string | null;
  obj_date?: string | null;
  price_zone?: string | null;
  address?: string | null;
  created_at: string;
  files_count: number;
}

export interface ProjectCreate {
  name?: string;
  code?: string;
  obj_date?: string;
  price_zone?: string;
  address?: string;
}

export interface ProjectFile {
  id: number;
  filename: string;
  size: number;
  uploaded_at: string;
}

export interface ProjectDetails {
  id: number;
  name: string;
  code?: string | null;
  obj_date?: string | null;
  price_zone?: string | null;
  address?: string | null;
  created_at: string;
  files: ProjectFile[];
}

export interface UploadResult {
  saved: number;
  skipped: string[];
  files: ProjectFile[];
}

// ---- Методы ----

async function getJson<T>(url: string, init?: RequestInit): Promise<T> {
  const fullUrl = url.startsWith("http") ? url : `${API_BASE}${url}`;
  const r = await fetch(fullUrl, init);
  if (!r.ok) {
    const err = await r.json().catch(() => ({ detail: r.statusText }));
    throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
  }
  return r.json();
}


export const api = {
  /** GET /api/checks/rules — список доступных правил. */
  listRules: () => getJson<{ rules: AuditRule[] }>("/api/checks/rules"),

  /** Параметры проверки (rules + is_reexamination) в query string. */
  _auditParams: (rules: string[] | null, isReexamination: boolean) => {
    const params = new URLSearchParams();
    params.set("is_reexamination", String(isReexamination));
    if (rules !== null) {
      if (rules.length === 0) {
        params.append("rules", "__none__");
      } else {
        for (const r of rules) params.append("rules", r);
      }
    }
    return params.toString();
  },

  /** POST /api/checks/audit — пакетная проверка, возвращает JSON с протоколом и документами. */
  runAudit: (files: File[], rules: string[] | null, isReexamination: boolean) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    const params = new URLSearchParams();
    params.set("is_reexamination", String(isReexamination));
    if (rules && rules.length > 0) for (const r of rules) params.append("rules", r);
    return getJson<AuditResponse>(`/api/checks/audit?${params.toString()}`, {
      method: "POST",
      body: form,
    });
  },

  /** POST /api/checks/audit-excel — скачивает Protocol_Audit.xlsx с теми же параметрами. */
  downloadExcel: async (files: File[], rules: string[] | null, isReexamination: boolean) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    const params = new URLSearchParams();
    params.set("is_reexamination", String(isReexamination));
    if (rules && rules.length > 0) for (const r of rules) params.append("rules", r);

    const r = await fetch(`${API_BASE}/api/checks/audit-excel?${params.toString()}`, {
      method: "POST",
      body: form,
    });
    if (!r.ok) {
      const err = await r.text().catch(() => r.statusText);
      throw new Error(err || `Ошибка запроса: ${r.status}`);
    }
    const blob = await r.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "Protocol_Audit.xlsx";
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  },

  // ---- Проекты ----

  /** GET /api/projects — список проектов. */
  listProjects: () => getJson<{ projects: Project[] }>("/api/projects"),

  /** POST /api/projects — создать проект с реквизитами (все необязательные). */
  createProject: (data: ProjectCreate) =>
    getJson<Project>("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),

  /** DELETE /api/projects/{id} — удалить проект вместе с файлами. */
  deleteProject: async (id: number) => {
    const r = await fetch(`${API_BASE}/api/projects/${id}`, { method: "DELETE" });
    if (!r.ok) {
      const err = await r.json().catch(() => ({ detail: r.statusText }));
      throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
    }
  },

  /** GET /api/projects/{id} — проект с перечнем файлов. */
  getProject: (id: number | string) => getJson<ProjectDetails>(`/api/projects/${id}`),

  /** POST /api/projects/{id}/files — загрузить файлы группой или папкой. */
  uploadFiles: (id: number | string, files: File[]) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    return getJson<UploadResult>(`/api/projects/${id}/files`, {
      method: "POST",
      body: form,
    });
  },

  /** DELETE /api/projects/{id}/files/{fileId} — удалить файл из проекта. */
  deleteFile: async (projectId: number | string, fileId: number) => {
    const r = await fetch(`${API_BASE}/api/projects/${projectId}/files/${fileId}`, { method: "DELETE" });
    if (!r.ok) {
      const err = await r.json().catch(() => ({ detail: r.statusText }));
      throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
    }
  },

  /** GET /api/projects/{id}/documents — разбор сохранённых файлов (структура документов, без проверок). */
  getProjectDocuments: (id: number | string) =>
    getJson<{ documents: PackageDocument[] }>(`/api/projects/${id}/documents`),

  /** POST /api/projects/{id}/audit — проверка сохранённых файлов проекта. */
  runProjectAudit: (id: number | string, rules: string[] | null, isReexamination: boolean) =>
    getJson<AuditResponse>(`/api/projects/${id}/audit?${api._auditParams(rules, isReexamination)}`, {
      method: "POST",
    }),

  /** POST /api/projects/{id}/audit-excel — проверка проекта + скачивание протокола. */
  downloadProjectExcel: async (id: number | string, rules: string[] | null, isReexamination: boolean) => {
    const r = await fetch(`${API_BASE}/api/projects/${id}/audit-excel?${api._auditParams(rules, isReexamination)}`, {
      method: "POST",
    });
    if (!r.ok) {
      const err = await r.text().catch(() => r.statusText);
      throw new Error(err || `Ошибка запроса: ${r.status}`);
    }
    const blob = await r.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "Protocol_Audit.xlsx";
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  },

  /**
   * POST /api/projects/{id}/protocol-excel — выгрузить Protocol_Audit.xlsx
   * из уже полученного протокола (без повторного запуска проверок).
   * Принимает {protocol_all: AuditIssue[]}.
   */
  downloadProtocolExcel: async (id: number | string, protocolAll: AuditIssue[]) => {
    const r = await fetch(`${API_BASE}/api/projects/${id}/protocol-excel`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ protocol_all: protocolAll }),
    });
    if (!r.ok) {
      const err = await r.text().catch(() => r.statusText);
      throw new Error(err || `Ошибка запроса: ${r.status}`);
    }
    const blob = await r.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "Protocol_Audit.xlsx";
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  },

  // ---- Справочники ----

  /** GET /api/dictionaries/fsnb/lookup — поиск кода расценки/ресурса в ФСНБ-2022/2020. */
  lookupFsnb: (code: string, baseYear: string, prefix?: string, supplement?: string) => {
    const params = new URLSearchParams({
      code,
      base_year: baseYear,
    });
    if (prefix) params.set("prefix", prefix);
    if (supplement) params.set("supplement", supplement);
    return getJson<FsnbLookupResponse>(`/api/dictionaries/fsnb/lookup?${params.toString()}`);
  },

  /** GET /api/dictionaries/price-zones/all — все ценовые зоны плоским списком. */
  listPriceZones: () =>
    getJson<{ total: number; zones: PriceZoneOption[] }>(
      "/api/dictionaries/price-zones/all",
    ),

  /** GET /api/dictionaries/fsnb/2022/supplements/{supplement}/prefixes */
  listFsnbPrefixes: (supplement: string) =>
    getJson<{ supplement: string; prefixes: { code_prefix: string; norms_count: number }[] }>(
      `/api/dictionaries/fsnb/2022/supplements/${encodeURIComponent(supplement)}/prefixes`,
    ),

  /** GET /api/dictionaries/fsnb/2022/supplements/{supplement}/chapters?prefix= */
  listFsnbChapters: (supplement: string, prefix: string) => {
    const params = new URLSearchParams({ prefix });
    return getJson<{
      supplement: string;
      code_prefix: string;
      chapters: { chapter_path: string; norms_count: number }[];
    }>(
      `/api/dictionaries/fsnb/2022/supplements/${encodeURIComponent(supplement)}/chapters?${params.toString()}`,
    );
  },

  /** GET /api/dictionaries/fsnb/2022/supplements/{supplement}/norms */
  listFsnbNorms: (
    supplement: string,
    params: { chapter?: string; chapter_prefix?: string; prefix?: string; page?: number; page_size?: number; search?: string },
  ) => {
    const q = new URLSearchParams();
    if (params.chapter) q.set("chapter", params.chapter);
    if (params.chapter_prefix) q.set("chapter_prefix", params.chapter_prefix);
    if (params.prefix) q.set("prefix", params.prefix);
    if (params.page) q.set("page", String(params.page));
    if (params.page_size) q.set("page_size", String(params.page_size));
    if (params.search) q.set("search", params.search);
    return getJson<FsnbNormsPage>(
      `/api/dictionaries/fsnb/2022/supplements/${encodeURIComponent(supplement)}/norms?${q.toString()}`,
    );
  },

  /** POST /api/dictionaries/fsnb/2022/supplements/{supplement}/upload */
  uploadFsnbXml: async (supplement: string, files: File[]) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    const r = await fetch(
      `${API_BASE}/api/dictionaries/fsnb/2022/supplements/${encodeURIComponent(supplement)}/upload`,
      { method: "POST", body: form },
    );
    if (!r.ok) {
      const err = await r.json().catch(() => ({ detail: r.statusText }));
      throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
    }
    return r.json() as Promise<{ supplement: string; saved: string[]; skipped: string[] }>;
  },

  /** POST /api/dictionaries/fsnb/2022/supplements/{supplement}/index?force= */
  indexFsnbSupplement: (supplement: string, force: boolean = false) => {
    const q = new URLSearchParams({ force: String(force) });
    return getJson<{
      status: string;
      supplement: string;
      stats: Record<string, number>;
    }>(
      `/api/dictionaries/fsnb/2022/supplements/${encodeURIComponent(supplement)}/index?${q.toString()}`,
      { method: "POST" },
    );
  },
  
  /** GET /api/dictionaries/indices/status — статус индексов и сплит-форм ФГИС ЦС. */
  getIndicesStatus: () =>
    getJson<IndicesStatus>("/api/dictionaries/indices/status"),

  /** POST /api/dictionaries/split-forms/upload — загрузка .xlsx/.csv сплит-форм. */
  uploadSplitForms: async (files: File[]) => {
    const saved: { filename: string; records_count: number }[] = [];
    const skipped: string[] = [];
    for (const f of files) {
      const form = new FormData();
      form.append("file", f, f.name);
      const r = await fetch(`${API_BASE}/api/dictionaries/split-forms/upload`, {
        method: "POST",
        body: form,
      });
      if (!r.ok) {
        const err = await r.json().catch(() => ({ detail: r.statusText }));
        skipped.push(err.detail || `${f.name}: ошибка ${r.status}`);
      } else {
        const res = await r.json();
        if (Array.isArray(res.saved)) saved.push(...res.saved);
        if (Array.isArray(res.skipped)) skipped.push(...res.skipped);
      }
    }
    return { saved, skipped };
  },


  /** POST /api/dictionaries/split-forms/index — переиндексировать папку split-forms. */
  indexSplitForms: (force: boolean = true) => {
    const q = new URLSearchParams({ force: String(force) });
    return getJson<{ status: string; folder: string; files: Record<string, number> }>(
      `/api/dictionaries/split-forms/index?${q.toString()}`,
      { method: "POST" },
    );
  },

  /** DELETE /api/dictionaries/split-forms/{id} */
  deleteSplitForm: async (sourceId: number) => {
    const r = await fetch(`${API_BASE}/api/dictionaries/split-forms/${sourceId}`, {
      method: "DELETE",
    });
    if (!r.ok) {
      const err = await r.json().catch(() => ({ detail: r.statusText }));
      throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
    }
  },

  /** GET /api/dictionaries/indices/lookup — поиск цены/индекса в сплит-форме. */
  lookupSplitCode: (region: string, period: string, code: string) => {
    const q = new URLSearchParams({ region, code });
    if (period) q.set("period", period);
    return getJson<{
      found: boolean;
      type?: string;
      item?: SplitResourceItem;
    }>(`/api/dictionaries/indices/lookup?${q.toString()}`);
  },
  

  /** GET /api/dictionaries/fsnb/status — статус баз ФСНБ. */
  getFsnbStatus: () =>
    getJson<FsnbStatus>("/api/dictionaries/fsnb/status"),
};

// ---- Справочники: ФСНБ ----

export interface FsnbResource {
  res_code?: string;
  res_name?: string;
  res_type?: string;
  unit?: string;
  quantity?: string | number;
  is_abstract?: number | boolean;
}

export interface FsnbNormItem {
  id?: number;
  source_id?: number;
  supplement?: string | number;
  code_prefix?: string;
  prefix?: string;
  code?: string;
  name?: string;
  unit?: string;
  nr_code?: string;
  sp_code?: string;
  chapter_path?: string;
  base_year?: string | number;
  cost?: number;
  salary?: number;
  machines?: number;
  salary_mach?: number;
  materials?: number;
  resources?: FsnbResource[];
}

export interface FsnbResourcePrice {
  id?: number;
  source_id?: number;
  supplement?: string | number;
  category?: string;
  prefix?: string;
  code?: string;
  name?: string;
  unit?: string;
  price_base?: number;
  opt_cost?: number;
  salary_mach?: number;
  cost?: number;
  base_year?: string | number;
}

export interface FsnbLookupResponse {
  found: boolean;
  type?: string;
  item?: FsnbNormItem | FsnbResourcePrice;
  code?: string;
  base_year?: string;
}

export interface FsnbNormsPage {
  items: FsnbNormItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface FsnbStatus {
  fsnb_dir: string;
  available_folders: string[];
  indexed: {
    supplement: string;
    code_prefix: string;
    collection: string;
    decree_name: string;
    filename: string;
    records_count: number;
    loaded_at: string;
  }[];
  fsnb_2020: {
    dir: string;
    db_path: string;
    available_files: string[];
    indexed: {
      prefix: string;
      decree: string;
      filename: string;
      records_count: number;
      loaded_at: string;
    }[];
  };
}

export interface PriceZoneOption {
  subject_code: string;
  subject_name: string;
  price_zone_code: string;
  price_zone_name: string;
  center_name: string;
  label: string;
}

export interface SplitSourceRow {
  id: number;
  source_type: string;
  folder: string;
  region_code: string;
  period: string;
  filename: string;
  records_count: number;
  loaded_at: string;
}

export interface IndicesStatus {
  db_path: string;
  indices: {
    dir: string;
    available_files: string[];
    indexed: SplitSourceRow[];
  };
  split_forms: {
    dir: string;
    available_files: string[];
    indexed: SplitSourceRow[];
  };
}

export interface SplitResourceItem {
  code?: string;
  gosr_code?: string;
  name?: string;
  unit?: string;
  region_code?: string;
  period?: string;
  price_base?: number;
  price_cur?: number;
  index_val?: number;
}

/**
 * API-клиент для нового бэкенда СметаЭксперт v2.0.
 *
 * Все маршруты бэкенда живут под /api/checks и проксируются на FastAPI
 * через next.config.ts rewrites, поэтому используем относительные пути.
 */

// ---- Типы ответов бэкенда (соответствуют app/validators/engine.py) ----

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";


export interface AuditRule {
  code: string;
  name: string;
  stage: string;
  group: string;
}

export interface AuditIssue {
  rule_code: string;
  stage: string;
  group: string;
  filename: string;
  doc_type: string; // ЛСР | ОСР | ССРСС | КА | ВОР | ""
  smeta_num: string;
  position: string;
  check_name: string;
  description: string;
  expected: string;
  actual: string;
  severity: "Ошибка" | "Замечание" | "Уведомление";
}

export interface DocCosts {
  total?: number;
  building?: number;
  mounting?: number;
  equipment?: number;
  other?: number;
  idle_total?: number;
  has_idle?: boolean;
}

export interface DocItem {
  num?: string;
  code?: string;
  name?: string;
  unit?: string;
  qty?: number;
  total_base?: number;
  total_cur?: number;
  total?: number;
  is_work?: boolean;
  is_sub_resource?: boolean;
  vor_links?: { file: string; pos: string }[];
  has_unlinked_refined?: boolean;
  reason?: string;
  short_num?: string;
  est_type?: string;
  link_file?: string;
  type?: string;
  res_type?: string;
  offers_count?: number;
  has_client_letter?: boolean;
}

export interface PackageDocument {
  doc_type: "ЛСР" | "ОСР" | "ССРСС" | "ВОР" | "КА" | "ПЗ сметная" | "ПЗ проектная" | string;
  method?: string; // для ЛСР: БИМ | РИМ
  filename: string;
  short_num?: string;
  full_num?: string;
  name?: string;
  reason?: string;
  price_level?: string;
  costs?: DocCosts;
  items?: DocItem[];
  pz?: PzData;
  pzp?: PzpData;
  ssr?: SsrData;
  project_documents?: PzProjectDocument[];
}

/** Стоимости строки / итога ССРСС (графы 4–8 формы сводного сметного расчета). */
export interface SsrTotals {
  building: number;
  mounting: number;
  equipment: number;
  other: number;
  total: number;
}

/** Строка главы ССРСС (ЛСР / ОСР / СР / ДЗ). */
export interface SsrRow extends SsrTotals {
  kind: string;
  num?: string;
  reason?: string;
  name?: string;
  link?: string;
  short_num?: string;
}

/** Глава ССРСС (1–14) со строками и итогами. */
export interface SsrChapter {
  num: number;
  name?: string;
  custom_name?: string;
  rows: SsrRow[];
  summary: SsrTotals;
  sub_summary: SsrTotals | null;
}

/** Выходная форма сводного сметного расчета стоимости строительства (ССРСС). */
export interface SsrData {
  customer?: string;
  price_year?: string;
  price_quarter?: string;
  basic_price?: boolean;
  created?: string;
  approved?: string;
  chapters: SsrChapter[];
  grand_total: SsrTotals;
  signatures?: { role: string; name?: string; position?: string; department?: string }[];
}

/** Проектный документ в составе ПЗ (ProjectDocumentationContent/ProjectDocument). */
export interface PzProjectDocument {
  guid?: string;
  doc_type?: string;
  doc_code?: string;
  doc_name?: string;
  filename?: string;
  total_cost?: number;
}

/** Структурированные данные Пояснительной записки к сметной документации. */
export interface PzData {
  object?: {
    kind?: string;
    name?: string;
    construction_type?: string;
    address?: Record<string, string>;
    functions_note?: string;
    functions_class?: string;
    tei?: { name: string; measure: string; value: string; old_value?: string; unit_cost?: number; main: boolean }[];
    resources?: { name: string; measure: string; value: string }[];
  };
  finance_sources?: { kind: string; level: string; ratio?: number }[];
  legal?: { group: string; name: string; norm_type?: string; num?: string; date?: string; orders?: string; rate?: string; item_number?: string }[];
  coefficients?: { name: string; reason?: string; values: Record<string, string> }[];
  basic_price_level?: string;
  current_price_level?: string;
  calculation_method?: string;
  cost_summary?: Record<string, number>;
  signatures?: { compose?: { name?: string; position?: string }; verify?: { name?: string; position?: string } };
  is_correction?: boolean;
  designer_note?: string[];
  project_documents?: PzProjectDocument[];
}

/** Раздел проектной документации в ПЗ проектной (SectionN). */
export interface PzpSectionData {
  num: string;
  name: string;
  not_developed: boolean;
  groups: { label: string; docs: PzpDocument[] }[];
}

/** Документ в составе раздела ПЗ проектной (tProjectDocument). */
export interface PzpDocument {
  name?: string;
  code?: string;
  files?: string[];
  sign_files?: string[];
  participants?: string[];
}

/** Документ-основание / исходно-разрешительный / изыскания (tDocument). */
export interface PzpRefDocument {
  type?: string;
  name?: string;
  num?: string;
  date?: string;
  author?: string;
  files?: string[];
}

/** Организация / ИП / физлицо в шапке ПЗ проектной. */
export interface PzpParticipant {
  kind?: string;
  name?: string;
  abbreviated?: string;
  ogrn?: string;
  inn?: string;
  kpp?: string;
  email?: string;
  role?: string;
}

/** Структурированные данные ПЗ проектной документации (ExplanatoryNote 01.07). */
export interface PzpData {
  schema_version?: string;
  note_num?: string;
  note_year?: string;
  issue_author?: PzpParticipant;
  participants?: PzpParticipant[];
  signers?: { role: string; fio: string; nopriz?: string; email?: string }[];
  object?: {
    kind?: string;
    name?: string;
    construction_type?: string;
    address?: { region?: string; oktmo_code?: string; oktmo_name?: string; note?: string };
    functions_note?: string;
    functions_class?: string;
    fire_danger?: string;
    responsibility_level?: string;
    people_note?: string;
    renewable_note?: string;
    tei?: { name: string; measure: string; value: string }[];
    resources?: { name: string; measure: string; value: string }[];
  };
  used_norms?: string[];
  decision_docs?: PzpRefDocument[];
  initial_docs?: PzpRefDocument[];
  survey_docs?: PzpRefDocument[];
  sections?: PzpSectionData[];
  designer_notes?: string[];
  assurance?: string;
}

export interface AuditSummary {
  total: number;
  errors: number;
  remarks: number;
  notices: number;
}

export interface AuditResponse {
  documents: PackageDocument[];
  protocol_all: AuditIssue[];
  protocol_by_document: Record<string, AuditIssue[]>;
  summary: AuditSummary;
}

// ---- Проекты ----

export interface Project {
  id: number;
  name: string;
  code?: string | null;
  obj_date?: string | null;
  price_zone?: string | null;
  address?: string | null;
  created_at: string;
  files_count: number;
}

export interface ProjectCreate {
  name?: string;
  code?: string;
  obj_date?: string;
  price_zone?: string;
  address?: string;
}

export interface ProjectFile {
  id: number;
  filename: string;
  size: number;
  uploaded_at: string;
}

export interface ProjectDetails {
  id: number;
  name: string;
  code?: string | null;
  obj_date?: string | null;
  price_zone?: string | null;
  address?: string | null;
  created_at: string;
  files: ProjectFile[];
}

export interface UploadResult {
  saved: number;
  skipped: string[];
  files: ProjectFile[];
}

// ---- Методы ----

async function getJson<T>(url: string, init?: RequestInit): Promise<T> {
  const fullUrl = url.startsWith("http") ? url : `${API_BASE}${url}`;
  const r = await fetch(fullUrl, init);
  if (!r.ok) {
    const err = await r.json().catch(() => ({ detail: r.statusText }));
    throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
  }
  return r.json();
}


export const api = {
  /** GET /api/checks/rules — список доступных правил. */
  listRules: () => getJson<{ rules: AuditRule[] }>("/api/checks/rules"),

  /** Параметры проверки (rules + is_reexamination) в query string. */
  _auditParams: (rules: string[] | null, isReexamination: boolean) => {
    const params = new URLSearchParams();
    params.set("is_reexamination", String(isReexamination));
    if (rules !== null) {
      if (rules.length === 0) {
        params.append("rules", "__none__");
      } else {
        for (const r of rules) params.append("rules", r);
      }
    }
    return params.toString();
  },

  /** POST /api/checks/audit — пакетная проверка, возвращает JSON с протоколом и документами. */
  runAudit: (files: File[], rules: string[] | null, isReexamination: boolean) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    const params = new URLSearchParams();
    params.set("is_reexamination", String(isReexamination));
    if (rules && rules.length > 0) for (const r of rules) params.append("rules", r);
    return getJson<AuditResponse>(`/api/checks/audit?${params.toString()}`, {
      method: "POST",
      body: form,
    });
  },

  /** POST /api/checks/audit-excel — скачивает Protocol_Audit.xlsx с теми же параметрами. */
  downloadExcel: async (files: File[], rules: string[] | null, isReexamination: boolean) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    const params = new URLSearchParams();
    params.set("is_reexamination", String(isReexamination));
    if (rules && rules.length > 0) for (const r of rules) params.append("rules", r);

    const r = await fetch(`${API_BASE}/api/checks/audit-excel?${params.toString()}`, {
      method: "POST",
      body: form,
    });
    if (!r.ok) {
      const err = await r.text().catch(() => r.statusText);
      throw new Error(err || `Ошибка запроса: ${r.status}`);
    }
    const blob = await r.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "Protocol_Audit.xlsx";
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  },

  // ---- Проекты ----

  /** GET /api/projects — список проектов. */
  listProjects: () => getJson<{ projects: Project[] }>("/api/projects"),

  /** POST /api/projects — создать проект с реквизитами (все необязательные). */
  createProject: (data: ProjectCreate) =>
    getJson<Project>("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),

  /** DELETE /api/projects/{id} — удалить проект вместе с файлами. */
  deleteProject: async (id: number) => {
    const r = await fetch(`${API_BASE}/api/projects/${id}`, { method: "DELETE" });
    if (!r.ok) {
      const err = await r.json().catch(() => ({ detail: r.statusText }));
      throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
    }
  },

  /** GET /api/projects/{id} — проект с перечнем файлов. */
  getProject: (id: number | string) => getJson<ProjectDetails>(`/api/projects/${id}`),

  /** POST /api/projects/{id}/files — загрузить файлы группой или папкой. */
  uploadFiles: (id: number | string, files: File[]) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    return getJson<UploadResult>(`/api/projects/${id}/files`, {
      method: "POST",
      body: form,
    });
  },

  /** DELETE /api/projects/{id}/files/{fileId} — удалить файл из проекта. */
  deleteFile: async (projectId: number | string, fileId: number) => {
    const r = await fetch(`${API_BASE}/api/projects/${projectId}/files/${fileId}`, { method: "DELETE" });
    if (!r.ok) {
      const err = await r.json().catch(() => ({ detail: r.statusText }));
      throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
    }
  },

  /** GET /api/projects/{id}/documents — разбор сохранённых файлов (структура документов, без проверок). */
  getProjectDocuments: (id: number | string) =>
    getJson<{ documents: PackageDocument[] }>(`/api/projects/${id}/documents`),

  /** POST /api/projects/{id}/audit — проверка сохранённых файлов проекта. */
  runProjectAudit: (id: number | string, rules: string[] | null, isReexamination: boolean) =>
    getJson<AuditResponse>(`/api/projects/${id}/audit?${api._auditParams(rules, isReexamination)}`, {
      method: "POST",
    }),

  /** POST /api/projects/{id}/audit-excel — проверка проекта + скачивание протокола. */
  downloadProjectExcel: async (id: number | string, rules: string[] | null, isReexamination: boolean) => {
    const r = await fetch(`${API_BASE}/api/projects/${id}/audit-excel?${api._auditParams(rules, isReexamination)}`, {
      method: "POST",
    });
    if (!r.ok) {
      const err = await r.text().catch(() => r.statusText);
      throw new Error(err || `Ошибка запроса: ${r.status}`);
    }
    const blob = await r.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "Protocol_Audit.xlsx";
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  },

  /**
   * POST /api/projects/{id}/protocol-excel — выгрузить Protocol_Audit.xlsx
   * из уже полученного протокола (без повторного запуска проверок).
   * Принимает {protocol_all: AuditIssue[]}.
   */
  downloadProtocolExcel: async (id: number | string, protocolAll: AuditIssue[]) => {
    const r = await fetch(`${API_BASE}/api/projects/${id}/protocol-excel`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ protocol_all: protocolAll }),
    });
    if (!r.ok) {
      const err = await r.text().catch(() => r.statusText);
      throw new Error(err || `Ошибка запроса: ${r.status}`);
    }
    const blob = await r.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "Protocol_Audit.xlsx";
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  },

  // ---- Справочники ----

  /** GET /api/dictionaries/fsnb/lookup — поиск кода расценки/ресурса в ФСНБ-2022/2020. */
  lookupFsnb: (code: string, baseYear: string, prefix?: string, supplement?: string) => {
    const params = new URLSearchParams({
      code,
      base_year: baseYear,
    });
    if (prefix) params.set("prefix", prefix);
    if (supplement) params.set("supplement", supplement);
    return getJson<FsnbLookupResponse>(`/api/dictionaries/fsnb/lookup?${params.toString()}`);
  },

  /** GET /api/dictionaries/price-zones/all — все ценовые зоны плоским списком. */
  listPriceZones: () =>
    getJson<{ total: number; zones: PriceZoneOption[] }>(
      "/api/dictionaries/price-zones/all",
    ),

  /** GET /api/dictionaries/fsnb/2022/supplements/{supplement}/prefixes */
  listFsnbPrefixes: (supplement: string) =>
    getJson<{ supplement: string; prefixes: { code_prefix: string; norms_count: number }[] }>(
      `/api/dictionaries/fsnb/2022/supplements/${encodeURIComponent(supplement)}/prefixes`,
    ),

  /** GET /api/dictionaries/fsnb/2022/supplements/{supplement}/chapters?prefix= */
  listFsnbChapters: (supplement: string, prefix: string) => {
    const params = new URLSearchParams({ prefix });
    return getJson<{
      supplement: string;
      code_prefix: string;
      chapters: { chapter_path: string; norms_count: number }[];
    }>(
      `/api/dictionaries/fsnb/2022/supplements/${encodeURIComponent(supplement)}/chapters?${params.toString()}`,
    );
  },

  /** GET /api/dictionaries/fsnb/2022/supplements/{supplement}/norms */
  listFsnbNorms: (
    supplement: string,
    params: { chapter?: string; chapter_prefix?: string; prefix?: string; page?: number; page_size?: number; search?: string },
  ) => {
    const q = new URLSearchParams();
    if (params.chapter) q.set("chapter", params.chapter);
    if (params.chapter_prefix) q.set("chapter_prefix", params.chapter_prefix);
    if (params.prefix) q.set("prefix", params.prefix);
    if (params.page) q.set("page", String(params.page));
    if (params.page_size) q.set("page_size", String(params.page_size));
    if (params.search) q.set("search", params.search);
    return getJson<FsnbNormsPage>(
      `/api/dictionaries/fsnb/2022/supplements/${encodeURIComponent(supplement)}/norms?${q.toString()}`,
    );
  },

  /** POST /api/dictionaries/fsnb/2022/supplements/{supplement}/upload */
  uploadFsnbXml: async (supplement: string, files: File[]) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    const r = await fetch(
      `${API_BASE}/api/dictionaries/fsnb/2022/supplements/${encodeURIComponent(supplement)}/upload`,
      { method: "POST", body: form },
    );
    if (!r.ok) {
      const err = await r.json().catch(() => ({ detail: r.statusText }));
      throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
    }
    return r.json() as Promise<{ supplement: string; saved: string[]; skipped: string[] }>;
  },

  /** POST /api/dictionaries/fsnb/2022/supplements/{supplement}/index?force= */
  indexFsnbSupplement: (supplement: string, force: boolean = false) => {
    const q = new URLSearchParams({ force: String(force) });
    return getJson<{
      status: string;
      supplement: string;
      stats: Record<string, number>;
    }>(
      `/api/dictionaries/fsnb/2022/supplements/${encodeURIComponent(supplement)}/index?${q.toString()}`,
      { method: "POST" },
    );
  },
  
  /** GET /api/dictionaries/indices/status — статус индексов и сплит-форм ФГИС ЦС. */
  getIndicesStatus: () =>
    getJson<IndicesStatus>("/api/dictionaries/indices/status"),

  /** POST /api/dictionaries/split-forms/upload — загрузка .xlsx/.csv сплит-форм. */
  uploadSplitForms: async (files: File[]) => {
    const saved: { filename: string; records_count: number }[] = [];
    const skipped: string[] = [];
    for (const f of files) {
      const form = new FormData();
      form.append("file", f, f.name);
      const r = await fetch(`${API_BASE}/api/dictionaries/split-forms/upload`, {
        method: "POST",
        body: form,
      });
      if (!r.ok) {
        const err = await r.json().catch(() => ({ detail: r.statusText }));
        skipped.push(err.detail || `${f.name}: ошибка ${r.status}`);
      } else {
        const res = await r.json();
        if (Array.isArray(res.saved)) saved.push(...res.saved);
        if (Array.isArray(res.skipped)) skipped.push(...res.skipped);
      }
    }
    return { saved, skipped };
  },


  /** POST /api/dictionaries/split-forms/index — переиндексировать папку split-forms. */
  indexSplitForms: (force: boolean = true) => {
    const q = new URLSearchParams({ force: String(force) });
    return getJson<{ status: string; folder: string; files: Record<string, number> }>(
      `/api/dictionaries/split-forms/index?${q.toString()}`,
      { method: "POST" },
    );
  },

  /** DELETE /api/dictionaries/split-forms/{id} */
  deleteSplitForm: async (sourceId: number) => {
    const r = await fetch(`${API_BASE}/api/dictionaries/split-forms/${sourceId}`, {
      method: "DELETE",
    });
    if (!r.ok) {
      const err = await r.json().catch(() => ({ detail: r.statusText }));
      throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
    }
  },

  /** GET /api/dictionaries/indices/lookup — поиск цены/индекса в сплит-форме. */
  lookupSplitCode: (region: string, period: string, code: string) => {
    const q = new URLSearchParams({ region, code });
    if (period) q.set("period", period);
    return getJson<{
      found: boolean;
      type?: string;
      item?: SplitResourceItem;
    }>(`/api/dictionaries/indices/lookup?${q.toString()}`);
  },
  

  /** GET /api/dictionaries/fsnb/status — статус баз ФСНБ. */
  getFsnbStatus: () =>
    getJson<FsnbStatus>("/api/dictionaries/fsnb/status"),
};

// ---- Справочники: ФСНБ ----

export interface FsnbResource {
  res_code?: string;
  res_name?: string;
  res_type?: string;
  unit?: string;
  quantity?: string | number;
  is_abstract?: number | boolean;
}

export interface FsnbNormItem {
  id?: number;
  source_id?: number;
  supplement?: string | number;
  code_prefix?: string;
  prefix?: string;
  code?: string;
  name?: string;
  unit?: string;
  nr_code?: string;
  sp_code?: string;
  chapter_path?: string;
  base_year?: string | number;
  cost?: number;
  salary?: number;
  machines?: number;
  salary_mach?: number;
  materials?: number;
  resources?: FsnbResource[];
}

export interface FsnbResourcePrice {
  id?: number;
  source_id?: number;
  supplement?: string | number;
  category?: string;
  prefix?: string;
  code?: string;
  name?: string;
  unit?: string;
  price_base?: number;
  opt_cost?: number;
  salary_mach?: number;
  cost?: number;
  base_year?: string | number;
}

export interface FsnbLookupResponse {
  found: boolean;
  type?: string;
  item?: FsnbNormItem | FsnbResourcePrice;
  code?: string;
  base_year?: string;
}

export interface FsnbNormsPage {
  items: FsnbNormItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface FsnbStatus {
  fsnb_dir: string;
  available_folders: string[];
  indexed: {
    supplement: string;
    code_prefix: string;
    collection: string;
    decree_name: string;
    filename: string;
    records_count: number;
    loaded_at: string;
  }[];
  fsnb_2020: {
    dir: string;
    db_path: string;
    available_files: string[];
    indexed: {
      prefix: string;
      decree: string;
      filename: string;
      records_count: number;
      loaded_at: string;
    }[];
  };
}

export interface PriceZoneOption {
  subject_code: string;
  subject_name: string;
  price_zone_code: string;
  price_zone_name: string;
  center_name: string;
  label: string;
}

export interface SplitSourceRow {
  id: number;
  source_type: string;
  folder: string;
  region_code: string;
  period: string;
  filename: string;
  records_count: number;
  loaded_at: string;
}

export interface IndicesStatus {
  db_path: string;
  indices: {
    dir: string;
    available_files: string[];
    indexed: SplitSourceRow[];
  };
  split_forms: {
    dir: string;
    available_files: string[];
    indexed: SplitSourceRow[];
  };
}

export interface SplitResourceItem {
  code?: string;
  gosr_code?: string;
  name?: string;
  unit?: string;
  region_code?: string;
  period?: string;
  price_base?: number;
  price_cur?: number;
  index_val?: number;
}

