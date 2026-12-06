"use client";

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Info, CheckCircle2 } from "lucide-react";
import { api } from "@/lib/api";

const SEVERITY_STYLE = {
  critical: { icon: AlertTriangle, color: "text-red-600 bg-red-50 border-red-200", label: "Критичное" },
  warning: { icon: AlertTriangle, color: "text-amber-600 bg-amber-50 border-amber-200", label: "Предупреждение" },
  info: { icon: Info, color: "text-sky-600 bg-sky-50 border-sky-200", label: "Информация" },
};

/** Панель протокола ошибок и несоответствий. */
export function ValidationLog({ projectId }: { projectId: string }) {
  const { data } = useQuery({
    queryKey: ["checks", projectId],
    queryFn: () => api.getCheckResults(projectId),
  });

  const results = data?.results ?? [];
  const counts = {
    critical: results.filter((r) => r.severity === "critical").length,
    warning: results.filter((r) => r.severity === "warning").length,
    info: results.filter((r) => r.severity === "info").length,
  };

  return (
    <div className="p-4">
      <h2 className="text-sm font-semibold text-slate-900 mb-3">Протокол проверки</h2>
      <div className="grid grid-cols-3 gap-2 mb-4">
        <Stat label="Критич." value={counts.critical} color="text-red-600 bg-red-50" />
        <Stat label="Предупр." value={counts.warning} color="text-amber-600 bg-amber-50" />
        <Stat label="Инфо" value={counts.info} color="text-sky-600 bg-sky-50" />
      </div>
      <button
        onClick={() => api.runChecks(projectId)}
        className="w-full py-2 mb-4 bg-emerald-600 text-white text-sm rounded hover:bg-emerald-700"
      >
        Запустить проверку
      </button>
      <div className="space-y-2">
        {results.map((r) => {
          const style = SEVERITY_STYLE[r.severity];
          const Icon = style.icon;
          return (
            <div key={r.id} className={`rounded border p-2 text-xs ${style.color}`}>
              <div className="flex items-start gap-2">
                <Icon className="size-3.5 mt-0.5 shrink-0" />
                <div className="flex-1">
                  <div className="font-medium">{style.label}</div>
                  <div className="mt-0.5">{r.message}</div>
                </div>
              </div>
            </div>
          );
        })}
        {results.length === 0 && (
          <div className="text-center text-xs text-slate-400 py-8 flex flex-col items-center gap-2">
            <CheckCircle2 className="size-6 text-emerald-400" />
            Замечаний нет
          </div>
        )}
      </div>
    </div>
  );
}

function Stat({ label, value, color }: { label: string; value: number; color: string }) {
  return (
    <div className={`rounded py-2 text-center ${color}`}>
      <div className="text-base font-bold tabular-nums">{value}</div>
      <div className="text-[10px] opacity-80">{label}</div>
    </div>
  );
}
