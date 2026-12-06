/**
 * Справочная система: поиск по ФСНБ, ТСН, индексам, НЦС.
 */
"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

export default function ReferencePage() {
  const [tab, setTab] = useState<"fsnb" | "tsn" | "indices" | "ncs">("fsnb");
  const [search, setSearch] = useState("");

  const { data: items = [] } = useQuery({
    queryKey: ["fsnb", search],
    queryFn: () => api.searchFsnb(search),
  });

  return (
    <div className="p-8 max-w-6xl mx-auto">
      <h1 className="text-2xl font-bold text-slate-900 mb-4">Справочная система</h1>
      <div className="flex gap-2 mb-4">
        {(["fsnb", "tsn", "indices", "ncs"] as const).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`px-4 py-2 text-sm font-medium rounded ${
              tab === t ? "bg-emerald-600 text-white" : "bg-white border border-slate-200 text-slate-600"
            }`}
          >
            {t.toUpperCase()}
          </button>
        ))}
      </div>
      <input
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        placeholder="Поиск по шифру или наименованию..."
        className="w-full px-4 py-2 border border-slate-200 rounded mb-4"
      />
      <div className="bg-white border border-slate-200 rounded overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-xs text-slate-500">
            <tr>
              <th className="p-2 text-left">Шифр</th>
              <th className="p-2 text-left">Наименование</th>
              <th className="p-2 text-left">Глава</th>
              <th className="p-2 text-left">Ед.</th>
              <th className="p-2 text-right">Базисная стоимость</th>
            </tr>
          </thead>
          <tbody>
            {items.map((i) => (
              <tr key={i.id} className="border-t border-slate-100">
                <td className="p-2 font-mono text-emerald-700">{i.code}</td>
                <td className="p-2 text-slate-800">{i.name}</td>
                <td className="p-2 text-slate-500">{i.chapter}</td>
                <td className="p-2 text-slate-600">{i.unit}</td>
                <td className="p-2 text-right tabular-nums">{i.base_cost.toFixed(2)} руб.</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
