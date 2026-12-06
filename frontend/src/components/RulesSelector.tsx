"use client";

import { useMemo } from "react";
import { ChevronRight } from "lucide-react";
import type { AuditRule } from "@/lib/api";

interface Props {
  rules: AuditRule[];
  selected: string[];
  onChange: (codes: string[]) => void;
}

/**
 * Дерево чекбоксов: Этап → Группа → Проверка.
 * По умолчанию все правила отмечены (поведение как в /test-ui бэкенда).
 */
export function RulesSelector({ rules, selected, onChange }: Props) {
  const tree = useMemo(() => {
    const m = new Map<string, Map<string, AuditRule[]>>();
    for (const r of rules) {
      if (!m.has(r.stage)) m.set(r.stage, new Map());
      const g = m.get(r.stage)!;
      if (!g.has(r.group)) g.set(r.group, []);
      g.get(r.group)!.push(r);
    }
    return m;
  }, [rules]);

  const allCodes = useMemo(() => rules.map((r) => r.code), [rules]);
  const allSelected = selected.length === allCodes.length && allCodes.length > 0;

  const toggleAll = () => onChange(allSelected ? [] : allCodes);
  const toggle = (code: string) =>
    onChange(selected.includes(code) ? selected.filter((c) => c !== code) : [...selected, code]);

  const toggleGroup = (codes: string[]) => {
    const allIn = codes.every((c) => selected.includes(c));
    if (allIn) onChange(selected.filter((c) => !codes.includes(c)));
    else onChange([...new Set([...selected, ...codes])]);
  };

  if (rules.length === 0) {
    return (
      <p className="text-sm italic text-slate-500">
        Дополнительные правила пока не добавлены — выполнится только проверка XSD-схемы Минстроя.
      </p>
    );
  }

  return (
    <div className="space-y-3">
      <label className="flex items-center gap-2 text-sm font-medium text-slate-700">
        <input
          type="checkbox"
          checked={allSelected}
          onChange={toggleAll}
          className="size-4 rounded border-slate-300"
        />
        Выбрать / снять все ({rules.length})
      </label>

      <div className="max-h-72 overflow-y-auto rounded-lg border border-slate-200 bg-white p-3">
        {Array.from(tree.entries()).map(([stage, groups]) => (
          <div key={stage} className="mb-3 last:mb-0">
            <div className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1">
              {stage}
            </div>
            {Array.from(groups.entries()).map(([group, rs]) => {
              const codes = rs.map((r) => r.code);
              const allIn = codes.every((c) => selected.includes(c));
              return (
                <div key={group} className="ml-2 mb-2">
                  <label className="flex items-center gap-2 text-sm text-slate-700">
                    <input
                      type="checkbox"
                      checked={allIn}
                      onChange={() => toggleGroup(codes)}
                      className="size-4 rounded border-slate-300"
                    />
                    <ChevronRight className="size-3 text-slate-400" />
                    <span className="font-medium">{group}</span>
                  </label>
                  <ul className="ml-6 mt-1 space-y-1">
                    {rs.map((r) => (
                      <li key={r.code}>
                        <label className="flex items-start gap-2 text-sm text-slate-700">
                          <input
                            type="checkbox"
                            checked={selected.includes(r.code)}
                            onChange={() => toggle(r.code)}
                            className="mt-0.5 size-4 rounded border-slate-300"
                          />
                          <span>
                            <span className="font-mono text-xs text-slate-500">[{r.code}]</span>{" "}
                            {r.name}
                          </span>
                        </label>
                      </li>
                    ))}
                  </ul>
                </div>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}
