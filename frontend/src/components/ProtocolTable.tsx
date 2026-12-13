"use client";

import type { AuditIssue } from "@/lib/api";

/**
 * 8-колоночная таблица протокола, повторяющая структуру шаблона
 * templates/protocol.xlsx:
 *   Тип | Смета | Позиция | Проверка | Описание ошибки |
 *   Ожидаемое значение | Полученное значение | Значимость
 */
export function ProtocolTable({ issues }: { issues: AuditIssue[] }) {
  if (issues.length === 0) {
    return (
      <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-6 text-center text-sm text-emerald-800">
        Ошибок и несоответствий по XSD и выбранным правилам не выявлено.
      </div>
    );
  }

  return (
    <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
      <table className="w-full border-collapse text-xs text-slate-900">
        <thead>
          <tr className="bg-slate-100 text-left text-slate-900">
            <th className="border-b border-slate-200 px-2 py-2 font-semibold">Тип</th>
            <th className="border-b border-slate-200 px-2 py-2 font-semibold">Смета</th>
            <th className="border-b border-slate-200 px-2 py-2 font-semibold">Позиция</th>
            <th className="border-b border-slate-200 px-2 py-2 font-semibold">Проверка</th>
            <th className="border-b border-slate-200 px-2 py-2 font-semibold">Описание ошибки</th>
            <th className="border-b border-slate-200 px-2 py-2 font-semibold">Ожидаемое значение</th>
            <th className="border-b border-slate-200 px-2 py-2 font-semibold">Полученное значение</th>
            <th className="border-b border-slate-200 px-2 py-2 font-semibold">Значимость</th>
          </tr>
        </thead>
        <tbody>
          {issues.map((issue, idx) => (
            <tr key={idx} className={severityRowClass(issue.severity)}>
              <td className="border-b border-slate-100 px-2 py-1.5 font-medium text-slate-900">{issue.doc_type || "—"}</td>
              <td className="border-b border-slate-100 px-2 py-1.5 whitespace-nowrap text-slate-900">{issue.smeta_num || "—"}</td>
              <td className="border-b border-slate-100 px-2 py-1.5 font-mono text-slate-900">{issue.position || "—"}</td>
              <td className="border-b border-slate-100 px-2 py-1.5 text-slate-900">{issue.check_name || issue.group}</td>
              <td className="border-b border-slate-100 px-2 py-1.5 text-slate-900">{issue.description}</td>
              <td className="border-b border-slate-100 px-2 py-1.5 text-slate-900">{issue.expected || "—"}</td>
              <td className="border-b border-slate-100 px-2 py-1.5 text-slate-900">{issue.actual || "—"}</td>
              <td className="border-b border-slate-100 px-2 py-1.5">
                <SeverityBadge severity={issue.severity} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function severityRowClass(severity: AuditIssue["severity"]): string {
  switch (severity) {
    case "Ошибка":
      return "bg-rose-50/40";
    case "Замечание":
      return "bg-amber-50/40";
    case "Уведомление":
      return "bg-sky-50/40";
    default:
      return "";
  }
}

export function SeverityBadge({ severity }: { severity: AuditIssue["severity"] }) {
  const cls =
    severity === "Ошибка"
      ? "bg-rose-100 text-rose-700"
      : severity === "Замечание"
        ? "bg-amber-100 text-amber-700"
        : "bg-sky-100 text-sky-700";
  return (
    <span className={`inline-flex rounded px-2 py-0.5 text-[11px] font-medium ${cls}`}>{severity}</span>
  );
}
