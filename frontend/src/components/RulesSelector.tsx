"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import type { AuditRule } from "@/lib/api";

interface RulesSelectorProps {
  rules: AuditRule[];
  selected: string[];
  onChange: (next: string[]) => void;
}

export function RulesSelector({
  rules,
  selected,
  onChange,
}: RulesSelectorProps) {
  const [search, setSearch] = useState("");
  const [openStages, setOpenStages] = useState<Record<string, boolean>>({});

  const selectedSet = useMemo(() => new Set(selected), [selected]);

  const grouped = useMemo(() => {
    const q = search.trim().toLowerCase();
    const filtered = q
      ? rules.filter(
          (r) =>
            r.code.toLowerCase().includes(q) ||
            r.name.toLowerCase().includes(q) ||
            (r.group || "").toLowerCase().includes(q)
        )
      : rules;

    const map = new Map<string, Map<string, AuditRule[]>>();
    for (const r of filtered) {
      const stage = r.stage || "Общие проверки";
      const group = r.group || "Базовые правила";
      if (!map.has(stage)) map.set(stage, new Map());
      const gMap = map.get(stage)!;
      if (!gMap.has(group)) gMap.set(group, []);
      gMap.get(group)!.push(r);
    }
    return map;
  }, [rules, search]);

  const toggleStageOpen = (stage: string) => {
    setOpenStages((prev) => ({ ...prev, [stage]: !prev[stage] }));
  };

  const toggleRule = (code: string) => {
    const next = new Set(selectedSet);
    if (next.has(code)) next.delete(code);
    else next.add(code);
    onChange(Array.from(next));
  };

  const toggleMany = (codes: string[], checkAll: boolean) => {
    const next = new Set(selectedSet);
    for (const c of codes) {
      if (checkAll) next.add(c);
      else next.delete(c);
    }
    onChange(Array.from(next));
  };

  const applyPreset = (type: "all" | "none" | "critical" | "no_kac") => {
    if (type === "all") {
      onChange(rules.map((r) => r.code));
    } else if (type === "none") {
      onChange([]);
    } else if (type === "critical") {
      onChange(
        rules
          .filter(
            (r) =>
              r.code.startsWith("CALC-") ||
              r.code.startsWith("CC-") ||
              r.code.startsWith("BASE-01") ||
              r.code.startsWith("BASE-02")
          )
          .map((r) => r.code)
      );
    } else if (type === "no_kac") {
      onChange(
        rules
          .filter((r) => !r.code.startsWith("KAC-") && !r.code.startsWith("TC-"))
          .map((r) => r.code)
      );
    }
  };

  return (
    <div className="space-y-2.5">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] text-slate-500">
          Выбрано: <b className="text-slate-800">{selected.length}</b> из {rules.length}
        </span>
        <Link
          href="/rules"
          target="_blank"
          className="text-[11px] font-semibold text-emerald-700 hover:underline"
        >
          Реестр правил ↗
        </Link>
      </div>

      {/* Поиск */}
      <div className="relative">
        <input
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Поиск по коду (BASE-02) или тексту..."
          className="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs text-slate-800 placeholder:text-slate-400 focus:bg-white focus:border-emerald-500 focus:outline-none"
        />
        {search && (
          <button
            type="button"
            onClick={() => setSearch("")}
            className="absolute right-2 top-1.5 text-xs text-slate-400 hover:text-slate-600"
          >
            ✕
          </button>
        )}
      </div>

      {/* Быстрые пресеты */}
      <div className="flex flex-wrap gap-1.5">
        <button
          type="button"
          onClick={() => applyPreset("all")}
          className="px-2 py-1 text-[11px] font-medium rounded-md bg-emerald-50 text-emerald-700 hover:bg-emerald-100 border border-emerald-200"
        >
          Все ({rules.length})
        </button>
        <button
          type="button"
          onClick={() => applyPreset("critical")}
          className="px-2 py-1 text-[11px] font-medium rounded-md bg-slate-100 text-slate-700 hover:bg-slate-200"
        >
          Расчёты и итоги
        </button>
        <button
          type="button"
          onClick={() => applyPreset("no_kac")}
          className="px-2 py-1 text-[11px] font-medium rounded-md bg-slate-100 text-slate-700 hover:bg-slate-200"
        >
          Без КАЦ/ТЦ
        </button>
        <button
          type="button"
          onClick={() => applyPreset("none")}
          className="px-2 py-1 text-[11px] font-medium rounded-md bg-slate-100 text-slate-500 hover:bg-slate-200"
        >
          Снять все
        </button>
      </div>

      {/* Аккордеон этапов */}
      <div className="space-y-2 max-h-[380px] overflow-y-auto pr-1">
        {Array.from(grouped.entries()).map(([stage, groupsMap]) => {
          const stageRules = Array.from(groupsMap.values()).flat();
          const selectedCount = stageRules.filter((r) => selectedSet.has(r.code)).length;
          const allStageSelected =
            selectedCount === stageRules.length && stageRules.length > 0;
          const isOpen = Boolean(search.trim()) || Boolean(openStages[stage]);

          return (
            <div
              key={stage}
              className="rounded-lg border border-slate-200 bg-slate-50/50 overflow-hidden"
            >
              <div className="flex items-center justify-between px-2.5 py-2 bg-slate-100/80 hover:bg-slate-100">
                <button
                  type="button"
                  onClick={() => toggleStageOpen(stage)}
                  className="flex items-center gap-1.5 text-left flex-1 min-w-0"
                >
                  <span className="text-[10px] text-slate-500">
                    {isOpen ? "▼" : "▶"}
                  </span>
                  <span className="text-xs font-semibold text-slate-800 truncate">
                    {stage}
                  </span>
                </button>
                <div className="flex items-center gap-2 shrink-0">
                  <span
                    className={`text-[10px] font-medium px-1.5 py-0.5 rounded ${
                      selectedCount > 0
                        ? "bg-emerald-100 text-emerald-800"
                        : "bg-slate-200 text-slate-600"
                    }`}
                  >
                    {selectedCount}/{stageRules.length}
                  </span>
                  <input
                    type="checkbox"
                    checked={allStageSelected}
                    onChange={(e) =>
                      toggleMany(
                        stageRules.map((r) => r.code),
                        e.target.checked
                      )
                    }
                    title="Выбрать весь этап"
                    className="rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
                  />
                </div>
              </div>

              {isOpen && (
                <div className="p-2.5 space-y-3 bg-white">
                  {Array.from(groupsMap.entries()).map(([groupName, groupRules]) => (
                    <div key={groupName} className="space-y-1.5">
                      <div className="text-[11px] font-semibold text-slate-600 border-b border-slate-100 pb-1">
                        {groupName}
                      </div>
                      <div className="space-y-1">
                        {groupRules.map((rule) => (
                          <label
                            key={rule.code}
                            className="flex items-start gap-2 py-0.5 px-1 rounded hover:bg-slate-50 cursor-pointer"
                          >
                            <input
                              type="checkbox"
                              checked={selectedSet.has(rule.code)}
                              onChange={() => toggleRule(rule.code)}
                              className="mt-0.5 rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
                            />
                            <span className="text-[11px] leading-snug text-slate-700">
                              <span className="inline-block font-mono text-[10px] font-semibold text-emerald-700 bg-emerald-50 px-1 rounded mr-1.5">
                                {rule.code}
                              </span>
                              {rule.name}
                            </span>
                          </label>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

export default RulesSelector;
