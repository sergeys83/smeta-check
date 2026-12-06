/**
 * API-клиент для нового бэкенда СметаЭксперт v2.0.
 *
 * Все маршруты бэкенда живут под /api/checks и проксируются на FastAPI
 * через next.config.ts rewrites, поэтому используем относительные пути.
 */

// ---- Типы ответов бэкенда (соответствуют app/validators/engine.py) ----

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
  doc_type: "ЛСР" | "ОСР" | "ССРСС" | "ВОР" | "КА" | string;
  method?: string; // для ЛСР: БИМ | РИМ
  filename: string;
  short_num?: string;
  full_num?: string;
  name?: string;
  reason?: string;
  price_level?: string;
  costs?: DocCosts;
  items?: DocItem[];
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

// ---- Методы ----

async function getJson<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init);
  if (!r.ok) {
    const err = await r.json().catch(() => ({ detail: r.statusText }));
    throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
  }
  return r.json();
}

export const api = {
  /** GET /api/checks/rules — список доступных правил. */
  listRules: () => getJson<{ rules: AuditRule[] }>("/api/checks/rules"),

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

    const r = await fetch(`/api/checks/audit-excel?${params.toString()}`, {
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
};
