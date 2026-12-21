import type { PackageDocument } from "@/lib/api";

export type ChangeKind = "add" | "exclude" | "regular";

export interface DocTreeDoc extends PackageDocument {
  _idx: number;
  changeKind: ChangeKind;
}

export interface DocNode {
  doc: DocTreeDoc;
  children: DocNode[];
}

export function detectChangeKind(doc: PackageDocument): ChangeKind {
  const raw = `${doc.short_num || ""} ${doc.full_num || ""} ${doc.name || ""} ${doc.filename || ""}`.toLowerCase();
  if (/(?:^|[\s(._-])искл(?:[\s)._-]|$)/i.test(raw) || raw.includes("исключ")) {
    return "exclude";
  }
  if (/(?:^|[\s(._-])(?:доб|доп)(?:[\s)._-]|$)/i.test(raw) || raw.includes("добавл")) {
    return "add";
  }
  return "regular";
}

export function extractBasePrefix(num: string, segments = 2): string {
  const cleaned = num
    .replace(/\(.*?\)/g, "")
    .replace(/^(?:ОСР|ЛСР|ССРСС|ОС|ЛС|ССР)[-\s_]*/i, "")
    .trim();
  const parts = cleaned.split("-").filter(Boolean);
  return parts.slice(0, segments).join("-");
}

function byNumberAndKind(a: DocTreeDoc, b: DocTreeDoc): number {
  const numCmp = (a.short_num || a.full_num || a.filename).localeCompare(
    b.short_num || b.full_num || b.filename,
    "ru",
    { numeric: true }
  );
  if (numCmp !== 0) return numCmp;
  const order: Record<ChangeKind, number> = { regular: 0, add: 1, exclude: 2 };
  return order[a.changeKind] - order[b.changeKind];
}

export function buildDocNodes(documents: PackageDocument[]): DocNode[] {
  const docs: DocTreeDoc[] = documents.map((d, i) => ({
    ...d,
    _idx: i,
    changeKind: detectChangeKind(d),
  }));

  const byType = (t: string) => docs.filter((d) => d.doc_type === t);
  const leaf = (d: DocTreeDoc): DocNode => ({ doc: d, children: [] });

  const lsrDocs = byType("ЛСР");
  const osrDocs = byType("ОСР").sort(byNumberAndKind);
  const ssrssDocs = byType("ССРСС").sort(byNumberAndKind);
  const kaDocs = byType("КА").sort(byNumberAndKind);
  const vorDocs = byType("ВОР").sort(byNumberAndKind);
  const pzProjectDocs = byType("ПЗ проектная").sort(byNumberAndKind);
  const pzEstimateDocs = byType("ПЗ сметная").sort(byNumberAndKind);

  const attachedLsrIndices = new Set<number>();

  const nodes: DocNode[] = [];
  for (const d of pzProjectDocs) nodes.push(leaf(d));
  for (const d of ssrssDocs) nodes.push(leaf(d));

  for (const o of osrDocs) {
    const osrPrefix = extractBasePrefix(o.short_num || o.full_num || o.filename, 2);
    const children = lsrDocs
      .filter((l) => {
        if (attachedLsrIndices.has(l._idx)) return false;
        const lsrPrefix = extractBasePrefix(l.short_num || l.full_num || l.filename, 2);
        if (!osrPrefix || lsrPrefix !== osrPrefix) return false;
        return l.changeKind === o.changeKind;
      })
      .sort(byNumberAndKind);

    for (const c of children) {
      attachedLsrIndices.add(c._idx);
    }
    nodes.push({ doc: o, children: children.map(leaf) });
  }

  const orphanLsr = lsrDocs
    .filter((l) => !attachedLsrIndices.has(l._idx))
    .sort(byNumberAndKind);

  for (const d of kaDocs) nodes.push(leaf(d));
  for (const d of vorDocs) nodes.push(leaf(d));
  for (const d of orphanLsr) nodes.push(leaf(d));
  for (const d of pzEstimateDocs) nodes.push(leaf(d));

  return nodes;
}
