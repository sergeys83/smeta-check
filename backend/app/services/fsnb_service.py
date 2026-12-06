import sqlite3
from pathlib import Path
from typing import Any
from lxml import etree

PROJECT_ROOT = Path(__file__).resolve().parents[3]
FSNB_DIR = PROJECT_ROOT / "infra" / "dictionaries" / "FSNB-2022"
DB_PATH = PROJECT_ROOT / "infra" / "dictionaries" / "fsnb2022.db"


def init_fsnb_db() -> None:
    """Создает SQLite-базу и таблицы для хранения ФСНБ-2022 (ГЭСН, ресурсная часть, НР/СП и ФСБЦ)."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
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
                FOREIGN KEY (source_id) REFERENCES fsnb_sources(id) ON DELETE CASCADE
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_norms_code_supp ON fsnb_norms(code, supplement);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_norms_pref_code ON fsnb_norms(code_prefix, code, supplement);")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS fsnb_norm_resources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER NOT NULL,
                supplement TEXT NOT NULL,
                code_prefix TEXT NOT NULL,
                work_code TEXT NOT NULL,
                res_code TEXT NOT NULL,
                res_name TEXT DEFAULT '',
                unit TEXT DEFAULT '',
                quantity TEXT DEFAULT '',
                is_abstract INTEGER DEFAULT 0,
                FOREIGN KEY (source_id) REFERENCES fsnb_sources(id) ON DELETE CASCADE
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_norm_res_work ON fsnb_norm_resources(work_code, supplement);")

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
                FOREIGN KEY (source_id) REFERENCES fsnb_sources(id) ON DELETE CASCADE
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_fsbc_code_supp ON fsbc_prices(code, supplement);")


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
    with sqlite3.connect(DB_PATH) as conn:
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

    return result


def _parse_fsbc_xml(
    conn: sqlite3.Connection, xml_file: Path, source_id: int, supplement: str
) -> tuple[int, str]:
    """Парсит ФСБЦ_Мат&Оборуд.xml и ФСБЦ_Маш.xml (<ResourceCatalog>)."""
    batch: list[tuple[Any, ...]] = []
    count = 0
    current_category = ""
    act_num = ""
    act_date = ""

    context = etree.iterparse(str(xml_file), events=("start", "end"))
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

            if price_node is not None:
                if "Cost" in price_node.attrib:
                    price_base = _flt(price_node.get("Cost"))
                    opt_cost = _flt(price_node.get("OptCost"))
                elif "PriceCostWithoutSalary" in price_node.attrib:
                    salary_mach = _flt(price_node.get("SalaryMach"))
                    without_sal = _flt(price_node.get("PriceCostWithoutSalary"))
                    price_base = round(salary_mach + without_sal, 2)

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
                ))
                if len(batch) >= 5000:
                    conn.executemany(
                        """
                        INSERT INTO fsbc_prices
                        (source_id, supplement, category, code, name, unit, price_base, opt_cost, salary_mach)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            (source_id, supplement, category, code, name, unit, price_base, opt_cost, salary_mach)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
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
    norms_batch: list[tuple[Any, ...]] = []
    res_batch: list[tuple[Any, ...]] = []

    count = 0
    code_prefix = fallback_prefix
    decree_name = ""
    current_begin_name = ""

    context = etree.iterparse(str(xml_file), events=("start", "end"))
    for event, elem in context:
        tag = etree.QName(elem).localname

        if event == "start":
            if tag == "ResourceCategory":
                code_prefix = (elem.get("CodePrefix") or fallback_prefix).strip()
            elif tag == "Decree":
                decree_name = (elem.get("Name") or "").strip()
            elif tag == "NameGroup":
                current_begin_name = (elem.get("BeginName") or "").strip()
            continue

        if tag == "NameGroup":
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
                ))

            res_container = elem.find("Resources")
            if res_container is not None:
                for r_elem in res_container:
                    r_tag = etree.QName(r_elem).localname
                    if r_tag in ("Resource", "AbstractResource"):
                        r_code = (r_elem.get("Code") or "").strip()
                        r_name = (r_elem.get("EndName") or r_elem.get("Name") or "").strip()
                        r_unit = (r_elem.get("MeasureUnit") or "").strip()
                        r_qty = (r_elem.get("Quantity") or "").strip()
                        is_abs = 1 if r_tag == "AbstractResource" else 0
                        if r_code:
                            res_batch.append((
                                source_id,
                                supplement,
                                code_prefix,
                                work_code,
                                r_code,
                                r_name,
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
        (source_id, supplement, code_prefix, code, name, unit, nr_code, sp_code)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        norms_batch,
    )
    if res_batch:
        conn.executemany(
            """
            INSERT INTO fsnb_norm_resources
            (source_id, supplement, code_prefix, work_code, res_code, res_name, unit, quantity, is_abstract)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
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


def find_norm(
    code: str, code_prefix: str | None = None, supplement: str | None = None
) -> dict[str, Any] | None:
    """Поиск расценки ГЭСН по коду (например, '01-01-001-01') с возвратом ее ресурсов и НР/СП."""
    if not DB_PATH.exists():
        return None
    clean_code = code.strip()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        query = "SELECT * FROM fsnb_norms WHERE code = ?"
        params: list[Any] = [clean_code]
        if code_prefix:
            query += " AND code_prefix = ?"
            params.append(code_prefix.strip())
        if supplement:
            query += " AND supplement = ?"
            params.append(supplement.strip())
        query += " ORDER BY supplement DESC LIMIT 1"

        row = conn.execute(query, params).fetchone()
        if not row:
            return None

        norm_dict = dict(row)
        res_rows = conn.execute(
            """
            SELECT res_code, res_name, unit, quantity, is_abstract
            FROM fsnb_norm_resources
            WHERE work_code = ? AND code_prefix = ? AND supplement = ?
            """,
            (norm_dict["code"], norm_dict["code_prefix"], norm_dict["supplement"]),
        ).fetchall()
        norm_dict["resources"] = [dict(r) for r in res_rows]
        return norm_dict


def find_resource(code: str, supplement: str | None = None) -> dict[str, Any] | None:
    """Поиск ресурса ФСБЦ по коду КСР ('01.1.01.01-0002' или '91.01.01-014')."""
    if not DB_PATH.exists():
        return None
    clean_code = code.strip()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        if supplement:
            row = conn.execute(
                "SELECT * FROM fsbc_prices WHERE code = ? AND supplement = ? LIMIT 1",
                (clean_code, supplement.strip()),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM fsbc_prices WHERE code = ? ORDER BY supplement DESC LIMIT 1",
                (clean_code,),
            ).fetchone()
        return dict(row) if row else None
