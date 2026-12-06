"use client";

import { useEffect, useState } from "react";
import { CircleAlert, TriangleAlert, Info, Loader2, Download, PlayCircle } from "lucide-react";
import { api, type AuditRule, type AuditResponse } from "@/lib/api";
import { AuditDropzone } from "@/components/AuditDropzone";
import { RulesSelector } from "@/components/RulesSelector";
import { ProtocolTable } from "@/components/ProtocolTable";
import { DocumentsList } from "@/components/DocumentsList";

export default function Home() {
  const [files, setFiles] = useState<File[]>([]);
  const [rules, setRules] = useState<AuditRule[]>([]);
  const [selectedRules, setSelectedRules] = useState<string[]>([]);
  const [isReexamine, setIsReexamine] = useState(false);
  const [loadingRules, setLoadingRules] = useState(true);

  const [running, setRunning] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AuditResponse | null>(null);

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
      .catch((e: Error) => alive && setError(`Не удалось загрузить список правил: ${e.message}`))
      .finally(() => alive && setLoadingRules(false));
    return () => {
      alive = false;
    };
  }, []);

  const canRun = files.length > 0 && !running;

  const runAudit = async () => {
    if (!canRun) return;
    setError(null);
    setResult(null);
    setRunning(true);
    try {
      const res = await api.runAudit(files, selectedRules, isReexamine);
      setResult(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Неизвестная ошибка при проверке");
    } finally {
      setRunning(false);
    }
  };

  const downloadExcel = async () => {
    if (files.length === 0) return;
    setDownloading(true);
    setError(null);
    try {
      await api.downloadExcel(files, selectedRules, isReexamine);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось выгрузить Excel");
    } finally {
      setDownloading(false);
    }
  };

  return (
    <main className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto max-w-6xl px-6 py-5">
          <h1 className="text-2xl font-bold text-slate-900">СметаЭксперт</h1>
          <p className="mt-1 text-sm text-slate-600">
            Пакетная проверка сметной документации (.gge / .gsfx / .xml) по XSD-схемам Минстроя и
            перекрёстным правилам
          </p>
        </div>
      </header>

      <div className="mx-auto max-w-6xl px-6 py-8 space-y-6">
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-slate-500">
            1. Загрузка пакета документов
          </h2>
          <AuditDropzone files={files} onFilesChange={setFiles} />
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-slate-500">
            2. Настройки проверки
          </h2>

          <label className="mb-3 flex items-start gap-2 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={isReexamine}
              onChange={(e) => setIsReexamine(e.target.checked)}
              className="mt-0.5 size-4 rounded border-slate-300"
            />
            <span>
              <span className="font-medium">Повторная экспертиза</span> — не требовать обязательных
              ссылок на ВОР
            </span>
          </label>

          <div className="text-sm font-medium text-slate-700 mb-2">
            Правила проверки{" "}
            <span className="text-slate-400">
              (XSD-схема Минстроя проверяется всегда)
            </span>
            :
          </div>

          {loadingRules ? (
            <div className="flex items-center gap-2 text-sm text-slate-500">
              <Loader2 className="size-4 animate-spin" /> Загрузка списка правил…
            </div>
          ) : (
            <RulesSelector
              rules={rules}
              selected={selectedRules}
              onChange={setSelectedRules}
            />
          )}
        </section>

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            disabled={!canRun}
            onClick={runAudit}
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {running ? (
              <>
                <Loader2 className="size-4 animate-spin" /> Идёт проверка…
              </>
            ) : (
              <>
                <PlayCircle className="size-4" /> Запустить проверку
              </>
            )}
          </button>

          <button
            type="button"
            disabled={files.length === 0 || downloading}
            onClick={downloadExcel}
            className="inline-flex items-center gap-2 rounded-lg bg-slate-700 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300"
            title="Запускает проверку и сразу скачивает Protocol_Audit.xlsx по шаблону из templates/"
          >
            {downloading ? (
              <>
                <Loader2 className="size-4 animate-spin" /> Формирование Excel…
              </>
            ) : (
              <>
                <Download className="size-4" /> Скачать Excel-протокол
              </>
            )}
          </button>

          {files.length > 0 && (
            <span className="text-xs text-slate-500">
              Файлов: {files.length}
              {selectedRules.length > 0 && ` · правил: ${selectedRules.length}`}
            </span>
          )}
        </div>

        {error && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            {error}
          </div>
        )}

        {result && (
          <section className="space-y-5">
            <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500">
              3. Результаты проверки
            </h2>

            <SummaryRow summary={result.summary} />

            <div>
              <h3 className="mb-2 text-sm font-semibold text-slate-700">
                Документы пакета ({result.documents.length})
              </h3>
              <DocumentsList documents={result.documents} />
            </div>

            <div>
              <h3 className="mb-2 text-sm font-semibold text-slate-700">
                Протокол проверок ({result.protocol_all.length})
              </h3>
              <ProtocolTable issues={result.protocol_all} />
            </div>
          </section>
        )}
      </div>
    </main>
  );
}

function SummaryRow({ summary }: { summary: AuditResponse["summary"] }) {
  const cards = [
    { label: "Всего", value: summary.total, icon: Info, color: "text-slate-700", bg: "bg-slate-100" },
    { label: "Ошибки", value: summary.errors, icon: CircleAlert, color: "text-rose-700", bg: "bg-rose-100" },
    { label: "Замечания", value: summary.remarks, icon: TriangleAlert, color: "text-amber-700", bg: "bg-amber-100" },
    { label: "Уведомления", value: summary.notices, icon: Info, color: "text-sky-700", bg: "bg-sky-100" },
  ];
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      {cards.map((c) => (
        <div key={c.label} className={`rounded-xl border border-slate-200 ${c.bg} p-4`}>
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wide text-slate-500">
              {c.label}
            </span>
            <c.icon className={`size-4 ${c.color}`} />
          </div>
          <div className={`mt-1 text-2xl font-bold ${c.color}`}>{c.value}</div>
        </div>
      ))}
    </div>
  );
}
