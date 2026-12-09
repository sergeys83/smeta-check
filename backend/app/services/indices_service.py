import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Optional, Tuple
from lxml import etree

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DICT_ROOT = PROJECT_ROOT / "infra" / "dictionaries"
INDICES_DIR = DICT_ROOT / "indices"
SPLIT_FORMS_DIR = DICT_ROOT / "split-forms"
DB_INDICES_PATH = DICT_ROOT / "indices.db"


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _norm_code(code: str) -> str:
    c = str(code or "").strip()
    c = re.sub(r"^(?:ФСБЦ|ФСЭМ|ФССЦпг|ФССЦ|ТССЦпг|ТСЭМ|ТССЦ)[\s\-_:]+", "", c, flags=re.IGNORECASE)
    return c.strip()


def _extract_ksr_group(code: str) -> str:
    c = _norm_code(code)
    m = re.match(r"^(\d{2}\.\d+\.\d{2}\.\d{2})", c)
    return m.group(1) if m else ""


def _norm_region(reg: str) -> str:
    r = str(reg or "").strip()
    return r.zfill(2) if r.isdigit() else r


def init_indices_db() -> None:
    """Создает отдельную SQLite-базу indices.db для индексов Минстроя (indices/) и сплит-форм ФГИС ЦС (split-forms/)."""
    DB_INDICES_PATH.parent.mkdir(parents=True, exist_ok=True)
    INDICES_DIR.mkdir(parents=True, exist_ok=True)
    SPLIT_FORMS_DIR.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(DB_INDICES_PATH) as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS index_sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_type TEXT NOT NULL,
                folder TEXT NOT NULL,
                region_code TEXT DEFAULT '',
                period TEXT DEFAULT '',
                filename TEXT NOT NULL,
                records_count INTEGER DEFAULT 0,
                loaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(folder, filename)
            );

            CREATE TABLE IF NOT EXISTS split_resources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER NOT NULL,
                region_code TEXT NOT NULL,
                period TEXT NOT NULL,
                code TEXT NOT NULL,
                name TEXT DEFAULT '',
                unit TEXT DEFAULT '',
                price_base REAL DEFAULT 0.0,
                price_cur REAL DEFAULT 0.0,
                index_val REAL DEFAULT 0.0,
                gosr_code TEXT DEFAULT '',
                FOREIGN KEY (source_id) REFERENCES index_sources(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_split_res_lookup ON split_resources(region_code, period, code);

            CREATE TABLE IF NOT EXISTS split_gosr (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER NOT NULL,
                region_code TEXT NOT NULL,
                period TEXT NOT NULL,
                gosr_code TEXT NOT NULL,
                name TEXT DEFAULT '',
                index_val REAL DEFAULT 0.0,
                FOREIGN KEY (source_id) REFERENCES index_sources(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_split_gosr_lookup ON split_gosr(region_code, period, gosr_code);

            CREATE TABLE IF NOT EXISTS split_transport (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER NOT NULL,
                region_code TEXT NOT NULL,
                period TEXT NOT NULL,
                code TEXT NOT NULL,
                name TEXT DEFAULT '',
                price_cur REAL DEFAULT 0.0,
                index_val REAL DEFAULT 0.0,
                FOREIGN KEY (source_id) REFERENCES index_sources(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_split_tr_lookup ON split_transport(region_code, period, code);

            CREATE TABLE IF NOT EXISTS bim_indices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER NOT NULL,
                region_code TEXT NOT NULL,
                period TEXT NOT NULL,
                object_type TEXT NOT NULL DEFAULT 'default',
                smr REAL DEFAULT 0.0,
                ot REAL DEFAULT 0.0,
                em REAL DEFAULT 0.0,
                mat REAL DEFAULT 0.0,
                equip REAL DEFAULT 0.0,
                trans REAL DEFAULT 0.0,
                FOREIGN KEY (source_id) REFERENCES index_sources(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_bim_lookup ON bim_indices(region_code, period, object_type);
        """)


def _detect_reg_and_period(root: etree._Element, stem: str) -> Tuple[str, str]:
    def _t(xp: str) -> str:
        res = root.xpath(xp)
        if not res:
            return ""
        first = res[0]
        return (first.text or "").strip() if isinstance(first, etree._Element) else str(first).strip()

    reg = _norm_region(_t(".//*[local-name()='RegionCode']") or _t(".//*[local-name()='SubjectCode']"))
    quarter = _t(".//*[local-name()='Quarter']") or _t(".//*[local-name()='Period']")
    year = _t(".//*[local-name()='Year']")
    period = f"{year}-Q{quarter}" if year and quarter and len(quarter) == 1 else (quarter or year)

    if not reg:
        m = re.search(r"(\d{2})[_-](\d{4}[_-]Q?\d)", stem)
        if m:
            reg, period = _norm_region(m.group(1)), m.group(2).replace("_", "-")
    return reg, period


def index_split_xml(xml_path: Path, force: bool = False) -> int:
    """Потоково индексирует XML-файл сплит-формы ФГИС ЦС из infra/dictionaries/split-forms/ в indices.db."""
    init_indices_db()
    if not xml_path.exists():
        raise FileNotFoundError(f"Файл сплит-формы не найден: {xml_path}")
    fname = xml_path.name

    with sqlite3.connect(DB_INDICES_PATH) as conn:
        exists = conn.execute(
            "SELECT records_count FROM index_sources WHERE folder = 'split-forms' AND filename = ?",
            (fname,),
        ).fetchone()
        if exists and not force:
            return exists[0]
        if exists and force:
            conn.execute("DELETE FROM index_sources WHERE folder = 'split-forms' AND filename = ?", (fname,))

        root = etree.parse(str(xml_path)).getroot()
        reg, period = _detect_reg_and_period(root, xml_path.stem)
        if not reg:
            return 0

        cur = conn.execute(
            "INSERT INTO index_sources (source_type, folder, region_code, period, filename) VALUES (?, ?, ?, ?, ?)",
            ("split_xml", "split-forms", reg, period, fname),
        )
        source_id = cur.lastrowid

        res_batch = []
        gosr_batch = []
        tr_batch = []

        def _val(node: etree._Element, tag: str) -> str:
            res = node.xpath(f"./*[local-name()='{tag}']")
            sub = res[0] if res and isinstance(res[0], etree._Element) else None
            return (sub.text or "").strip() if sub is not None and sub.text else ""

        for r_node in root.xpath(".//*[local-name()='Resource' or local-name()='Material' or local-name()='Machine']"):
            code = _norm_code(_val(r_node, "Code"))
            if not code:
                continue
            p_cur = _flt(_val(r_node, "PriceCur") or _val(r_node, "Price"))
            p_base = _flt(_val(r_node, "PriceBase"))
            idx_v = _flt(_val(r_node, "Index"))
            g_code = _val(r_node, "GroupCode") or _extract_ksr_group(code)
            res_batch.append((
                source_id, reg, period, code,
                _val(r_node, "Name"), _val(r_node, "Unit"),
                p_base, p_cur, idx_v, g_code,
            ))

        for g_node in root.xpath(".//*[local-name()='GOSR'] | .//*[local-name()='ResourceGroup']"):
            g_code = _val(g_node, "Code")
            idx_v = _flt(_val(g_node, "Index"))
            if g_code:
                gosr_batch.append((source_id, reg, period, g_code, _val(g_node, "Name"), idx_v))

        for tr_node in root.xpath(".//*[local-name()='Transport'] | .//*[local-name()='Tariff']"):
            tr_code = _norm_code(_val(tr_node, "Code"))
            if tr_code:
                tr_batch.append((
                    source_id, reg, period, tr_code,
                    _val(tr_node, "Name"),
                    _flt(_val(tr_node, "PriceCur") or _val(tr_node, "Price")),
                    _flt(_val(tr_node, "Index")),
                ))

        if res_batch:
            conn.executemany(
                """INSERT INTO split_resources
                   (source_id, region_code, period, code, name, unit, price_base, price_cur, index_val, gosr_code)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                res_batch,
            )
        if gosr_batch:
            conn.executemany(
                """INSERT INTO split_gosr
                   (source_id, region_code, period, gosr_code, name, index_val)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                gosr_batch,
            )
        if tr_batch:
            conn.executemany(
                """INSERT INTO split_transport
                   (source_id, region_code, period, code, name, price_cur, index_val)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                tr_batch,
            )

        total = len(res_batch) + len(gosr_batch) + len(tr_batch)
        conn.execute("UPDATE index_sources SET records_count = ? WHERE id = ?", (total, source_id))
        return total


def index_bim_file(file_path: Path, force: bool = False) -> int:
    """Индексирует файл индексов Минстроя (.json или .xml) из infra/dictionaries/indices/ в indices.db."""
    init_indices_db()
    if not file_path.exists():
        raise FileNotFoundError(f"Файл индексов не найден: {file_path}")
    fname = file_path.name

    with sqlite3.connect(DB_INDICES_PATH) as conn:
        exists = conn.execute(
            "SELECT records_count FROM index_sources WHERE folder = 'indices' AND filename = ?",
            (fname,),
        ).fetchone()
        if exists and not force:
            return exists[0]
        if exists and force:
            conn.execute("DELETE FROM index_sources WHERE folder = 'indices' AND filename = ?", (fname,))

        batch = []
        if file_path.suffix.lower() == ".json":
            raw = json.loads(file_path.read_text(encoding="utf-8"))
            rows = raw if isinstance(raw, list) else raw.get("items", [])
            cur = conn.execute(
                "INSERT INTO index_sources (source_type, folder, filename) VALUES (?, ?, ?)",
                ("bim_json", "indices", fname),
            )
            source_id = cur.lastrowid
            for row in rows:
                reg = _norm_region(str(row.get("region") or row.get("region_code") or ""))
                per = str(row.get("period") or "").strip()
                obj = str(row.get("object_type") or "default").strip().lower()
                if reg and per:
                    batch.append((
                        source_id, reg, per, obj,
                        _flt(row.get("smr")),
                        _flt(row.get("ot")),
                        _flt(row.get("em")),
                        _flt(row.get("mat")),
                        _flt(row.get("equip")),
                        _flt(row.get("trans")),
                    ))
        else:
            root = etree.parse(str(file_path)).getroot()
            def_reg, def_per = _detect_reg_and_period(root, file_path.stem)
            cur = conn.execute(
                "INSERT INTO index_sources (source_type, folder, region_code, period, filename) VALUES (?, ?, ?, ?, ?)",
                ("bim_xml", "indices", def_reg, def_per, fname),
            )
            source_id = cur.lastrowid
            for item_node in root.xpath(".//*[local-name()='IndexItem' or local-name()='ObjectIndex' or local-name()='Row']"):
                def _v(tag: str) -> str:
                    res = item_node.xpath(f"./*[local-name()='{tag}']")
                    sub = res[0] if res and isinstance(res[0], etree._Element) else None
                    return (sub.text or "").strip() if sub is not None and sub.text else ""
                reg = _norm_region(_v("RegionCode") or def_reg)
                per = _v("Period") or def_per
                obj = (_v("ObjectType") or _v("Name") or "default").strip().lower()
                if reg and per:
                    batch.append((
                        source_id, reg, per, obj,
                        _flt(_v("SMR") or _v("Total")),
                        _flt(_v("OT") or _v("Salary")),
                        _flt(_v("EM") or _v("Machines")),
                        _flt(_v("Mat") or _v("Materials")),
                        _flt(_v("Equip") or _v("Equipment")),
                        _flt(_v("Trans") or _v("Transport")),
                    ))

        if batch:
            conn.executemany(
                """INSERT INTO bim_indices
                   (source_id, region_code, period, object_type, smr, ot, em, mat, equip, trans)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                batch,
            )
        conn.execute("UPDATE index_sources SET records_count = ? WHERE id = ?", (len(batch), source_id))
        return len(batch)


def index_all_indices_dir(force: bool = False) -> dict[str, int]:
    """Индексирует все файлы индексов Минстроя из infra/dictionaries/indices/."""
    init_indices_db()
    if not INDICES_DIR.exists():
        raise FileNotFoundError(f"Папка индексов не найдена: {INDICES_DIR}")
    stats: dict[str, int] = {}
    for fp in sorted(INDICES_DIR.iterdir()):
        if fp.is_file() and fp.suffix.lower() in (".json", ".xml"):
            stats[fp.name] = index_bim_file(fp, force=force)
    return stats


def index_all_split_forms(force: bool = False) -> dict[str, int]:
    """Индексирует все XML-файлы сплит-форм ФГИС ЦС из infra/dictionaries/split-forms/."""
    init_indices_db()
    if not SPLIT_FORMS_DIR.exists():
        raise FileNotFoundError(f"Папка сплит-форм не найдена: {SPLIT_FORMS_DIR}")
    stats: dict[str, int] = {}
    for fp in sorted(SPLIT_FORMS_DIR.glob("*.xml")):
        stats[fp.name] = index_split_xml(fp, force=force)
    return stats


def index_all_dictionaries_indices(force: bool = False) -> dict[str, dict[str, int]]:
    """Полная переиндексация обеих папок: indices/ и split-forms/."""
    return {
        "indices": index_all_indices_dir(force=force),
        "split-forms": index_all_split_forms(force=force),
    }


def _ensure_indices_ready() -> bool:
    """Автоматически доиндексирует новые файлы из indices/ и split-forms/ при первом обращении."""
    init_indices_db()
    ind_files = {p.name for p in INDICES_DIR.iterdir() if p.is_file() and p.suffix.lower() in (".json", ".xml")}
    spl_files = {p.name for p in SPLIT_FORMS_DIR.glob("*.xml")}

    with sqlite3.connect(DB_INDICES_PATH) as conn:
        known = {(r[0], r[1]) for r in conn.execute("SELECT folder, filename FROM index_sources").fetchall()}

    if any(("indices", fn) not in known for fn in ind_files):
        index_all_indices_dir(force=False)
    if any(("split-forms", fn) not in known for fn in spl_files):
        index_all_split_forms(force=False)
    return True


def find_split_resource(code: str, region_code: str, period: str = "") -> Optional[dict[str, Any]]:
    _ensure_indices_ready()
    reg = _norm_region(region_code)
    clean_code = _norm_code(code)
    if not reg or not clean_code:
        return None

    with sqlite3.connect(DB_INDICES_PATH) as conn:
        conn.row_factory = sqlite3.Row
        if period:
            row = conn.execute(
                "SELECT * FROM split_resources WHERE region_code = ? AND period = ? AND code = ? LIMIT 1",
                (reg, period.strip(), clean_code),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM split_resources WHERE region_code = ? AND code = ? ORDER BY period DESC LIMIT 1",
                (reg, clean_code),
            ).fetchone()
        return dict(row) if row else None


def find_split_gosr(gosr_code: str, region_code: str, period: str = "") -> Optional[dict[str, Any]]:
    _ensure_indices_ready()
    reg = _norm_region(region_code)
    g_code = str(gosr_code or "").strip()
    if not reg or not g_code:
        return None

    with sqlite3.connect(DB_INDICES_PATH) as conn:
        conn.row_factory = sqlite3.Row
        if period:
            row = conn.execute(
                "SELECT * FROM split_gosr WHERE region_code = ? AND period = ? AND gosr_code = ? LIMIT 1",
                (reg, period.strip(), g_code),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM split_gosr WHERE region_code = ? AND gosr_code = ? ORDER BY period DESC LIMIT 1",
                (reg, g_code),
            ).fetchone()
        return dict(row) if row else None


def find_split_transport(code: str, region_code: str, period: str = "") -> Optional[dict[str, Any]]:
    _ensure_indices_ready()
    reg = _norm_region(region_code)
    clean_code = _norm_code(code)
    if not reg or not clean_code:
        return None

    with sqlite3.connect(DB_INDICES_PATH) as conn:
        conn.row_factory = sqlite3.Row
        if period:
            row = conn.execute(
                "SELECT * FROM split_transport WHERE region_code = ? AND period = ? AND code = ? LIMIT 1",
                (reg, period.strip(), clean_code),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM split_transport WHERE region_code = ? AND code = ? ORDER BY period DESC LIMIT 1",
                (reg, clean_code),
            ).fetchone()
        return dict(row) if row else None


def has_split_for_region(region_code: str, period: str = "") -> bool:
    _ensure_indices_ready()
    reg = _norm_region(region_code)
    if not reg:
        return False
    with sqlite3.connect(DB_INDICES_PATH) as conn:
        if period:
            row = conn.execute(
                "SELECT 1 FROM index_sources WHERE folder = 'split-forms' AND region_code = ? AND period = ? LIMIT 1",
                (reg, period.strip()),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT 1 FROM index_sources WHERE folder = 'split-forms' AND region_code = ? LIMIT 1",
                (reg,),
            ).fetchone()
        return row is not None


def find_bim_indices(region_code: str, period: str, object_type: str = "") -> Optional[dict[str, Any]]:
    _ensure_indices_ready()
    reg = _norm_region(region_code)
    per = str(period or "").strip()
    obj = str(object_type or "").strip().lower()
    if not reg or not per:
        return None

    with sqlite3.connect(DB_INDICES_PATH) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM bim_indices WHERE region_code = ? AND period = ? AND object_type = ? LIMIT 1",
            (reg, per, obj),
        ).fetchone()
        if not row:
            row = conn.execute(
                "SELECT * FROM bim_indices WHERE region_code = ? AND period = ? AND object_type = 'default' LIMIT 1",
                (reg, per),
            ).fetchone()
        return dict(row) if row else None
