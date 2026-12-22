"use client";

import { Fragment, useMemo, useState } from "react";
import { ChevronDown, ChevronRight, FileText } from "lucide-react";
import type { KacOffer, PackageDocument } from "@/lib/api";

/* ============ Экранная форма КАЦ (MarketAnalysis-4_02) ============
   Соответствует рекомендуемому образцу формы конъюнктурного анализа
   по Методике, утв. приказом Минстроя России от 04.08.2020 № 421/пр. */

function fmt(v?: number | null, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return v.toLocaleString("ru-RU", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function fmtInt(v?: number | null): string {
  if (v === null || v === undefined) return "—";
  return v.toLocaleString("ru-RU");
}

function costPair(p?: { percent?: number; price?: number }): string {
  if (!p || (p.percent === undefined && p.price === undefined)) return "—";
  const parts: string[] = [];
  if (p.percent !== undefined && p.percent !== null) parts.push(`${fmt(p.percent)}%`);
  if (p.price) parts.push(`${fmt(p.price)} руб.`);
  return parts.length ? parts.join(" / ") : "—";
}

const STATUS_LABELS: Record<string, string> = {
  "1": "производитель",
  "2": "поставщик",
};

function offerDate(off: KacOffer): string {
  if (off.offer_date) return off.offer_date;
  if (off.offer_date_quarter) return off.offer_date_quarter;
  return "—";
}

function HeaderCard({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
      <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-1 text-sm text-slate-900">{children}</div>
    </div>
  );
}

function OfferRow({ off }: { off: KacOffer }) {
  const [expanded, setExpanded] = useState(false);
  const extras =
    (off.expenses?.length ?? 0) > 0 ||
    !!off.offer_unit_formula ||
    !!off.delivery_terms_code ||
    !!off.deflation_coefficient;

  return (
    <>
      <tr
        className={`border-b border-slate-100 text-sm ${
          off.is_winner ? "bg-emerald-50/60" : "bg-white"
        }`}
      >
        <td className="px-2 py-1.5 align-top font-semibold text-slate-700">{off.offer_num || "—"}</td>
        <td className="px-2 py-1.5 align-top">
          {off.is_winner && (
            <span className="mr-1.5 inline-block rounded bg-emerald-600 px-1.5 py-0.5 text-[10px] font-bold uppercase text-white">
              Победитель
            </span>
          )}
          <span className="font-medium text-slate-900">{off.company_name || "—"}</span>
          {(off.inn || off.kpp) && (
            <div className="text-xs text-slate-500">
              ИНН {off.inn || "—"}
              {off.kpp ? `, КПП ${off.kpp}` : ""}
              {off.status ? ` (${STATUS_LABELS[off.status] || off.status})` : ""}
            </div>
          )}
          {(off.store_place || off.company_region) && (
            <div className="text-xs text-slate-500">
              {[off.store_place, off.company_region].filter(Boolean).join(", ")}
            </div>
          )}
        </td>
        <td className="px-2 py-1.5 align-top text-xs text-slate-600">
          <div className="font-mono">{off.offer_code || "—"}</div>
          <div className="mt-0.5">{off.offer_name || ""}</div>
        </td>
        <td className="px-2 py-1.5 align-top text-slate-600">{off.offer_unit || "—"}</td>
        <td className="px-2 py-1.5 align-top text-slate-600">{offerDate(off)}</td>
        <td className="px-2 py-1.5 align-top text-right tabular-nums">{fmt(off.offer_with_vat)}</td>
        <td className="px-2 py-1.5 align-top text-right tabular-nums text-slate-500">
          {off.percent_vat ? `${fmt(off.percent_vat)}%` : "—"}
        </td>
        <td className="px-2 py-1.5 align-top text-right tabular-nums">{fmt(off.offer_without_vat)}</td>
        <td className="px-2 py-1.5 align-top text-right tabular-nums">{fmt(off.offer_unit_without_vat)}</td>
        <td className="px-2 py-1.5 align-top text-right tabular-nums">
          {costPair(off.transportation)}
        </td>
        <td className="px-2 py-1.5 align-top text-right tabular-nums">{costPair(off.storage)}</td>
        <td className="px-2 py-1.5 align-top text-right font-semibold tabular-nums text-slate-900">
          {fmt(off.estimate_without_vat)}
        </td>
        <td className="px-2 py-1.5 align-top">
          {(off.link_details?.length ?? 0) > 0 || (off.link_files?.length ?? 0) > 0 ? (
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700 hover:underline"
            >
              <FileText className="h-3.5 w-3.5" />
              {expanded ? "скрыть" : "файлы"}
            </button>
          ) : (
            <span className="text-xs text-slate-400">—</span>
          )}
        </td>
      </tr>
      {expanded && (
        <tr className="border-b border-slate-100 bg-slate-50/80">
          <td colSpan={13} className="px-4 py-2">
            <div className="space-y-1 text-xs text-slate-700">
              {(off.link_details?.length ?? 0) > 0
                ? off.link_details!.map((l, i) => (
                    <div key={i} className="flex items-center gap-2">
                      <FileText className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                      <span className="font-medium">{l.file}</span>
                      {l.page && <span className="text-slate-500">стр. {l.page}</span>}
                    </div>
                  ))
                : (off.link_files ?? []).map((f, i) => (
                    <div key={i} className="flex items-center gap-2">
                      <FileText className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                      <span className="font-medium">{f}</span>
                    </div>
                  ))}
              {off.deflation_coefficient ? (
                <div>Индекс дефлятора / индекс по ГОСР: {fmt(off.deflation_coefficient, 4)}</div>
              ) : null}
              {off.delivery_terms_code ? <div>Код франко: {off.delivery_terms_code}</div> : null}
              {off.offer_unit_formula ? <div>Формула расчёта цены за ед.: {off.offer_unit_formula}</div> : null}
              {(off.expenses ?? []).map((ex, i) => (
                <div key={i}>
                  Доп. затраты №{ex.num}: {ex.type || "—"} —{" "}
                  {ex.price ? `${fmt(ex.price)} руб.` : ""}{" "}
                  {ex.percent ? `${fmt(ex.percent)}%` : ""}
                </div>
              ))}
              {off.expenses_total ? (
                <div>Итого доп. затраты без НДС: {fmt(off.expenses_total)} руб.</div>
              ) : null}
              {!extras && (off.link_details?.length ?? 0) === 0 && (
                <span className="text-slate-400">Дополнительных данных нет</span>
              )}
            </div>
          </td>
        </tr>
      )}
    </>
  );
}

function ItemRow({ item }: { item: PackageDocument["items"] extends (infer U)[] | undefined ? U : never }) {
  const [open, setOpen] = useState(false);
  const offers = (item.offers ?? []) as KacOffer[];
  const winner = item.winner_offer as KacOffer | null | undefined;

  return (
    <>
      <tr className="border-b border-slate-100 text-sm hover:bg-slate-50/70">
        <td className="px-2 py-1.5 align-top font-semibold text-slate-700">{item.num || "—"}</td>
        <td className="px-2 py-1.5 align-top">
          <div className="text-slate-900">{item.name || "—"}</div>
          <div className="text-xs text-slate-500">
            {[item.res_type, item.unit].filter(Boolean).join(" · ")}
          </div>
        </td>
        <td className="px-2 py-1.5 align-top text-center tabular-nums">{offers.length || item.offers_count || 0}</td>
        <td className="px-2 py-1.5 align-top text-right tabular-nums">
          {winner?.estimate_without_vat ? (
            <>
              <div className="font-semibold text-emerald-700">{fmt(winner.estimate_without_vat)}</div>
              <div className="text-xs text-slate-500">{winner.company_name || ""}</div>
            </>
          ) : (
            "—"
          )}
        </td>
        <td className="px-2 py-1.5 align-top text-right">
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50"
          >
            {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
            КП
          </button>
        </td>
      </tr>
      {open && offers.length > 0 && (
        <tr>
          <td colSpan={5} className="bg-slate-50/60 px-3 py-2">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                  <th className="px-2 py-1 w-10">№ КП</th>
                  <th className="px-2 py-1 w-56">Поставщик</th>
                  <th className="px-2 py-1">Ресурс по КП</th>
                  <th className="px-2 py-1 w-12">Ед.</th>
                  <th className="px-2 py-1 w-24">Дата КП</th>
                  <th className="px-2 py-1 text-right w-24">С НДС</th>
                  <th className="px-2 py-1 text-right w-16">НДС</th>
                  <th className="px-2 py-1 text-right w-24">Без НДС</th>
                  <th className="px-2 py-1 text-right w-24">Цена за ед.</th>
                  <th className="px-2 py-1 text-right w-28">Перевозка</th>
                  <th className="px-2 py-1 text-right w-28">ЗСР</th>
                  <th className="px-2 py-1 text-right w-28">Сметная</th>
                  <th className="px-2 py-1 w-20">Обосн.</th>
                </tr>
              </thead>
              <tbody>
                {offers.map((off, i) => (
                  <OfferRow key={i} off={off} />
                ))}
              </tbody>
            </table>
          </td>
        </tr>
      )}
    </>
  );
}

export function KacView({ doc }: { doc: PackageDocument }) {
  const items = doc.items ?? [];

  // Группировка позиций по разделам (Sections/Section из XSD 4.02).
  const groups = useMemo(() => {
    const map = new Map<string, { num: string; name: string; items: typeof items }>();
    for (const it of items) {
      const key = it.section_num || "";
      if (!map.has(key)) {
        map.set(key, { num: key, name: it.section_name || "", items: [] });
      }
      map.get(key)!.items.push(it);
    }
    return Array.from(map.values());
  }, [items]);

  const totalOffers = items.reduce((s, it) => s + (it.offers?.length ?? it.offers_count ?? 0), 0);
  const pl = doc.ka_price_level;
  const region = doc.ka_region;
  const legal = doc.ka_legal;

  return (
    <div className="mt-4 space-y-4">
      {/* Шапка формы */}
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
        <HeaderCard label="Уровень цен">
          {pl && (pl.year || pl.quarter)
            ? [pl.year && `${pl.year} год`, pl.quarter && `${pl.quarter} квартал`, pl.month, pl.day]
                .filter(Boolean)
                .join(", ")
            : doc.price_date || "—"}
          {pl?.note && <div className="text-xs text-slate-500">{pl.note}</div>}
        </HeaderCard>
        <HeaderCard label="Регион объекта">
          {region
            ? [
                region.state,
                region.region_code && region.region_name
                  ? `${region.region_code} — ${region.region_name}`
                  : region.region_name || region.region_code,
                region.sub_region_name &&
                  `подрайон: ${region.sub_region_code ? `${region.sub_region_code} — ` : ""}${region.sub_region_name}`,
              ]
                .filter(Boolean)
                .join(", ") || "—"
            : "—"}
        </HeaderCard>
        <HeaderCard label="Нормативная база">
          {legal ? (
            <>
              <div>{legal.type || "—"}</div>
              <div className="text-xs text-slate-500">
                {[legal.orders, legal.num && `№ ${legal.num}`, legal.date].filter(Boolean).join(" · ")}
              </div>
            </>
          ) : (
            "—"
          )}
        </HeaderCard>
        <HeaderCard label="Показатели">
          <div>
            позиций: <b>{items.length}</b>, предложений: <b>{fmtInt(totalOffers)}</b>
          </div>
          {(doc.signatories?.length ?? 0) > 0 && (
            <div className="mt-1 text-xs text-slate-500">
              Подписали:{" "}
              {doc
                .signatories!.map((s) => s.fio)
                .filter(Boolean)
                .join(", ")}
            </div>
          )}
        </HeaderCard>
      </div>

      {/* Таблица позиций по разделам */}
      {groups.map((g, gi) => (
        <div key={gi} className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="border-b border-slate-100 bg-slate-50 px-4 py-2 text-sm font-semibold text-slate-700">
            {g.num
              ? g.name && g.name !== `Раздел ${g.num}`
                ? g.name
                : `Раздел ${g.num}`
              : g.name || "Позиции"}{" "}
            <span className="font-normal text-slate-400">({g.items.length})</span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                  <th className="px-2 py-2 w-12">№</th>
                  <th className="px-2 py-2">Наименование ресурса</th>
                  <th className="px-2 py-2 text-center w-20">КП</th>
                  <th className="px-2 py-2 text-right w-56">Сметная цена победителя, руб. без НДС</th>
                  <th className="px-2 py-2 w-16"> </th>
                </tr>
              </thead>
              <tbody>
                {g.items.map((it, i) => (
                  <ItemRow key={i} item={it} />
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}
    </div>
  );
}
