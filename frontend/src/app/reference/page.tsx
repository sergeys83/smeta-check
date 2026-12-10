/**
 * Справочники: проверка кода расценки/ресурса в ФСНБ-2022 и ФСНБ-2020.
 */
"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Library, Loader2, Search } from "lucide-react";
import { api } from "@/lib/api";

export default function ReferencePage() {
  const [code, setCode] = useState("");
  const [baseYear, setBaseYear] = useState<"2022" | "2020">("2022");
  const [submitted, setSubmitted] = useState<{ code: string; baseYear: string } | null>(null);

  const lookup = useQuery({
    queryKey: ["fsnb-lookup", submitted?.code, submitted?.baseYear],
    queryFn: () => api.lookupFsnb(submitted!.code, submitted!.baseYear),
    enabled: submitted !== null,
  });

  const item = lookup.data?.item as Record<string, unknown> | undefined;
  const found = submitted !== null && lookup.data?.found === true;

  return (
    <main className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto max-w-4xl px-6 py-5">
          <a
            href="/"
            className="mb-1 inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800"
          >
            ← На главную
          </a>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-slate-900">
            <Library className="size-6 text-emerald-600" /> Справочники
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Проверка кода расценки или ресурса в базах ФСНБ-2022 и ФСНБ-2020
          </p>
        </div>
      </header>

      <div className="mx-auto max-w-4xl px-6 py-8 space-y-6">
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <form
            className="flex flex-col gap-3 sm:flex-row"
            onSubmit={(e) => {
              e.preventDefault();
              const c = code.trim();
              setSubmitted(c ? { code: c, baseYear } : null);
            }}
          >
            <input
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="Шифр расценки или ресурса, например ФЕР13-03-002-03"
              className="flex-1 rounded-lg border border-slate-300 px-4 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-100"
            />
            <select
              value={baseYear}
              onChange={(e) => setBaseYear(e.target.value as "2022" | "2020")}
              className="rounded-lg border border-slate-300 px-3 py-2.5 text-sm text-slate-700 focus:border-emerald-500 focus:outline-none"
            >
              <option value="2022">ФСНБ-2022</option>
              <option value="2020">ФСНБ-2020</option>
            </select>
            <button
              type="submit"
              disabled={!code.trim() || lookup.isFetching}
              className="inline-flex items-center justify-center gap-2 rounded-lg bg-emerald-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              {lookup.isFetching ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <Search className="size-4" />
              )}
              Найти
            </button>
          </form>
        </section>

        {submitted !== null && (
          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            {lookup.isFetching ? (
              <div className="flex items-center gap-2 text-sm text-slate-500">
                <Loader2 className="size-4 animate-spin" /> Поиск в базе…
              </div>
            ) : found && item ? (
              <div>
                <div className="mb-3 inline-flex rounded-md bg-emerald-50 px-3 py-1 text-sm font-medium text-emerald-700">
                  Найдено в ФСНБ-{submitted.baseYear}
                </div>
                <dl className="space-y-2 text-sm">
                  {Object.entries(item)
                    .filter(([, v]) => v !== null && v !== undefined && v !== "")
                    .map(([k, v]) => (
                      <div key={k} className="flex gap-3 border-b border-slate-100 pb-2">
                        <dt className="w-56 shrink-0 font-medium text-slate-500">{k}</dt>
                        <dd className="min-w-0 break-words text-slate-800">{String(v)}</dd>
                      </div>
                    ))}
                </dl>
              </div>
            ) : (
              <div className="text-sm text-slate-600">
                Код <span className="font-mono text-slate-900">{submitted.code}</span> в базе
                ФСНБ-{submitted.baseYear} не найден.
              </div>
            )}
          </section>
        )}
      </div>
    </main>
  );
}
