"use client";

import { useState } from "react";
import { ChevronDown, ChevronRight, FileCode } from "lucide-react";
import type { PackageDocument } from "@/lib/api";

function fmt(n: number | undefined): string {
  if (n === undefined || n === null || Number.isNaN(n)) return "—";
  return n.toLocaleString("ru-RU", { maximumFractionDigits: 2 });
}

export function DocumentsList({ documents }: { documents: PackageDocument[] }) {
  if (documents.length === 0) {
    return (
      <p className="text-sm italic text-slate-500">
        Документы не распознаны. Проверьте, что загружены файлы .gge / .gsfx корректной структуры.
      </p>
    );
  }

  return (
    <ul className="space-y-2">
      {documents.map((doc, i) => (
        <DocumentCard key={`${doc.filename}-${i}`} doc={doc} />
      ))}
    </ul>
  );
}

function DocumentCard({ doc }: { doc: PackageDocument }) {
  const [open, setOpen] = useState(false);
  const costs = doc.costs;
  const items = doc.items ?? [];

  return (
    <li className="rounded-lg border border-slate-200 bg-white">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left"
      >
        <span className="flex items-center gap-2 truncate text-sm">
          {open ? (
            <ChevronDown className="size-4 text-slate-400" />
          ) : (
            <ChevronRight className="size-4 text-slate-400" />
          )}
          <FileCode className="size-4 text-slate-400" />
          <span className="font-mono text-xs text-slate-500">{doc.doc_type}</span>
          {doc.method && (
            <span className="font-mono text-xs text-slate-400">({doc.method})</span>
          )}
          <span className="truncate font-medium text-slate-800">
            {doc.short_num || doc.full_num || doc.filename}
          </span>
          {doc.name && <span className="truncate text-slate-500">— {doc.name}</span>}
        </span>
        <span className="shrink-0 text-xs text-slate-400">
          {items.length} поз. {costs?.total !== undefined && `· ${fmt(costs.total)} тыс. руб.`}
        </span>
      </button>

      {open && (
        <div className="border-t border-slate-100 px-3 py-3 text-xs">
          <div className="mb-2 grid grid-cols-2 gap-x-6 gap-y-1 text-slate-600">
            <div><span className="text-slate-400">Файл:</span> {doc.filename}</div>
            {doc.full_num && <div><span className="text-slate-400">Полный номер:</span> {doc.full_num}</div>}
            {doc.reason && <div className="col-span-2"><span className="text-slate-400">Основание:</span> {doc.reason}</div>}
            {doc.price_level && (
              <div>
                <span className="text-slate-400">Уровень цен:</span>{" "}
                {doc.price_level === "base" ? "базисный" : "текущий"}
              </div>
            )}
          </div>

          {costs && (
            <div className="mb-3 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
              <CostCell label="Всего" value={costs.total} />
              <CostCell label="Строит." value={costs.building} />
              <CostCell label="Монтаж" value={costs.mounting} />
              <CostCell label="Оборуд." value={costs.equipment} />
              <CostCell label="Прочие" value={costs.other} />
              {costs.has_idle && <CostCell label="ПНР (вхолостую)" value={costs.idle_total} />}
            </div>
          )}

          {items.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse">
                <thead>
                  <tr className="text-left text-slate-500">
                    <th className="border-b border-slate-100 px-2 py-1">№</th>
                    <th className="border-b border-slate-100 px-2 py-1">Код</th>
                    <th className="border-b border-slate-100 px-2 py-1">Наименование</th>
                    <th className="border-b border-slate-100 px-2 py-1 text-right">Кол-во</th>
                    <th className="border-b border-slate-100 px-2 py-1">Ед.</th>
                    {doc.doc_type === "ЛСР" && (
                      <th className="border-b border-slate-100 px-2 py-1 text-right">Стоимость</th>
                    )}
                  </tr>
                </thead>
                <tbody>
                  {items.map((it, i) => (
                    <tr key={i} className="text-slate-700">
                      <td className="border-b border-slate-50 px-2 py-1">{it.num || i + 1}</td>
                      <td className="border-b border-slate-50 px-2 py-1 font-mono">{it.code || "—"}</td>
                      <td className="border-b border-slate-50 px-2 py-1">
                        {it.name || it.reason || "—"}
                      </td>
                      <td className="border-b border-slate-50 px-2 py-1 text-right">
                        {fmt(it.qty)}
                      </td>
                      <td className="border-b border-slate-50 px-2 py-1">{it.unit || "—"}</td>
                      {doc.doc_type === "ЛСР" && (
                        <td className="border-b border-slate-50 px-2 py-1 text-right">
                          {fmt(it.total_cur ?? it.total ?? it.total_base)}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </li>
  );
}

function CostCell({ label, value }: { label: string; value: number | undefined }) {
  return (
    <div className="rounded border border-slate-100 bg-slate-50 px-2 py-1">
      <div className="text-[10px] uppercase text-slate-400">{label}</div>
      <div className="font-medium text-slate-800">{fmt(value)} <span className="text-slate-400">тыс. руб.</span></div>
    </div>
  );
}
