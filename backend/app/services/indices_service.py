from functools import lru_cache
import json
import logging
import re
import sqlite3
from pathlib import Path
from typing import Any, Optional, Tuple
from lxml import etree
import csv
import io
import zipfile
import threading

_INDICES_LOCK = threading.Lock()

logger = logging.getLogger(__name__)

SPLIT_EXTS = (".xlsx", ".csv")
_MAX_XLSX_UNCOMPRESSED_BYTES = 250 * 1024 * 1024  # 250 МБ лимит на распакованный xlsx
_SAFE_XML_PARSER = etree.XMLParser(
    resolve_entities=False,
    no_network=True,
    dtd_validation=False,
    load_dtd=False,
    huge_tree=False,
)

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



def _resolve_subject_code_by_name(subject_name: str, filename_stem: str = "") -> str:
    """Находит двухзначный код субъекта РФ по названию региона (через price_zone_service)."""
    clean_target = re.sub(r"\s+", " ", (subject_name or "").strip().lower()).replace("ё", "е")
    clean_stem = re.sub(r"[_\-\s]+", " ", (filename_stem or "").strip().lower()).replace("ё", "е")
    try:
        from app.services.price_zone_service import get_price_zones_data
        zones = get_price_zones_data().get("all_zones", [])
        for z in zones:
            s_code = _norm_region(z.get("subject_code", ""))
            s_name = re.sub(r"\s+", " ", str(z.get("subject_name") or "").strip().lower()).replace("ё", "е")
            if s_name and (s_name in clean_target or clean_target in s_name or s_name in clean_stem):
                return s_code
    except Exception:
        pass
    m_code = re.search(r"(?:^|[^\d])(\d{2})(?:[^\d]|$)", filename_stem)
    return _norm_region(m_code.group(1)) if m_code else ""


def _read_xlsx_rows(xlsx_path: Path) -> list[list[str]]:
    """Читает все строки первого листа .xlsx с защитой от Zip-бомб и XXE."""
    rows_out: list[list[str]] = []
    with zipfile.ZipFile(xlsx_path, "r") as zf:
        total_uncompressed = sum(info.file_size for info in zf.infolist())
        if total_uncompressed > _MAX_XLSX_UNCOMPRESSED_BYTES:
            raise ValueError(
                f"Архив .xlsx превышает допустимый размер после распаковки ({total_uncompressed // (1024 * 1024)} МБ)"
            )

        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            ss_root = etree.fromstring(zf.read("xl/sharedStrings.xml"), parser=_SAFE_XML_PARSER)
            for si in ss_root.xpath("./*[local-name()='si']"):
                parts = [t.text or "" for t in si.xpath(".//*[local-name()='t']")]
                shared.append("".join(parts))

        sheet_names = sorted(n for n in zf.namelist() if re.match(r"^xl/worksheets/sheet\d+\.xml$", n))
        if not sheet_names:
            return rows_out

        ws_root = etree.fromstring(zf.read(sheet_names[0]), parser=_SAFE_XML_PARSER)

        for row_el in ws_root.xpath(".//*[local-name()='sheetData']/*[local-name()='row']"):
            row_cells: dict[int, str] = {}
            max_col = -1
            for c_el in row_el.xpath("./*[local-name()='c']"):
                ref = c_el.get("r") or ""
                col_letters = re.sub(r"\d+", "", ref)
                col_idx = 0
                for ch in col_letters:
                    col_idx = col_idx * 26 + (ord(ch.upper()) - ord("A") + 1)
                col_idx = max(0, col_idx - 1) if col_letters else (max_col + 1)
                max_col = max(max_col, col_idx)

                c_type = c_el.get("t") or ""
                v_el = c_el.find("./{*}v")
                val_str = ""
                if c_type == "s" and v_el is not None and v_el.text:
                    idx = int(v_el.text)
                    val_str = shared[idx] if 0 <= idx < len(shared) else ""
                elif c_type == "inlineStr":
                    val_str = "".join(t.text or "" for t in c_el.xpath(".//*[local-name()='t']"))
                elif v_el is not None and v_el.text:
                    val_str = v_el.text
                row_cells[col_idx] = val_str.strip()

            if max_col >= 0:
                rows_out.append([row_cells.get(i, "") for i in range(max_col + 1)])
    return rows_out


def _read_csv_rows(csv_path: Path) -> list[list[str]]:
    raw = csv_path.read_bytes()
    text = ""
    for enc in ("utf-8-sig", "cp1251", "utf-8"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        text = raw.decode("utf-8", errors="ignore")
    first_line = text.splitlines()[0] if text.splitlines() else ""
    delim = ";" if first_line.count(";") > first_line.count(",") else ","
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    return [[cell.strip() for cell in r] for r in reader]


def index_split_file(file_path: Path, force: bool = False) -> int:
    """Индексирует файл сплит-формы ФГИС ЦС (.xlsx или .csv) в indices.db."""
    init_indices_db()
    if not file_path.exists():
        raise FileNotFoundError(f"Файл сплит-формы не найден: {file_path}")
    ext = file_path.suffix.lower()
    if ext not in SPLIT_EXTS:
        raise ValueError(f"Неподдерживаемый формат сплит-формы '{ext}'. Ожидаются .xlsx или .csv.")

    fname = file_path.name
    with sqlite3.connect(DB_INDICES_PATH) as conn:
        exists = conn.execute(
            "SELECT records_count FROM index_sources WHERE folder = 'split-forms' AND filename = ?",
            (fname,),
        ).fetchone()
        if exists and not force:
            return exists[0]
        if exists and force:
            conn.execute("DELETE FROM index_sources WHERE folder = 'split-forms' AND filename = ?", (fname,))

        rows = _read_xlsx_rows(file_path) if ext == ".xlsx" else _read_csv_rows(file_path)
        if not rows:
            return 0

        subject_name = ""
        period = ""
        header_text = "\n".join(" ".join(r[:3]) for r in rows[:15])
        m_per = re.search(r"на\s*(\d)\s*квартал\s*(\d{4})", header_text, flags=re.IGNORECASE)
        if m_per:
            period = f"{m_per.group(2)}-Q{m_per.group(1)}"

        for r in rows[:15]:
            c0 = (r[0] if len(r) > 0 else "").lower()
            if "наименование субъекта" in c0:
                val_cell = next((c.strip() for c in r[1:] if c and c.strip()), "")
                if val_cell:
                    subject_name = val_cell
                    break

        if not subject_name:
            m_subj = re.search(r"для ценовой зоны\s+(.+?)\s+на\s+\d\s+квартал", header_text, flags=re.IGNORECASE)
            if m_subj:
                subject_name = m_subj.group(1).strip()

        reg = _resolve_subject_code_by_name(subject_name, file_path.stem)
        if not reg:
            raise ValueError(f"Не удалось определить код субъекта РФ из файла '{fname}' (субъект: '{subject_name}').")

        cur = conn.execute(
            "INSERT INTO index_sources (source_type, folder, region_code, period, filename) VALUES (?, ?, ?, ?, ?)",
            (f"split_{ext.lstrip('.')}", "split-forms", reg, period, fname),
        )
        source_id = cur.lastrowid

        res_batch = []
        gosr_seen: dict[str, tuple[str, float]] = {}
        tr_batch = []

        for r in rows:
            if len(r) < 3:
                continue
            raw_code = r[0].strip()
            if not raw_code or raw_code == "1" or "код ресурса" in raw_code.lower():
                continue
            if not re.match(r"^(?:\d{2}\.\d|\d-\d{3}-\d+|\d{2}-\d{2}-|\d{2}-\d+$)", raw_code):
                continue

            code = _norm_code(raw_code)
            name = r[1].strip() if len(r) > 1 else ""
            unit = r[2].strip() if len(r) > 2 else ""
            p_base = _flt(r[4]) if len(r) > 4 and r[4] != "-" else 0.0
            gosr_num = r[5].strip() if len(r) > 5 and r[5] != "-" else ""
            gosr_name = r[6].strip() if len(r) > 6 and r[6] != "-" else ""
            p_cur = _flt(r[7]) if len(r) > 7 and r[7] != "-" else 0.0
            idx_val = _flt(r[8]) if len(r) > 8 and r[8] != "-" else 0.0

            res_batch.append((source_id, reg, period, code, name, unit, p_base, p_cur, idx_val, gosr_num))
            if gosr_num and idx_val > 0 and gosr_num not in gosr_seen:
                gosr_seen[gosr_num] = (gosr_name, idx_val)
            if re.match(r"^(?:\d{2}-\d{2}-|\d{2}-\d+$)", code):
                tr_batch.append((source_id, reg, period, code, name, p_cur, idx_val))

        gosr_batch = [(source_id, reg, period, g_code, g_name, g_idx) for g_code, (g_name, g_idx) in gosr_seen.items()]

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

        total = len(res_batch)
        conn.execute("UPDATE index_sources SET records_count = ? WHERE id = ?", (total, source_id))
        clear_split_caches()
        return total

_LAST_SPLIT_DIR_MTIME: float = 0.0

def _sync_split_forms_dir_if_changed() -> None:
    """Проверяет mtime папки infra/dictionaries/split-forms и доиндексирует новые файлы без перезапуска."""
    global _LAST_SPLIT_DIR_MTIME
    if not SPLIT_FORMS_DIR.exists():
        return
    try:
        files_sig = sum(p.stat().st_mtime for p in SPLIT_FORMS_DIR.iterdir() if p.is_file())
        cur_mtime = SPLIT_FORMS_DIR.stat().st_mtime + files_sig
        if cur_mtime != _LAST_SPLIT_DIR_MTIME:
            index_all_split_forms(force=False)
            clear_split_caches()
            _LAST_SPLIT_DIR_MTIME = cur_mtime
    except Exception as exc:
        logger.warning(f"Ошибка автосинхронизации папки split-forms: {exc}")


def get_missing_split_forms_for_package(package: dict) -> list[dict]:
    """Возвращает список (region_code, region_name, period, lsr_count) для смет РИМ без сплит-формы в БД."""
    _sync_split_forms_dir_if_changed()
    needed: dict[tuple[str, str], int] = {}

    roman_map = {"I": "1", "II": "2", "III": "3", "IV": "4"}

    for lsr in package.get("ЛСР", []):
        if "РИМ" not in str(lsr.get("method") or "").upper():
            continue
        meta = lsr.get("common_meta") or {}
        rim_meta = lsr.get("rim") if isinstance(lsr.get("rim"), dict) else {}

        reg = str(lsr.get("region_code") or meta.get("region_code") or "").strip()
        if reg.isdigit():
            reg = reg.zfill(2)
        if not reg:
            continue

        raw_pl = " ".join(
            str(x)
            for x in (
                lsr.get("current_price_level"),
                lsr.get("cur_price_level"),
                lsr.get("price_level"),
                rim_meta.get("price_level_cur"),
                meta.get("current_price_level"),
            )
            if x
        ).strip()

        period = ""
        m_q = re.search(r"(\d{4})\s*[-/._]?\s*Q?([1-4])", raw_pl, re.IGNORECASE)
        if m_q:
            period = f"{m_q.group(1)}-Q{m_q.group(2)}"
        else:
            m_ru = re.search(r"(IV|III|II|I|[1-4])\s*кв[^\d]*(\d{4})", raw_pl, re.IGNORECASE)
            if m_ru:
                q_raw = m_ru.group(1).upper()
                q_num = roman_map.get(q_raw, q_raw)
                period = f"{m_ru.group(2)}-Q{q_num}"

        if not has_split_for_region(reg, period):
            needed[(reg, period)] = needed.get((reg, period), 0) + 1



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
            root = etree.parse(str(file_path), parser=_SAFE_XML_PARSER).getroot()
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

def save_uploaded_split_form(filename: str, data: bytes) -> Path:
    """Сохраняет загруженный файл сплит-формы (.xlsx или .csv) в infra/dictionaries/split-forms/."""
    init_indices_db()
    safe_name = Path(filename or "").name
    if not safe_name:
        raise ValueError("Не указано имя файла.")
    if Path(safe_name).suffix.lower() not in SPLIT_EXTS:
        raise ValueError(f"Файл '{safe_name}' не поддерживается. Загрузите сплит-форму в формате .xlsx или .csv.")
    dest = SPLIT_FORMS_DIR / safe_name
    dest.write_bytes(data)
    return dest


def index_all_split_forms(force: bool = False) -> dict[str, int]:
    """Индексирует все сплит-формы ФГИС ЦС (.xlsx, .csv) из infra/dictionaries/split-forms/."""
    init_indices_db()
    if not SPLIT_FORMS_DIR.exists():
        raise FileNotFoundError(f"Папка сплит-форм не найдена: {SPLIT_FORMS_DIR}")
    stats: dict[str, int] = {}
    for fp in sorted(SPLIT_FORMS_DIR.iterdir()):
        if fp.is_file() and fp.suffix.lower() in SPLIT_EXTS:
            stats[fp.name] = index_split_file(fp, force=force)
    clear_split_caches()
    return stats


def index_all_dictionaries_indices(force: bool = False) -> dict[str, dict[str, int]]:
    """Полная переиндексация обеих папок: indices/ и split-forms/."""
    return {
        "indices": index_all_indices_dir(force=force),
        "split-forms": index_all_split_forms(force=force),
    }


# В init_indices_db() и во всех sqlite3.connect(...) замените вызов подключения на helper:
def _connect_indices(readonly: bool = False) -> sqlite3.Connection:
    if readonly and DB_INDICES_PATH.exists():
        conn = sqlite3.connect(f"file:{DB_INDICES_PATH.as_posix()}?mode=ro", uri=True, timeout=30.0)
    else:
        conn = sqlite3.connect(DB_INDICES_PATH, timeout=30.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_indices_ready() -> bool:
    """Потокобезопасная проверка и доиндексация справочников индексов."""
    global _INDICES_INITIALIZED
    if _INDICES_INITIALIZED:
        return True
    with _INDICES_LOCK:
        if _INDICES_INITIALIZED:
            return True
        init_indices_db()
        ind_files = {p.name for p in INDICES_DIR.iterdir() if p.is_file() and p.suffix.lower() in (".json", ".xml")}
        spl_files = {p.name for p in SPLIT_FORMS_DIR.iterdir() if p.is_file() and p.suffix.lower() in SPLIT_EXTS}

        with _connect_indices(readonly=False) as conn:
            known = {(r[0], r[1]) for r in conn.execute("SELECT folder, filename FROM index_sources").fetchall()}

        if any(("indices", fn) not in known for fn in ind_files):
            index_all_indices_dir(force=False)
        if any(("split-forms", fn) not in known for fn in spl_files):
            index_all_split_forms(force=False)
        _INDICES_INITIALIZED = True
        return True



_INDICES_INITIALIZED = False

def clear_split_caches() -> None:
    """Сбрасывает LRU-кэш поиска по сплит-формам и индексам после загрузки/удаления файлов."""
    global _INDICES_INITIALIZED
    _INDICES_INITIALIZED = False
    find_split_resource.cache_clear()
    find_split_gosr.cache_clear()
    find_split_transport.cache_clear()
    has_split_for_region.cache_clear()


@lru_cache(maxsize=32768)
def find_split_resource(code: str, region_code: str, period: str = "") -> Optional[dict[str, Any]]:
    _ensure_indices_ready()
    reg = _norm_region(region_code)
    clean_code = _norm_code(code)
    if not reg or not clean_code:
        return None

    with _connect_indices(readonly=True) as conn:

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

@lru_cache(maxsize=32768)
def find_split_gosr(gosr_code: str, region_code: str, period: str = "") -> Optional[dict[str, Any]]:
    _ensure_indices_ready()
    reg = _norm_region(region_code)
    g_code = str(gosr_code or "").strip()
    if not reg or not g_code:
        return None

    with _connect_indices(readonly=True) as conn:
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

@lru_cache(maxsize=32768)
def find_split_transport(code: str, region_code: str, period: str = "") -> Optional[dict[str, Any]]:
    _ensure_indices_ready()
    reg = _norm_region(region_code)
    clean_code = _norm_code(code)
    if not reg or not clean_code:
        return None

    with  _connect_indices(readonly=True) as conn:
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

@lru_cache(maxsize=32768)
def has_split_for_region(region_code: str, period: str = "") -> bool:
    _ensure_indices_ready()
    reg = _norm_region(region_code)
    if not reg:
        return False
    with  _connect_indices(readonly=True) as conn:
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

    with  _connect_indices(readonly=True) as conn:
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
