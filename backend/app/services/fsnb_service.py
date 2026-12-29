import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any
from lxml import etree

from app.core.config import settings

FSNB_DIR = settings.DICTIONARIES_PATH / "FSNB-2022"
DB_PATH = settings.DICTIONARIES_PATH / "fsnb2022.db"
FSNB_2020_DIR = settings.DICTIONARIES_PATH / "FSNB-2020"
DB_2020_PATH = settings.DICTIONARIES_PATH / "fsnb2020.db"


def _connect_fsnb(db_path: Path, readonly: bool = True) -> sqlite3.Connection:
    if readonly and db_path.exists():
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=30.0)
    else:
        conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    return conn


def clear_fsnb_cache() -> None:
    """Сбрасывает кэш поиска расценок и ресурсов после переиндексации базы."""
    find_norm.cache_clear()
    find_resource.cache_clear()


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, decl: str) -> None:
    """Добавляет колонку, если её ещё нет в таблице (миграция старых баз)."""
    cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


# Стандартные наименования ресурсов без явного имени:
# - по атрибуту Type (старая схема ГЭСН-2001): Type="1" / "2"
# - по литеральному Code (новая схема ФСНБ-2022): Code="1" / "2"
# Code/Type="1" — затраты труда рабочих-строителей,
# Code/Type="2" — затраты труда машинистов.
_LABOR_BY_TYPE = {
    "1": "Затраты труда рабочих-строителей",
    "1.1": "Затраты труда рабочих-строителей (средний разряд 1)",
    "2": "Затраты труда машинистов",
    "2.1": "Затраты труда машинистов",
}


def _labor_name_by_type(type_value: str, fallback_name: str) -> str:
    """Возвращает наименование ресурса по Type/Code, если имя не задано явно."""
    if fallback_name:
        return fallback_name
    t = (type_value or "").strip()
    if not t:
        return ""
    key = t.split(".")[0] if "." in t and t.split(".")[0] in _LABOR_BY_TYPE else t
    return _LABOR_BY_TYPE.get(key, "")


def _resolve_resource_name(code: str, type_value: str, raw_name: str) -> str:
    """Решает, какое имя подставить ресурсу:
    1. Если в XML задано явно (EndName/Name) — используем его.
    2. Иначе пробуем стандартное имя по Code (1/2) или по Type (1/2).
    """
    if raw_name:
        return raw_name
    code_s = (code or "").strip()
    if code_s in _LABOR_BY_TYPE:
        return _LABOR_BY_TYPE[code_s]
    return _labor_name_by_type(type_value, "")


def _format_chapter_path(section_stack: list[tuple[str, str, str]]) -> str:
    """Собирает путь по содержанию из стека Section.
    Формат: «Сборник 01 — Название / Отдел 1 — Название / Раздел ... / Таблица 01-01-001 — Название»
    """
    parts: list[str] = []
    for sec_type, sec_code, sec_name in section_stack:
        prefix = sec_type or "Раздел"
        if sec_code and sec_name:
            parts.append(f"{prefix} {sec_code} — {sec_name}")
        elif sec_code:
            parts.append(f"{prefix} {sec_code}")
        elif sec_name:
            parts.append(f"{prefix} — {sec_name}")
    return " / ".join(parts)


def init_fsnb2020_db() -> None:
    """Создает отдельную SQLite-базу fsnb2020.db для хранения ФСНБ-2020 (ФЕР, ГЭСН-2020, ФССЦ, ФСЭМ)."""
    DB_2020_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_2020_PATH, timeout=30.0) as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS fsnb_sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                prefix TEXT,
                decree TEXT,
                filename TEXT UNIQUE,
                records_count INTEGER DEFAULT 0,
                loaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS fsnb_norms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                prefix TEXT,
                code TEXT,
                name TEXT,
                unit TEXT,
                nr_code TEXT,
                sp_code TEXT,
                cost REAL DEFAULT 0,
                salary REAL DEFAULT 0,
                machines REAL DEFAULT 0,
                salary_mach REAL DEFAULT 0,
                materials REAL DEFAULT 0,
                chapter_path TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS fsnb_norm_resources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                norm_code TEXT,
                prefix TEXT,
                res_code TEXT DEFAULT '',
                res_name TEXT DEFAULT '',
                res_type TEXT DEFAULT '',
                unit TEXT DEFAULT '',
                quantity REAL,
                is_abstract INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS fsbc_prices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                prefix TEXT,
                code TEXT,
                name TEXT,
                unit TEXT,
                cost REAL,
                salary_mach REAL
            );
            CREATE INDEX IF NOT EXISTS idx_2020_norms_code ON fsnb_norms(code, prefix);
            CREATE INDEX IF NOT EXISTS idx_2020_res_norm ON fsnb_norm_resources(norm_code, prefix);
            CREATE INDEX IF NOT EXISTS idx_2020_prices_code ON fsbc_prices(code, prefix);
        """)
        _ensure_column(conn, "fsnb_norm_resources", "res_type", "TEXT DEFAULT ''")
        _ensure_column(conn, "fsnb_norms", "chapter_path", "TEXT DEFAULT ''")


def init_fsnb_db() -> None:
    """Создает SQLite-базу и таблицы для хранения ФСНБ-2022 (ГЭСН, ресурсная часть, НР/СП и ФСБЦ)."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH, timeout=30.0) as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS fsnb_sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                supplement TEXT NOT NULL,
                collection TEXT NOT NULL,
                code_prefix TEXT DEFAULT '',
                decree_name TEXT DEFAULT '',
                filename TEXT NOT NULL,
                records_count INTEGER DEFAULT 0,
                loaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(supplement, filename)
            );
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS fsnb_norms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER NOT NULL,
                supplement TEXT NOT NULL,
                code_prefix TEXT NOT NULL,
                code TEXT NOT NULL,
                name TEXT NOT NULL,
                unit TEXT NOT NULL,
                nr_code TEXT DEFAULT '',
                sp_code TEXT DEFAULT '',
                chapter_path TEXT DEFAULT '',
                FOREIGN KEY (source_id) REFERENCES fsnb_sources(id) ON DELETE CASCADE
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_norms_code_supp ON fsnb_norms(code, supplement);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_norms_pref_code ON fsnb_norms(code_prefix, code, supplement);")
        _ensure_column(conn, "fsnb_norms", "chapter_path", "TEXT DEFAULT ''")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_norms_chapter ON fsnb_norms(supplement, code_prefix, chapter_path);")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS fsnb_norm_resources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER NOT NULL,
                supplement TEXT NOT NULL,
                code_prefix TEXT NOT NULL,
                work_code TEXT NOT NULL,
                res_code TEXT DEFAULT '',
                res_name TEXT DEFAULT '',
                res_type TEXT DEFAULT '',
                unit TEXT DEFAULT '',
                quantity TEXT DEFAULT '',
                is_abstract INTEGER DEFAULT 0,
                FOREIGN KEY (source_id) REFERENCES fsnb_sources(id) ON DELETE CASCADE
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_norm_res_work ON fsnb_norm_resources(work_code, supplement);")
        _ensure_column(conn, "fsnb_norm_resources", "res_type", "TEXT DEFAULT ''")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS fsbc_prices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER NOT NULL,
                supplement TEXT NOT NULL,
                category TEXT NOT NULL,
                code TEXT NOT NULL,
                name TEXT NOT NULL,
                unit TEXT NOT NULL,
                price_base REAL DEFAULT 0.0,
                opt_cost REAL DEFAULT 0.0,
                salary_mach REAL DEFAULT 0.0,
                labour_mach REAL DEFAULT 0.0,
                driver_code TEXT DEFAULT '',
                machinist_grade REAL DEFAULT 0.0,
                FOREIGN KEY (source_id) REFERENCES fsnb_sources(id) ON DELETE CASCADE
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_fsbc_code_supp ON fsbc_prices(code, supplement);")
        _ensure_column(conn, "fsbc_prices", "labour_mach", "REAL DEFAULT 0.0")
        _ensure_column(conn, "fsbc_prices", "driver_code", "TEXT DEFAULT ''")
        _ensure_column(conn, "fsbc_prices", "machinist_grade", "REAL DEFAULT 0.0")


def _flt(val: str | None) -> float:
    if not val:
        return 0.0
    try:
        return float(val.strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def index_supplement(supplement: str, force: bool = False) -> dict[str, int]:
    """Потоково индексирует одно дополнение ФСНБ-2022 (например, '19') в SQLite."""
    init_fsnb_db()
    supp_dir = FSNB_DIR / supplement
    if not supp_dir.exists():
        raise FileNotFoundError(f"Папка дополнения не найдена: {supp_dir}")

    result: dict[str, int] = {}
    with sqlite3.connect(DB_PATH, timeout=30.0) as conn:
        if force:
            conn.execute("DELETE FROM fsnb_sources WHERE supplement = ?", (supplement,))

        for xml_file in sorted(supp_dir.glob("*.xml")):
            fname = xml_file.name
            collection = xml_file.stem

            already = conn.execute(
                "SELECT records_count FROM fsnb_sources WHERE supplement = ? AND filename = ?",
                (supplement, fname),
            ).fetchone()
            if already:
                result[fname] = already[0]
                continue

            cur = conn.execute(
                "INSERT INTO fsnb_sources (supplement, collection, filename) VALUES (?, ?, ?)",
                (supplement, collection, fname),
            )
            source_id = cur.lastrowid

            if fname.upper().startswith("ФСБЦ"):
                count, decree_info = _parse_fsbc_xml(conn, xml_file, source_id, supplement)
                prefix = "ФСБЦ"
            else:
                count, prefix, decree_info = _parse_gesn_xml(conn, xml_file, source_id, supplement, collection)

            conn.execute(
                "UPDATE fsnb_sources SET records_count = ?, code_prefix = ?, decree_name = ? WHERE id = ?",
                (count, prefix, decree_info, source_id),
            )
            result[fname] = count

    clear_fsnb_cache()
    return result


def _parse_fsbc_xml(
    conn: sqlite3.Connection, xml_file: Path, source_id: int, supplement: str
) -> tuple[int, str]:
    """Парсит ФСБЦ_Мат&Оборуд.xml и ФСБЦ_Маш.xml (<ResourceCatalog>)."""
    batch: list[tuple[Any, ...]] = list()
    count = 0
    current_category = ""
    act_num = ""
    act_date = ""

    context = etree.iterparse(
        str(xml_file),
        events=("start", "end"),
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        huge_tree=False,
    )

    for event, elem in context:
        tag = etree.QName(elem).localname

        if event == "start":
            if tag == "ResourceCategory":
                current_category = (elem.get("Type") or "").strip()
            continue

        if tag == "ApprovingActNumber" and elem.text:
            act_num = elem.text.strip()
        elif tag == "ApprovingActDate" and elem.text:
            act_date = elem.text.strip()
        elif tag == "Resource":
            code = (elem.get("Code") or "").strip()
            name = (elem.get("Name") or "").strip()
            unit = (elem.get("MeasureUnit") or "").strip()

            price_node = elem.find(".//Price")
            price_base = 0.0
            opt_cost = 0.0
            salary_mach = 0.0
            labour_mach = 0.0
            driver_code = ""
            machinist_grade = 0.0

            if price_node is not None:
                if "Cost" in price_node.attrib:
                    price_base = _flt(price_node.get("Cost"))
                    opt_cost = _flt(price_node.get("OptCost"))
                elif "PriceCostWithoutSalary" in price_node.attrib:
                    salary_mach = _flt(price_node.get("SalaryMach"))
                    without_sal = _flt(price_node.get("PriceCostWithoutSalary"))
                    price_base = round(salary_mach + without_sal, 2)
                    labour_mach = _flt(price_node.get("LabourMach"))
                    driver_code = (price_node.get("DriverCode") or "").strip()
                    machinist_grade = _flt(price_node.get("MachinistCategory"))

            if code and name:
                batch.append((
                    source_id,
                    supplement,
                    current_category,
                    code,
                    name,
                    unit,
                    price_base,
                    opt_cost,
                    salary_mach,
                    labour_mach,
                    driver_code,
                    machinist_grade,
                ))
                if len(batch) >= 5000:
                    conn.executemany(
                        """
                        INSERT INTO fsbc_prices
                        (source_id, supplement, category, code, name, unit, price_base, opt_cost, salary_mach, labour_mach, driver_code, machinist_grade)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        batch,
                    )
                    count += len(batch)
                    batch.clear()

            elem.clear()
            while elem.getprevious() is not None:
                del elem.getparent()[0]

    if batch:
        conn.executemany(
            """
            INSERT INTO fsbc_prices
            (source_id, supplement, category, code, name, unit, price_base, opt_cost, salary_mach, labour_mach, driver_code, machinist_grade)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            batch,
        )
        count += len(batch)

    decree = f"Приказ № {act_num} от {act_date}".strip() if act_num else ""
    return count, decree


def _parse_gesn_xml(
    conn: sqlite3.Connection, xml_file: Path, source_id: int, supplement: str, fallback_prefix: str
) -> tuple[int, str, str]:
    """Парсит ГЭСН*.xml (<base>) с учетом NameGroup, ресурсов и обоснований НР/СП."""
    norms_batch: list[tuple[Any, ...]] = list()
    res_batch: list[tuple[Any, ...]] = list()

    count = 0
    code_prefix = fallback_prefix
    decree_name = ""
    current_begin_name = ""
    section_stack: list[tuple[str, str, str]] = list()

    context = etree.iterparse(
        str(xml_file),
        events=("start", "end"),
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        huge_tree=False,
    )

    for event, elem in context:
        tag = etree.QName(elem).localname

        if event == "start":
            if tag == "ResourceCategory":
                code_prefix = (elem.get("CodePrefix") or fallback_prefix).strip()
            elif tag == "Decree":
                decree_name = (elem.get("Name") or "").strip()
            elif tag == "NameGroup":
                current_begin_name = (elem.get("BeginName") or "").strip()
            elif tag == "Section":
                sec_type = (elem.get("Type") or "").strip()
                sec_code = (elem.get("Code") or "").strip()
                sec_name = (elem.get("Name") or "").strip()
                section_stack.append((sec_type, sec_code, sec_name))
            continue

        if tag == "Section":
            if section_stack:
                section_stack.pop()
        elif tag == "NameGroup":
            current_begin_name = ""
        elif tag == "Work":
            work_code = (elem.get("Code") or "").strip()
            end_name = (elem.get("EndName") or "").strip()
            unit = (elem.get("MeasureUnit") or "").strip()

            if current_begin_name and end_name:
                sep = "" if current_begin_name.endswith((":", " ")) else " "
                full_name = f"{current_begin_name}{sep}{end_name}"
            else:
                full_name = end_name or current_begin_name

            nr_code = ""
            sp_code = ""
            reason_node = elem.find(".//NrSp/ReasonItem")
            if reason_node is not None:
                nr_code = (reason_node.get("Nr") or "").strip()
                sp_code = (reason_node.get("Sp") or "").strip()

            chapter_path = _format_chapter_path(section_stack)

            if work_code and full_name:
                norms_batch.append((
                    source_id,
                    supplement,
                    code_prefix,
                    work_code,
                    full_name,
                    unit,
                    nr_code,
                    sp_code,
                    chapter_path,
                ))

            res_container = elem.find("Resources")
            if res_container is not None:
                for r_elem in res_container:
                    r_tag = etree.QName(r_elem).localname
                    if r_tag in ("Resource", "AbstractResource", "ServiceResource"):
                        r_code = (r_elem.get("Code") or "").strip()
                        r_type = (r_elem.get("Type") or "").strip()
                        r_name = (r_elem.get("EndName") or r_elem.get("Name") or "").strip()
                        r_unit = (r_elem.get("MeasureUnit") or "").strip()
                        r_qty = (r_elem.get("Quantity") or "").strip()

                        is_proj_qty = r_qty.upper() == "П" or (
                            r_code not in ("1", "1.1", "2", "2.1")
                            and r_qty != ""
                            and _flt(r_qty) == 0.0
                        )
                        is_abs = 1 if (r_tag == "AbstractResource" or is_proj_qty) else 0

                        if not r_code and not r_type and not r_name:
                            continue
                        r_name = _resolve_resource_name(r_code, r_type, r_name)
                        res_batch.append((
                            source_id,
                            supplement,
                            code_prefix,
                            work_code,
                            r_code,
                            r_name,
                            r_type,
                            r_unit,
                            r_qty,
                            is_abs,
                        ))

            if len(norms_batch) >= 3000:
                _flush_gesn(conn, norms_batch, res_batch)
                count += len(norms_batch)
                norms_batch.clear()
                res_batch.clear()

            elem.clear()
            while elem.getprevious() is not None:
                del elem.getparent()[0]

    if norms_batch:
        _flush_gesn(conn, norms_batch, res_batch)
        count += len(norms_batch)

    return count, code_prefix, decree_name


def _flush_gesn(
    conn: sqlite3.Connection, norms_batch: list[tuple[Any, ...]], res_batch: list[tuple[Any, ...]]
) -> None:
    conn.executemany(
        """
        INSERT INTO fsnb_norms
        (source_id, supplement, code_prefix, code, name, unit, nr_code, sp_code, chapter_path)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        norms_batch,
    )
    if res_batch:
        conn.executemany(
            """
            INSERT INTO fsnb_norm_resources
            (source_id, supplement, code_prefix, work_code, res_code, res_name, res_type, unit, quantity, is_abstract)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            res_batch,
        )


def index_all_supplements(force: bool = False) -> dict[str, dict[str, int]]:
    """Индексирует все папки дополнений в infra/dictionaries/FSNB-2022/."""
    init_fsnb_db()
    if not FSNB_DIR.exists():
        raise FileNotFoundError(f"Директория ФСНБ-2022 не найдена: {FSNB_DIR}")

    summary: dict[str, dict[str, int]] = {}
    for folder in sorted(FSNB_DIR.iterdir()):
        if folder.is_dir():
            summary[folder.name] = index_supplement(folder.name, force=force)
    return summary


def list_chapters(supplement: str, code_prefix: str = "") -> list[dict[str, Any]]:
    """Возвращает уникальные пути по содержанию (chapter_path) для заданного дополнения."""
    if not DB_PATH.exists():
        return list()
    with _connect_fsnb(DB_PATH, readonly=True) as conn:
        if code_prefix:
            rows = conn.execute(
                """
                SELECT chapter_path, COUNT(*) AS norms_count
                FROM fsnb_norms
                WHERE supplement = ? AND code_prefix = ? AND chapter_path != ''
                GROUP BY chapter_path
                ORDER BY chapter_path
                """,
                (str(supplement), code_prefix),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT chapter_path, COUNT(*) AS norms_count
                FROM fsnb_norms
                WHERE supplement = ? AND chapter_path != ''
                GROUP BY chapter_path
                ORDER BY chapter_path
                """,
                (str(supplement),),
            ).fetchall()
        return [{"chapter_path": r["chapter_path"], "norms_count": r["norms_count"]} for r in rows]


def list_prefixes(supplement: str) -> list[dict[str, Any]]:
    """Возвращает список префиксов (ГЭСН, ГЭСНм, ...) с количеством норм в заданном дополнении."""
    if not DB_PATH.exists():
        return list()
    with _connect_fsnb(DB_PATH, readonly=True) as conn:
        rows = conn.execute(
            """
            SELECT code_prefix, COUNT(*) AS norms_count
            FROM fsnb_norms
            WHERE supplement = ?
            GROUP BY code_prefix
            ORDER BY code_prefix
            """,
            (str(supplement),),
        ).fetchall()
        return [{"code_prefix": r["code_prefix"], "norms_count": r["norms_count"]} for r in rows]


def list_norms_by_chapter(
    supplement: str,
    chapter_path: str,
    code_prefix: str = "",
    page: int = 1,
    page_size: int = 50,
    search: str = "",
    chapter_prefix: str = "",
) -> dict[str, Any]:
    """Пагинированный список норм в заданном разделе (chapter_path) или в поддереве."""
    if not DB_PATH.exists():
        return {"items": list(), "total": 0, "page": page, "page_size": page_size}
    page = max(1, int(page))
    page_size = max(1, min(int(page_size), 500))
    offset = (page - 1) * page_size
    conditions = ["supplement = ?"]
    params: list[Any] = [str(supplement)]
    if chapter_path:
        conditions.append("chapter_path = ?")
        params.append(chapter_path)
    elif chapter_prefix:
        conditions.append("chapter_path LIKE ?")
        params.append(f"{chapter_prefix}%")
    if code_prefix:
        conditions.append("code_prefix = ?")
        params.append(code_prefix)
    if search:
        conditions.append("(code LIKE ? OR name LIKE ?)")
        like = f"%{search}%"
        params.extend([like, like])
    where = " AND ".join(conditions)
    with _connect_fsnb(DB_PATH, readonly=True) as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM fsnb_norms WHERE {where}", params).fetchone()[0]
        rows = conn.execute(
            f"""
            SELECT code_prefix, code, name, unit, nr_code, sp_code, chapter_path
            FROM fsnb_norms
            WHERE {where}
            ORDER BY code
            LIMIT ? OFFSET ?
            """,
            [*params, page_size, offset],
        ).fetchall()
        return {
            "items": [
                {
                    "code_prefix": r["code_prefix"],
                    "code": r["code"],
                    "name": r["name"],
                    "unit": r["unit"],
                    "nr_code": r["nr_code"],
                    "sp_code": r["sp_code"],
                    "chapter_path": r["chapter_path"],
                }
                for r in rows
            ],
            "total": total,
            "page": page,
            "page_size": page_size,
        }


def save_uploaded_fsnb_xml(supplement: str, filename: str, data: bytes) -> Path:
    """Сохраняет загруженный пользователем XML в папку дополнения ФСНБ-2022."""
    supp_str = str(supplement).strip()
    if not supp_str:
        raise ValueError("Не указан номер дополнения")
    target_dir = FSNB_DIR / supp_str
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(filename).name
    if not safe_name.lower().endswith(".xml"):
        raise ValueError("Ожидается XML-файл")
    target = target_dir / safe_name
    target.write_bytes(data)
    return target


def _norm_prefix_key(p: str | None) -> str:
    return (p or "").strip().upper()


@lru_cache(maxsize=16384)
def find_norm(
    code: str,
    code_prefix: str | None = None,
    supplement: str | None = None,
    base_year: str = "2022",
    prefix: str | None = None,
    addon: str | None = None,
) -> dict[str, Any] | None:
    """Поиск расценки ГЭСН/ФЕР по коду с автовыбором базы 2020 или 2022 и LRU-кэшем."""
    clean_code = code.strip()
    pref_raw = (code_prefix or prefix or "").strip()
    pref_up = _norm_prefix_key(pref_raw)
    supp_raw = (supplement or addon or "").strip()
    use_2020 = str(base_year) == "2020" or pref_up.startswith(("ФЕР", "ФССЦ", "ТЕР", "ТССЦ"))

    if use_2020:
        if not DB_2020_PATH.exists():
            return None
        with _connect_fsnb(DB_2020_PATH, readonly=True) as conn:
            rows = conn.execute(
                "SELECT *, prefix AS code_prefix, '2020' AS base_year FROM fsnb_norms WHERE code = ?",
                (clean_code,),
            ).fetchall()
            if not rows:
                return None
            row = next((r for r in rows if _norm_prefix_key(r["prefix"]) == pref_up), None) if pref_up else rows[0]
            if not row:
                return None
            norm_dict = dict(row)
            res_cols = {r[1] for r in conn.execute("PRAGMA table_info(fsnb_norm_resources)").fetchall()}
            res_type_expr = "res_type" if "res_type" in res_cols else "'' AS res_type"
            res_rows = conn.execute(
                f"""
                SELECT res_code, res_name, {res_type_expr}, unit, quantity, is_abstract
                FROM fsnb_norm_resources
                WHERE norm_code = ? AND prefix = ?
                """,
                (norm_dict["code"], norm_dict["prefix"]),
            ).fetchall()
            norm_dict["resources"] = [dict(r) for r in res_rows]
            return norm_dict

    if not DB_PATH.exists():
        return None
    with _connect_fsnb(DB_PATH, readonly=True) as conn:
        rows = conn.execute(
            "SELECT *, '2022' AS base_year FROM fsnb_norms WHERE code = ? ORDER BY CAST(supplement AS REAL) DESC, supplement DESC",
            (clean_code,),
        ).fetchall()
        if not rows:
            return None

        filtered = [r for r in rows if not pref_up or _norm_prefix_key(r["code_prefix"]) == pref_up]
        if not filtered:
            return None
        if supp_raw:
            supp_matches = [r for r in filtered if str(r["supplement"]).strip() == supp_raw]
            row = supp_matches[0] if supp_matches else None
        else:
            row = filtered[0]
        if not row:
            return None

        norm_dict = dict(row)
        res_rows = conn.execute(
            """
            SELECT res_code, res_name, res_type, unit, quantity, is_abstract
            FROM fsnb_norm_resources
            WHERE work_code = ? AND code_prefix = ? AND supplement = ?
            """,
            (norm_dict["code"], norm_dict["code_prefix"], norm_dict["supplement"]),
        ).fetchall()
        norm_dict["resources"] = [dict(r) for r in res_rows]
        return norm_dict


@lru_cache(maxsize=32768)
def find_resource(
    code: str,
    supplement: str | None = None,
    base_year: str = "2022",
    prefix: str | None = None,
    addon: str | None = None,
) -> dict[str, Any] | None:
    """Поиск ресурса ФСБЦ (2022) или ФССЦ/ФСЭМ (2020) по коду с LRU-кэшем."""
    clean_code = code.strip()
    supp_raw = (supplement or addon or "").strip()
    if str(base_year) == "2020":
        if not DB_2020_PATH.exists():
            return None
        with _connect_fsnb(DB_2020_PATH, readonly=True) as conn:
            row = conn.execute(
                "SELECT *, cost AS price_base, '2020' AS base_year FROM fsbc_prices WHERE code = ? LIMIT 1",
                (clean_code,),
            ).fetchone()
            return dict(row) if row else None

    if not DB_PATH.exists():
        return None
    with _connect_fsnb(DB_PATH, readonly=True) as conn:
        if supp_raw:
            row = conn.execute(
                "SELECT *, '2022' AS base_year FROM fsbc_prices WHERE code = ? AND supplement = ? LIMIT 1",
                (clean_code, supp_raw),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT *, '2022' AS base_year FROM fsbc_prices WHERE code = ? ORDER BY CAST(supplement AS REAL) DESC, supplement DESC LIMIT 1",
                (clean_code,),
            ).fetchone()
        return dict(row) if row else None


def _parse_fer_or_gesn_2020_xml(xml_path: Path, fname: str, conn: sqlite3.Connection) -> tuple[int, str]:
    """Потоковый парсер ГЭСН/ФЕР/ФССЦпг из базы ФСНБ-2020 с сохранением базисных цен."""
    decree = ""
    prefix = ""
    begin_name = ""
    norms_batch: list[tuple[Any, ...]] = list()
    res_batch: list[tuple[Any, ...]] = list()
    total_norms = 0
    section_stack: list[tuple[str, str, str]] = list()

    for event, elem in etree.iterparse(
        str(xml_path),
        events=("start", "end"),
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        huge_tree=False,
    ):

        tag = etree.QName(elem).localname

        if event == "start":
            if tag == "ResourceCategory":
                prefix = elem.get("CodePrefix", "") or Path(fname).stem
            elif tag == "NameGroup":
                begin_name = (elem.get("BeginName") or "").strip()
            elif tag == "Section":
                section_stack.append((
                    (elem.get("Type") or "").strip(),
                    (elem.get("Code") or "").strip(),
                    (elem.get("Name") or "").strip(),
                ))
            continue

        if tag == "Section":
            if section_stack:
                section_stack.pop()
            continue

        if tag == "Decree" and not decree:
            decree = (elem.get("Name") or "").strip()

        elif tag == "Work":
            code = (elem.get("Code") or "").strip()
            end_name = (elem.get("EndName") or "").strip()
            full_name = f"{begin_name} {end_name}".strip() if begin_name else end_name
            unit = (elem.get("MeasureUnit") or "").strip()

            nr_code, sp_code = "", ""
            reason = elem.find(".//NrSp/ReasonItem")
            if reason is not None:
                nr_code = (reason.get("Nr") or "").strip()
                sp_code = (reason.get("Sp") or "").strip()
            else:
                ovh = elem.find(".//Overhead")
                prof = elem.find(".//Profit")
                if ovh is not None:
                    nr_code = f"{ovh.get('Percent', '')}%".strip("%")
                if prof is not None:
                    sp_code = f"{prof.get('Percent', '')}%".strip("%")

            price_node = elem.find(".//Prices/Price")
            cost_v = float(price_node.get("Cost") or 0) if price_node is not None else 0.0
            sal_v = float(price_node.get("Salary") or 0) if price_node is not None else 0.0
            mach_v = float(price_node.get("Machines") or 0) if price_node is not None else 0.0
            sal_m_v = float(price_node.get("SalaryMach") or 0) if price_node is not None else 0.0
            mat_v = float(price_node.get("Materials") or 0) if price_node is not None else 0.0

            chapter_path = _format_chapter_path(section_stack)

            norms_batch.append(
                (prefix, code, full_name, unit, nr_code, sp_code, cost_v, sal_v, mach_v, sal_m_v, mat_v, chapter_path)
            )
            total_norms += 1

            for res in elem.xpath("./Resources/Resource | ./Resources/AbstractResource | ./Resources/ServiceResource"):
                r_tag = etree.QName(res).localname
                r_code = (res.get("Code") or "").strip()
                r_type = (res.get("Type") or "").strip()
                r_name = (res.get("EndName") or res.get("Name") or "").strip()
                r_name = _resolve_resource_name(r_code, r_type, r_name)
                r_unit = (res.get("MeasureUnit") or "").strip()
                raw_qty = (res.get("Quantity") or "").strip()
                try:
                    r_qty = float(raw_qty.replace(",", ".")) if raw_qty else 0.0
                except ValueError:
                    r_qty = 0.0

                is_proj_qty = raw_qty.upper() == "П" or (
                    r_code not in ("1", "1.1", "2", "2.1") and r_qty == 0.0
                )
                is_abs = 1 if (r_tag == "AbstractResource" or is_proj_qty) else 0

                if not r_code and not r_type and not r_name:
                    continue
                res_batch.append((code, prefix, r_code, r_name, r_type, r_unit, r_qty, is_abs))

            if len(norms_batch) >= 3000:
                conn.executemany(
                    """INSERT INTO fsnb_norms
                       (prefix, code, name, unit, nr_code, sp_code, cost, salary, machines, salary_mach, materials, chapter_path)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    norms_batch,
                )
                norms_batch.clear()
            if len(res_batch) >= 10000:
                conn.executemany(
                    """INSERT INTO fsnb_norm_resources
                       (norm_code, prefix, res_code, res_name, res_type, unit, quantity, is_abstract)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    res_batch,
                )
                res_batch.clear()

            elem.clear()
            while elem.getprevious() is not None:
                del elem.getparent()[0]

        elif tag == "NameGroup":
            begin_name = ""
            elem.clear()

    if norms_batch:
        conn.executemany(
            """INSERT INTO fsnb_norms
               (prefix, code, name, unit, nr_code, sp_code, cost, salary, machines, salary_mach, materials, chapter_path)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            norms_batch,
        )
    if res_batch:
        conn.executemany(
            """INSERT INTO fsnb_norm_resources
               (norm_code, prefix, res_code, res_name, res_type, unit, quantity, is_abstract)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            res_batch,
        )

    return total_norms, decree


def index_fsnb2020(force: bool = False) -> dict:
    """Индексирует все XML-файлы из папки infra/dictionaries/FSNB-2020 в отдельный файл fsnb2020.db."""
    if not FSNB_2020_DIR.exists():
        raise FileNotFoundError(f"Папка {FSNB_2020_DIR} не найдена")

    init_fsnb2020_db()
    stats = {"indexed_files": list(), "skipped_files": list(), "total_records": 0}

    with sqlite3.connect(DB_2020_PATH, timeout=30.0) as conn:
        if force:
            conn.executescript("DELETE FROM fsnb_sources; DELETE FROM fsnb_norms; DELETE FROM fsnb_norm_resources; DELETE FROM fsbc_prices;")

        for xml_path in sorted(FSNB_2020_DIR.glob("*.xml")):
            fname = xml_path.name
            exists = conn.execute("SELECT 1 FROM fsnb_sources WHERE filename = ?", (fname,)).fetchone()
            if exists and not force:
                stats["skipped_files"].append(fname)
                continue

            if fname.startswith(("ФССЦ", "ФСЭМ")) and not fname.startswith("ФССЦпг"):
                count, decree = _parse_fssc_2020_xml(xml_path, fname, conn)
            else:
                count, decree = _parse_fer_or_gesn_2020_xml(xml_path, fname, conn)

            prefix = xml_path.stem
            conn.execute(
                "INSERT OR REPLACE INTO fsnb_sources (prefix, decree, filename, records_count) VALUES (?, ?, ?, ?)",
                (prefix, decree, fname, count),
            )
            stats["indexed_files"].append({"file": fname, "records": count})
            stats["total_records"] += count

    clear_fsnb_cache()
    return stats


def _parse_fssc_2020_xml(xml_path: Path, fname: str, conn: sqlite3.Connection) -> tuple[int, str]:
    """Потоковый парсер ФССЦ и ФСЭМ из базы ФСНБ-2020."""
    act_num, act_date = "", ""
    prefix = Path(fname).stem
    batch: list[tuple[Any, ...]] = list()
    total = 0

    for event, elem in etree.iterparse(
        str(xml_path),
        events=("start", "end"),
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        huge_tree=False,
    ):
        tag = etree.QName(elem).localname

        if tag == "ApprovingActNumber":
            act_num = (elem.text or "").strip()
        elif tag == "ApprovingActDate":
            act_date = (elem.text or "").strip()
        elif tag == "Resource":
            code = (elem.get("Code") or "").strip()
            name = (elem.get("Name") or "").strip()
            unit = (elem.get("MeasureUnit") or "").strip()

            price_node = elem.find(".//Prices/Price")
            cost_val = float(price_node.get("Cost") or 0) if price_node is not None else 0.0
            sal_mach_val = float(price_node.get("SalaryMach") or 0) if price_node is not None else 0.0

            batch.append((prefix, code, name, unit, cost_val, sal_mach_val))
            total += 1

            if len(batch) >= 5000:
                conn.executemany(
                    "INSERT INTO fsbc_prices (prefix, code, name, unit, cost, salary_mach) VALUES (?, ?, ?, ?, ?, ?)",
                    batch,
                )
                batch.clear()

            elem.clear()
            while elem.getprevious() is not None:
                del elem.getparent()[0]

    if batch:
        conn.executemany(
            "INSERT INTO fsbc_prices (prefix, code, name, unit, cost, salary_mach) VALUES (?, ?, ?, ?, ?, ?)",
            batch,
        )

    decree = f"Приказ Минстроя России № {act_num} от {act_date}".strip() if act_num else ""
    return total, decree
