import type { PackageDocument } from "@/lib/api";

export type ChangeKind = "add" | "exclude" | "regular";

export type DocTreeDoc = PackageDocument & {
  _idx: number;
  key: string;
  changeKind?: ChangeKind;
};

export interface DocNode {
  doc: DocTreeDoc;
  children: DocNode[];
}

export function detectChangeKind(doc: Partial<PackageDocument>): ChangeKind {
  const raw = `${doc.filename ?? ""} ${doc.full_num ?? ""} ${doc.name ?? ""}`.toLowerCase();
  if (/(?:^|[\s(._-])искл(?:[\s)._-]|$)|исключ/.test(raw)) return "exclude";
  if (/(?:^|[\s(._-])(?:доб|доп)(?:[\s)._-]|$)|добавл/.test(raw)) return "add";
  return "regular";
}

function numPrefix(doc: DocTreeDoc): string {
  const raw = (doc.short_num || doc.full_num || "").trim();
  const m = raw.match(/\d{2}(?:-\d{2})+/);
  return m ? m[0] : raw;
}

function byNumber(a: DocTreeDoc, b: DocTreeDoc): number {
  const pa = numPrefix(a);
  const pb = numPrefix(b);
  const cmp = pa.localeCompare(pb, "ru", { numeric: true });
  if (cmp !== 0) return cmp;
  return (a.filename || "").localeCompare(b.filename || "", "ru", { numeric: true });
}

export function buildDocNodes(rawDocs: PackageDocument[]): DocNode[] {
  const docs: DocTreeDoc[] = rawDocs.map((d, _idx) => ({
    ...d,
    _idx,
    key: `${d.filename}::${_idx}`,
    changeKind: detectChangeKind(d),
  }));

  const ssrss = docs.filter((d) => d.doc_type === "ССРСС").sort(byNumber);
  const osrList = docs.filter((d) => d.doc_type === "ОСР").sort(byNumber);
  const lsrList = docs.filter((d) => d.doc_type === "ЛСР").sort(byNumber);
  const pz = docs.filter((d) => d.doc_type === "ПЗ сметная").sort(byNumber);
  const ka = docs.filter((d) => d.doc_type === "КА").sort(byNumber);
  const vor = docs.filter((d) => d.doc_type === "ВОР").sort(byNumber);
  const other = docs
    .filter(
      (d) =>
        d.doc_type !== "ССРСС" &&
        d.doc_type !== "ОСР" &&
        d.doc_type !== "ЛСР" &&
        d.doc_type !== "ПЗ сметная" &&
        d.doc_type !== "КА" &&
        d.doc_type !== "ВОР"
    )
    .sort(byNumber);

  const attachedLsr = new Set<string>();
  const osrNodes: DocNode[] = osrList.map((osr) => {
    const osrPref = numPrefix(osr);
    const osrKind = osr.changeKind ?? "regular";
    const children: DocNode[] = [];
    for (const lsr of lsrList) {
      if (attachedLsr.has(lsr.key)) continue;
      const lsrPref = numPrefix(lsr);
      const lsrKind = lsr.changeKind ?? "regular";
      if (!osrPref || !(lsrPref === osrPref || lsrPref.startsWith(osrPref + "-"))) {
        continue;
      }
      if (osrKind !== "regular" || lsrKind !== "regular") {
        if (osrKind !== lsrKind) continue;
      }
      attachedLsr.add(lsr.key);
      children.push({ doc: lsr, children: [] });
    }
    return { doc: osr, children };
  });

  const standaloneLsrNodes: DocNode[] = lsrList
    .filter((l) => !attachedLsr.has(l.key))
    .map((l) => ({ doc: l, children: [] }));

  const flat = (list: DocTreeDoc[]): DocNode[] =>
    list.map((doc) => ({ doc, children: [] }));

  const children: DocNode[] = [
    ...osrNodes,
    ...standaloneLsrNodes,
    ...flat(pz),
    ...flat(ka),
    ...flat(vor),
    ...flat(other),
  ];

  if (ssrss.length === 0) {
    return children;
  }

  return [
    { doc: ssrss[0], children },
    ...ssrss.slice(1).map((doc) => ({ doc, children: [] })),
  ];
}
