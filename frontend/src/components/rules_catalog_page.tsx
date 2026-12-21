"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { CheckRule, fetchCheckRules } from "@/lib/api";

export default function RulesCatalogPage() {
  const [rules, setRules] = useState<CheckRule[]>([]);
  const [loading, setLoading] = useState(true);
  const [activeStage, setActiveStage] = useState<string>("ALL");
  const [search, setSearch] = useState("");

  useEffect(() => {
    fetchCheckRules()
      .then((res) => setRules(res.rules || []))
      .catch(() => setRules([]))
      .finally(() => setLoading(false));
  }, []);

  const stages = useMemo(() => {
    const map = new Map<string, number>();
    for (const r of rules) {
      const st = r.stage || "Общие проверки";
      map.set(st, (map.get(st) || 0) + 1);
    }
    return Array.from(map.entries());
  }, [rules]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return rules.filter((r) => {
      const st = r.stage || "Общие проверки";
      if (activeStage !== "ALL" && st !== activeStage) return false;
      if (!q) return true;
      return (
        r.code.toLowerCase().includes(q) ||
        r.name.toLowerCase().includes(q) ||
        (r.group || "").toLowerCase().includes(q)
      );
    });
  }, [rules, activeStage, search]);

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <div className="max-w-6xl mx-auto px-6 py-8 space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <Link
              href="/"
              className="text-xs font-medium text-emerald-700 hover:underline"
            >
              ← На главную
            </Link>
            <h1 className="text-2xl font-bold text-slate-900 mt-1">
              Реестр правил автоматической проверки
            </h1>
            <p className="text-sm text-slate-500 mt-1">
              Алгоритмы сверки сметной документации (.gge / .gsfx / .xml) на соответствие XSD-схемам и методикам Минстроя РФ
            </p>
          </div>
          <div className="bg-white border border-slate-200 rounded-xl px-4 py-2.5 text-right shadow-sm">
            <div className="text-xs text-slate-500">Всего активных правил</div>
            <div className="text-xl font-bold text-emerald-700">{rules.length}</div>
          </div>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setActiveStage("ALL")}
            className={`px-3.5 py-2 rounded-xl text-xs font-semibold transition ${
              activeStage === "ALL"
                ? "bg-emerald-600 text-white shadow-sm"
                : "bg-white text-slate-700 border border-slate-200 hover:bg-slate-50"
            }`}
          >
            Все этапы ({rules.length})
          </button>
          {stages.map(([stage, count]) => (
            <button
              key={stage}
              type="button"
              onClick={() => setActiveStage(stage)}
              className={`px-3.5 py-2 rounded-xl text-xs font-semibold transition ${
                activeStage === stage
                  ? "bg-emerald-600 text-white shadow-sm"
                  : "bg-white text-slate-700 border border-slate-200 hover:bg-slate-50"
              }`}
            >
              {stage} ({count})
            </button>
          ))}
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Поиск по коду правила (например, CALC-02, KAC-07) или ключевому слову (НДС, ВОР, коэффициент)..."
            className="w-full rounded-lg border border-slate-200 bg-slate-50 px-4 py-2.5 text-sm focus:bg-white focus:border-emerald-500 focus:outline-none"
          />
        </div>

        <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
          {loading ? (
            <div className="p-8 text-center text-sm text-slate-500">
              Загрузка реестра правил...
            </div>
          ) : filtered.length === 0 ? (
            <div className="p-8 text-center text-sm text-slate-500">
              По вашему запросу правила не найдены
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                    <th className="py-3 px-4 w-32">Код</th>
                    <th className="py-3 px-4 w-64">Раздел / Группа</th>
                    <th className="py-3 px-4">Содержание проверки</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-sm">
                  {filtered.map((rule) => (
                    <tr key={rule.code} className="hover:bg-slate-50/80">
                      <td className="py-3 px-4 align-top">
                        <span className="inline-block font-mono text-xs font-bold text-emerald-700 bg-emerald-50 border border-emerald-200/70 px-2 py-0.5 rounded-md">
                          {rule.code}
                        </span>
                      </td>
                      <td className="py-3 px-4 align-top">
                        <div className="text-xs font-semibold text-slate-800">
                          {rule.stage}
                        </div>
                        <div className="text-[11px] text-slate-500 mt-0.5">
                          {rule.group}
                        </div>
                      </td>
                      <td className="py-3 px-4 align-top text-xs text-slate-700 leading-relaxed">
                        {rule.name}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
