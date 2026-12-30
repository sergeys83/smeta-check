"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Download, Loader2 } from "lucide-react";
import { api, type AuditIssue, type AuditResponse, type FindingsPage } from "@/lib/api";
import { ProtocolTable, SeverityBadge } from "@/components/ProtocolTable";

const PAGE_SIZE = 200;

/**
 * Обозреватель протокола проверок (этап 0 «обрезка протокола»):
 *  - сводка «топ проблем» (агрегаты по правилам и документам из ответа audit);
 *  - если протокол обрезан — предупреждение и постраничная догрузка
 *    полного протокола с сервера (GET /audit-runs/{id}/findings);
 *  - фильтры: значимость, правило, документ;
 *  - скачивание ПОЛНОГО Protocol_Audit.xlsx и выгрузка ПО ФИЛЬТРУ
 *    (значимость/правило/документ) из сохранённого протокола.
 */
export function ProtocolBrowser({
  projectId,
  result,
}: {
  projectId: number | string;
  result: AuditResponse;
}) {
  const [severity, setSeverity] = useState("");
  const [ruleCode, setRuleCode] = useState("");
  const [filename, setFilename] = useState("");
  const [page, setPage] = useState<FindingsPage | null>(null);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);

  const runId = result.run_id;
  const hasServerProtocol = typeof runId === "number";

  // Если в ответе audit протокол обрезан — показываем превью из ответа
  // как первую страницу, а дальше догружаем с сервера.
  const serverTotal = page?.total;
  const knownTotal = result.summary?.total ?? 0;

  const loadPage = useCallback(
    async (nextOffset: number) => {
      if (!hasServerProtocol) return;
      setLoading(true);
      setError(null);
      try {
        const data = await api.fetchFindings(projectId, runId!, {
          offset: nextOffset,
          limit: PAGE_SIZE,
          severity: severity || undefined,
          ruleCode: ruleCode || undefined,
          filename: filename || undefined,
        });
        setPage(data);
        setOffset(nextOffset);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Не удалось загрузить протокол");
      } finally {
        setLoading(false);
      }
    },
    [hasServerProtocol, projectId, runId, severity, ruleCode, filename],
  );

  // Первая загрузка при появлении run_id или смене фильтров.
  useEffect(() => {
    if (!hasServerProtocol) return;
    loadPage(0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hasServerProtocol, runId, severity, ruleCode, filename]);

  const issues: AuditIssue[] = useMemo(() => {
    if (hasServerProtocol && page) return page.items;
    return result.protocol_all ?? [];
  }, [hasServerProtocol, page, result.protocol_all]);

  const downloadFull = async (filtered: boolean) => {
    setDownloading(true);
    setError(null);
    try {
      if (!hasServerProtocol) {
        throw new Error("Протокол устарел (нет идентификатора прогона) — запустите проверку заново");
      }
      await api.downloadRunProtocolExcel(
        projectId,
        runId!,
        filtered
          ? {
              severity: severity || undefined,
              ruleCode: ruleCode || undefined,
              filename: filename || undefined,
            }
          : undefined,
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось выгрузить Excel");
    } finally {
      setDownloading(false);
    }
  };

  const truncated = result.truncated === true;
  const aggregates = result.aggregates;
  const hasFilters = severity !== "" || ruleCode !== "" || filename !== "";

  return (
    <div className="space-y-4">
      {/* Предупреждение об обрезке протокола */}
      {truncated && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          Протокол большой: всего {knownTotal.toLocaleString("ru-RU")} замечаний. Ниже показаны
          первые {result.returned?.toLocaleString("ru-RU")}. Остальные доступны постранично
          (с фильтрами) и в полном Excel-протоколе.
        </div>
      )}

      {/* Сводка «топ проблем» */}
      {aggregates && (aggregates.by_rule.length > 0 || aggregates.by_document.length > 0) && (
        <div className="grid gap-3 lg:grid-cols-2">
          <div className="rounded-lg border border-slate-200 bg-white p-3">
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
              Топ правил по числу замечаний
            </h3>
            <table className="w-full text-xs">
              <tbody>
                {aggregates.by_rule.slice(0, 10).map((r) => (
                  <tr key={r.rule_code} className="border-b border-slate-100 last:border-0">
                    <td className="py-1 pr-2 font-mono text-slate-500">{r.rule_code}</td>
                    <td className="py-1 pr-2 text-slate-900">{r.check_name}</td>
                    <td className="py-1 text-right font-semibold text-slate-900">
                      {r.total.toLocaleString("ru-RU")}
                    </td>
                    <td className="w-8 text-right">
                      <button
                        type="button"
                        title="Показать только это правило"
                        className="rounded px-1 text-xs text-sky-700 hover:bg-sky-50"
                        onClick={() => setRuleCode(ruleCode === r.rule_code ? "" : r.rule_code)}
                      >
                        ⌕
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="rounded-lg border border-slate-200 bg-white p-3">
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
              Замечания по документам
            </h3>
            <table className="w-full text-xs">
              <tbody>
                {aggregates.by_document.slice(0, 10).map((d) => (
                  <tr key={d.filename} className="border-b border-slate-100 last:border-0">
                    <td className="py-1 pr-2 text-slate-900" title={d.filename}>
                      {d.filename}
                    </td>
                    <td className="py-1 whitespace-nowrap text-slate-500">
                      <SeverityBadge severity="Ошибка" />{" "}
                      <span className="text-rose-700">{d.errors.toLocaleString("ru-RU")}</span>{" "}
                      <SeverityBadge severity="Замечание" />{" "}
                      <span className="text-amber-700">{d.remarks.toLocaleString("ru-RU")}</span>
                    </td>
                    <td className="py-1 text-right font-semibold text-slate-900">
                      {d.total.toLocaleString("ru-RU")}
                    </td>
                    <td className="w-8 text-right">
                      <button
                        type="button"
                        title="Показать только этот документ"
                        className="rounded px-1 text-xs text-sky-700 hover:bg-sky-50"
                        onClick={() => setFilename(filename === d.filename ? "" : d.filename)}
                      >
                        ⌕
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Фильтры + полный Excel */}
      <div className="flex flex-wrap items-center gap-2">
        <select
          className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-900"
          value={severity}
          onChange={(e) => setSeverity(e.target.value)}
        >
          <option value="">Все значимости</option>
          <option value="Ошибка">Ошибка</option>
          <option value="Замечание">Замечание</option>
          <option value="Уведомление">Уведомление</option>
        </select>
        <select
          className="max-w-xs rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-900"
          value={ruleCode}
          onChange={(e) => setRuleCode(e.target.value)}
        >
          <option value="">Все правила</option>
          {(aggregates?.by_rule ?? []).map((r) => (
            <option key={r.rule_code} value={r.rule_code}>
              {r.rule_code} — {r.check_name} ({r.total.toLocaleString("ru-RU")})
            </option>
          ))}
        </select>
        <select
          className="max-w-xs rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-900"
          value={filename}
          onChange={(e) => setFilename(e.target.value)}
        >
          <option value="">Все документы</option>
          {(aggregates?.by_document ?? []).map((d) => (
            <option key={d.filename} value={d.filename}>
              {d.filename} ({d.total.toLocaleString("ru-RU")})
            </option>
          ))}
        </select>
        {hasFilters && (
          <button
            type="button"
            className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
            onClick={() => {
              setSeverity("");
              setRuleCode("");
              setFilename("");
            }}
          >
            Сбросить фильтры
          </button>
        )}
        {hasFilters && (
          <button
            type="button"
            disabled={downloading}
            onClick={() => downloadFull(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-800 disabled:opacity-60"
            title="Выгрузить в Excel только замечания по установленному фильтру"
          >
            {downloading ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Download className="h-4 w-4" />
            )}
            Excel по фильтру
          </button>
        )}
        <button
          type="button"
          disabled={downloading}
          onClick={() => downloadFull(false)}
          className="ml-auto inline-flex items-center gap-1.5 rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-700 disabled:opacity-60"
          title="Полный протокол со всеми замечаниями"
        >
          {downloading ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Download className="h-4 w-4" />
          )}
          Полный Excel-протокол
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
          {error}
        </div>
      )}

      {hasServerProtocol && page && (
        <div className="flex items-center justify-between text-xs text-slate-500">
          <span>
            {page.total > 0
              ? `Показаны ${offset + 1}–${offset + issues.length} из ${page.total.toLocaleString("ru-RU")}`
              : "Ничего не найдено по выбранным фильтрам"}
          </span>
          <span className="flex items-center gap-1">
            <button
              type="button"
              disabled={offset === 0 || loading}
              onClick={() => loadPage(Math.max(0, offset - PAGE_SIZE))}
              className="inline-flex items-center rounded border border-slate-300 px-2 py-1 hover:bg-slate-50 disabled:opacity-40"
            >
              <ChevronLeft className="h-3.5 w-3.5" /> Назад
            </button>
            <button
              type="button"
              disabled={offset + PAGE_SIZE >= (page.total ?? 0) || loading}
              onClick={() => loadPage(offset + PAGE_SIZE)}
              className="inline-flex items-center rounded border border-slate-300 px-2 py-1 hover:bg-slate-50 disabled:opacity-40"
            >
              Далее <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </span>
        </div>
      )}

      {loading ? (
        <div className="flex items-center justify-center gap-2 rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-500">
          <Loader2 className="h-4 w-4 animate-spin" /> Загрузка протокола…
        </div>
      ) : (
        <ProtocolTable issues={issues} />
      )}
    </div>
  );
}
