/**
 * API-клиент для общения с FastAPI-бэкендом СметаЭксперт.
 * Использует относительные пути — Next.js проксирует на FastAPI через next.config.ts rewrites.
 */

export interface Project {
  id: string;
  name: string;
  code: string;
  stage: string;
  region: string;
  base_year: number;
  vat_rate: number;
  created_at: string;
}

export interface Position {
  id: string;
  project_id: string;
  chapter: number;
  number: string;
  fsnb_code: string | null;
  name: string;
  unit: string;
  quantity: number;
  unit_cost: number;
  overhead: number;
  profit: number;
  total: number;
  labor_cost: number | null;
  machine_cost: number | null;
}

export interface FsnbItem {
  id: string;
  code: string;
  chapter: number;
  name: string;
  unit: string;
  base_cost: number;
}

export interface CheckResult {
  id: string;
  project_id: string;
  rule_id: string;
  position_id: string | null;
  message: string;
  severity: "critical" | "warning" | "info";
  status: "open" | "resolved" | "ignored";
  created_at: string;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!r.ok) {
    const err = await r.json().catch(() => ({ detail: r.statusText }));
    throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
  }
  return r.json();
}

export const api = {
  listProjects: () => request<Project[]>("/api/projects"),
  createProject: (data: Partial<Project>) =>
    request<Project>("/api/projects", { method: "POST", body: JSON.stringify(data) }),
  getProject: (id: string) => request<Project>(`/api/projects/${id}`),

  listPositions: (projectId: string) =>
    request<Position[]>(`/api/projects/${projectId}/positions`),

  searchFsnb: (search: string, chapter?: number) => {
    const params = new URLSearchParams();
    if (search) params.set("search", search);
    if (chapter) params.set("chapter", String(chapter));
    return request<FsnbItem[]>(`/api/dictionaries/fsnb?${params}`);
  },

  runChecks: (projectId: string) =>
    request<{ summary: { critical: number; warning: number; info: number; total: number }; results: CheckResult[] }>(
      `/api/checks/run/${projectId}`,
      { method: "POST" },
    ),

  getCheckResults: (projectId: string) =>
    request<{ results: CheckResult[] }>(`/api/checks/${projectId}`),

  uploadFile: (projectId: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return fetch(`/api/files/upload/${projectId}`, { method: "POST", body: form }).then((r) => {
      if (!r.ok) throw new Error("Ошибка загрузки");
      return r.json();
    });
  },
};
