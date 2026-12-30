"""API проектов: создание, список, загрузка файлов (группой или папкой),
запуск пакетной проверки по уже сохранённым файлам проекта.
"""
import asyncio
import gzip
import io
import pickle
import json
import shutil
import sqlite3
import threading
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from loguru import logger

from app.core.config import settings
from app.parsers.package_parser import parse_uploaded_package
from app.validators.engine import AuditIssue, run_package_audit, export_issues_to_excel

from app.api.deps import (
    get_current_user,
    user_context,
    enforce_project_quota,
    enforce_file_size,
    enforce_and_log_check,
)

from fastapi import BackgroundTasks

router = APIRouter()
_AUDIT_SEMAPHORE = asyncio.Semaphore(2)

_DB_PATH = str(settings.PROJECTS_DB_PATH)
_WRITE_LOCK = threading.Lock()
_ALLOWED_EXT = (".gge", ".xml", ".gsfx", ".zip")
_PROJECT_COLUMNS = ("code", "obj_date", "price_zone", "address", "fsnb_label")

# Этап 0: обрезка протокола. Полный протокол всегда хранится в файле
# (JSONL — одна запись замечания на строку), в HTTP-ответ отдаётся только
# превью + агрегаты. Полный протокол доступен через пагинацию и Excel.
_PROTOCOL_PREVIEW_LIMIT = 1000      # максимум замечаний в ответе audit
_PER_DOC_PREVIEW_LIMIT = 200        # максимум замечаний на один документ в ответе
_TOP_RULES_IN_AGGREGATES = 20       # сколько правил в агрегатах "топ проблем"
_FINDINGS_PAGE_MAX = 1000           # максимум записей на страницу пагинации


def _conn() -> sqlite3.Connection:
    con = sqlite3.connect(_DB_PATH, timeout=30.0, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def init_projects_db() -> None:
    """Однократная инициализация и миграция схемы projects.db при старте сервера."""
    settings.PROJECTS_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = _conn()
    try:
        with _WRITE_LOCK:
            con.execute(
                "CREATE TABLE IF NOT EXISTS projects ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " name TEXT NOT NULL,"
                " code TEXT,"
                " obj_date TEXT,"
                " price_zone TEXT,"
                " address TEXT,"
                " created_at TEXT NOT NULL)"
            )
            existing = {r[1] for r in con.execute("PRAGMA table_info(projects)")}
            for col in _PROJECT_COLUMNS:
                if col not in existing:
                    con.execute(f"ALTER TABLE projects ADD COLUMN {col} TEXT")
            if "owner_id" not in existing:
                con.execute("ALTER TABLE projects ADD COLUMN owner_id INTEGER")
            
            from app.core import users_db
            adm = users_db.first_admin()
            if adm is not None:
                con.execute(
                    "UPDATE projects SET owner_id=? WHERE owner_id IS NULL",
                    (int(adm["id"]),),
                )

            con.execute(
                "CREATE TABLE IF NOT EXISTS project_files ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,"
                " filename TEXT NOT NULL,"
                " size INTEGER NOT NULL,"
                " uploaded_at TEXT NOT NULL)"
            )
            con.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS ux_project_files "
                "ON project_files(project_id, filename)"
            )
            con.execute(
                "CREATE TABLE IF NOT EXISTS audit_runs ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,"
                " started_at TEXT NOT NULL,"
                " finished_at TEXT,"
                " status TEXT NOT NULL DEFAULT 'running',"
                " total INTEGER,"
                " errors INTEGER,"
                " remarks INTEGER,"
                " notices INTEGER,"
                " files_count INTEGER,"
                " protocol_path TEXT)"
            )
            con.execute(
                "CREATE INDEX IF NOT EXISTS ix_audit_runs_project "
                "ON audit_runs(project_id, id)"
            )
            con.commit()
    finally:
        con.close()

def _recompute_project_fsnb_label(con: sqlite3.Connection, project_id: int) -> None:
    """Пересчитывает fsnb_label строго по актуальным файлам проекта на диске."""
    rows = con.execute(
        "SELECT filename FROM project_files WHERE project_id=? ORDER BY filename",
        (project_id,),
    ).fetchall()
    target_dir = _project_dir(project_id)
    labels: List[str] = []
    for r in rows:
        fpath = target_dir / r["filename"]
        if not fpath.exists():
            continue
        try:
            lbl = _fsnb_label_from_bytes(r["filename"], fpath.read_bytes())
        except Exception:
            lbl = None
        if lbl and lbl not in labels:
            labels.append(lbl)

    new_label = " + ".join(labels) if labels else None
    with _WRITE_LOCK:
        con.execute(
            "UPDATE projects SET fsnb_label=? WHERE id=?",
            (new_label, project_id),
        )
        con.commit()


def _project_dir(project_id: int) -> Path:
    base = Path(settings.LOCAL_STORAGE_PATH) / "projects" / str(project_id)
    base.mkdir(parents=True, exist_ok=True)
    return base


_FSNB_XML_SCAN_LIMIT = 5        # сколько XML внутри архива проверяем на реквизиты СНБ
_FSNB_FILE_MAX_BYTES = 30 * 1024 * 1024  # не сканируем файлы больше 30 МБ

_FSNB_2020_REG_MAP = {
    "356": ("базовая ред.", "876/пр"),
    "359": ("доп. 1", "172/пр"),
    "363": ("доп. 2", "294/пр"),
    "365": ("доп. 3", "352/пр"),
    "369": ("доп. 4", "636/пр"),
    "373": ("доп. 5", "51/пр"),
    "381": ("доп. 6", "321/пр"),
    "385": ("доп. 7", "408/пр"),
    "390": ("доп. 8", "746/пр"),
    "394": ("доп. 9", "962/пр"),
}

_FSNB_2020_ORDER_MAP = [
    ("962/пр", "доп. 9"),
    ("746/пр", "доп. 8"),
    ("408/пр", "доп. 7"),
    ("321/пр", "доп. 6"),
    ("51/пр", "доп. 5"),
    ("636/пр", "доп. 4"),
    ("352/пр", "доп. 3"),
    ("294/пр", "доп. 2"),
    ("172/пр", "доп. 1"),
    ("876/пр", "базовая ред."),
]


def _fsnb_scan_xml(xml_bytes: bytes) -> "dict | None":
    """Лёгкий поиск реквизитов сметно-нормативной базы в XML."""
    import re as _re
    from lxml import etree as _etree

    try:
        safe_parser = _etree.XMLParser(
            resolve_entities=False,
            no_network=True,
            dtd_validation=False,
            load_dtd=False,
            huge_tree=False,
        )
        root = _etree.fromstring(xml_bytes, parser=safe_parser)
    except Exception:
        root = None


    info = {"name": "", "reg_num": "", "reg_date": "", "addon": "", "schema": ""}

    def _t(node, tag: str) -> str:
        if node is None:
            return ""
        found = node.xpath(f".//*[local-name()='{tag}']")
        return (found[0].text or "").strip() if found and found[0].text else ""

    main = None
    if root is not None:
        info["schema"] = str(root.attrib.get("{http://w3.org}noNamespaceSchemaLocation") or "")
        found = root.xpath(".//*[local-name()='Legal']/*[local-name()='Main']")
        if not found:
            found = root.xpath(".//*[local-name()='SNB']")
        main = found[0] if found else None
    if main is not None:
        info["name"] = _t(main, "Name")
        info["reg_num"] = _t(main, "Num")
        info["reg_date"] = _t(main, "Date")
        info["addon"] = _t(main, "Orders") or _t(main, "Addon")

    if not info["name"]:
        probe = xml_bytes[:2_000_000].decode("utf-8", errors="ignore")
        m = _re.search(r"(?:ФСНБ|СНБ|ГЭСН|ФЕР)[\s\u00a0_-]*(20\d\d)", probe)
        if not m:
            m = _re.search(r"(?:FSNB|SNB)[\s_-]*(20\d\d)", probe, _re.IGNORECASE)
        if m:
            info["name"] = "ФСНБ-" + m.group(1)
        else:
            return None
    return info


def _fsnb_format_label(info: dict) -> str:
    """Формирует корректную метку вида «ФСНБ-2020, доп. 9 (пр. № 962/пр)» или «ФСНБ-2022, доп. 15»."""
    import re as _re

    name = (info.get("name") or "").strip()
    reg_num = str(info.get("reg_num") or "").strip()
    addon = str(info.get("addon") or "").strip()
    schema = str(info.get("schema") or "")
    combined_text = f"{name} {addon}"

    # 1. Проверяем принадлежность к ФСНБ-2020 (приказ 876/пр от 26.12.2019 и дополнения 1–9)
    is_2020 = (
        "876/пр" in combined_text
        or "ФСНБ-2020" in combined_text
        or "2019" in name
        or "2020" in name
        or reg_num in _FSNB_2020_REG_MAP
        or "BaseIndexMethod" in schema
    )
    if is_2020:
        if reg_num in _FSNB_2020_REG_MAP:
            addon_lbl, order_num = _FSNB_2020_REG_MAP[reg_num]
            return f"ФСНБ-2020, {addon_lbl} (пр. № {order_num})"
        for order_num, addon_lbl in _FSNB_2020_ORDER_MAP:
            if order_num in combined_text:
                return f"ФСНБ-2020, {addon_lbl} (пр. № {order_num})"
        return "ФСНБ-2020"

    # 2. ФСНБ-2022 и более поздние базы
    m = _re.search(r"(202[2-9]|203\d)", name)
    base = f"ФСНБ-{m.group(1)}" if m else "ФСНБ-2022"

    # Ищем явное указание на дополнение/изменение («доп. 15», «изм. 12», «ред. 15»), а не день месяца!
    m_addon = _re.search(r"(?:доп(?:олнение|\.)?|изм(?:енение|\.)?|ред(?:акция|\.)?)\s*№?\s*(\d{1,2})\b", addon, _re.IGNORECASE)
    if m_addon:
        return f"{base}, доп. {m_addon.group(1)}"

    # Если передан короткий числовой код дополнения в <Addon> (например, "15")
    if addon.isdigit() and len(addon) <= 2:
        return f"{base}, доп. {addon}"

    # Иначе берём номер последнего приказа Минстроя (вида 123/пр)
    orders_found = _re.findall(r"(\d+/пр)", addon, _re.IGNORECASE)
    if orders_found:
        return f"{base} (пр. № {orders_found[-1]})"

    if reg_num:
        return f"{base} (рег. № {reg_num})"
    return base


def _fsnb_label_from_bytes(filename: str, raw: bytes) -> "str | None":
    """Определяет метку ФСНБ по содержимому загруженного файла сметы (.gge / .xml).
    Архивы (.gsfx / .zip) не сканируются — по согласованию разбираем только gge."""
    ext = Path(filename).suffix.lower()
    if ext not in (".gge", ".xml") or len(raw) > _FSNB_FILE_MAX_BYTES:
        return None
    info = _fsnb_scan_xml(raw)
    if info:
        return _fsnb_format_label(info)
    return None


def _get_project_or_404(con: sqlite3.Connection, project_id: int) -> sqlite3.Row:
    row = con.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Проект {project_id} не найден")
    return row


def _require_project_access(con: sqlite3.Connection, project_id: int, user) -> sqlite3.Row:
    """Проект существует и доступен пользователю (владелец или админ); иначе 404."""
    row = con.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Проект {project_id} не найден")
    if user["role"] != "admin" and row["owner_id"] != user["id"]:
        raise HTTPException(status_code=404, detail=f"Проект {project_id} не найден")
    return row



def _get_run_or_404(con: sqlite3.Connection, project_id: int, run_id: int) -> sqlite3.Row:
    row = con.execute(
        "SELECT * FROM audit_runs WHERE id=? AND project_id=?", (run_id, project_id)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Проверка {run_id} не найдена в проекте {project_id}")
    return row


def _run_protocol_path(project_id: int, run_id: int) -> Path:
    base = Path(settings.LOCAL_STORAGE_PATH) / "projects" / str(project_id) / "protocols"
    base.mkdir(parents=True, exist_ok=True)
    return base / f"audit_{run_id}.jsonl"


class ProjectCreate(BaseModel):
    name: str = ""
    code: str = ""
    obj_date: str = ""
    price_zone: str = ""
    address: str = ""


def _project_row(r: sqlite3.Row) -> dict:
    return {
        "id": r["id"],
        "name": r["name"],
        "code": r["code"],
        "obj_date": r["obj_date"],
        "price_zone": r["price_zone"],
        "address": r["address"],
        "created_at": r["created_at"],
        "fsnb_label": r["fsnb_label"],
    }


@router.get("", summary="Список проектов")
async def list_projects(user=Depends(get_current_user)):
    con = _conn()
    try:
        if user["role"] == "admin":
            rows = con.execute(
                "SELECT p.*, (SELECT COUNT(*) FROM project_files f WHERE f.project_id = p.id)"
                " AS files_count FROM projects p ORDER BY p.id ASC"
            ).fetchall()
        else:
            rows = con.execute(
                "SELECT p.*, (SELECT COUNT(*) FROM project_files f WHERE f.project_id = p.id)"
                " AS files_count FROM projects p WHERE p.owner_id=? ORDER BY p.id ASC",
                (user["id"],),
            ).fetchall()
        return {
            "projects": [{**_project_row(r), "files_count": r["files_count"]} for r in rows]
        }
    finally:
        con.close()


@router.post("", status_code=201, summary="Создать проект")
async def create_project(body: ProjectCreate, user=Depends(get_current_user)):
    name = (body.name or "").strip()
    con = _conn()
    try:
        enforce_project_quota(con, user_context(user))
        with _WRITE_LOCK:
            cur = con.execute(
                "INSERT INTO projects(name, code, obj_date, price_zone, address, owner_id, created_at)"
                " VALUES(?, ?, ?, ?, ?, ?, ?)",
                (
                    name,
                    (body.code or "").strip() or None,
                    (body.obj_date or "").strip() or None,
                    (body.price_zone or "").strip() or None,
                    (body.address or "").strip() or None,
                    user["id"],
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                ),
            )
            project_id = cur.lastrowid
            if not name:
                con.execute(
                    "UPDATE projects SET name=? WHERE id=?", (f"Проект №{project_id}", project_id)
                )
            con.commit()
        row = con.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        return {**_project_row(row), "files_count": 0}
    finally:
        con.close()


@router.get("/{project_id}", summary="Проект с перечнем файлов")
async def get_project(project_id: int, user=Depends(get_current_user)):
    con = _conn()
    try:
        p = _require_project_access(con, project_id, user)
        files = con.execute(
            "SELECT id, filename, size, uploaded_at FROM project_files"
            " WHERE project_id=? ORDER BY filename",
            (project_id,),
        ).fetchall()
        return {
            **_project_row(p),
            "files": [
                {
                    "id": f["id"],
                    "filename": f["filename"],
                    "size": f["size"],
                    "uploaded_at": f["uploaded_at"],
                }
                for f in files
            ],
        }
    finally:
        con.close()


@router.delete("/{project_id}", summary="Удалить проект вместе с файлами")
async def delete_project(project_id: int, user=Depends(get_current_user)):
    con = _conn()
    try:
        _require_project_access(con, project_id, user)
        with _WRITE_LOCK:
            con.execute("DELETE FROM project_files WHERE project_id=?", (project_id,))
            con.execute("DELETE FROM projects WHERE id=?", (project_id,))
            con.commit()
    finally:
        con.close()

    shutil.rmtree(_project_dir(project_id), ignore_errors=True)
    logger.info(f"Проект {project_id} удалён вместе с файлами")
    return {"ok": True}


@router.post("/{project_id}/files", summary="Загрузить файлы в проект (группой или папкой)")
async def upload_project_files(
    project_id: int,
    files: List[UploadFile] = File(...),
    user=Depends(get_current_user),
):
    con = _conn()
    try:
        upload_ctx = user_context(user)
        _require_project_access(con, project_id, user)
        target_dir = _project_dir(project_id)
        saved = 0
        skipped: List[str] = []
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        fsnb_labels: List[str] = []

        for f in files:
            fname = Path(f.filename or "").name
            if not fname:
                skipped.append(f.filename or "")
                continue
            ext = Path(fname).suffix.lower()
            if ext not in _ALLOWED_EXT:
                skipped.append(fname)
                continue
            data = await f.read()
            enforce_file_size(upload_ctx, len(data), fname)
            (target_dir / fname).write_bytes(data)
            # Определяем редакцию ФСНБ из реквизитов СНБ загруженных смет
            try:
                _lbl = _fsnb_label_from_bytes(fname, data)
            except Exception:
                _lbl = None
            if _lbl and _lbl not in fsnb_labels:
                fsnb_labels.append(_lbl)
            with _WRITE_LOCK:
                con.execute(
                    "INSERT INTO project_files(project_id, filename, size, uploaded_at)"
                    " VALUES(?, ?, ?, ?)"
                    " ON CONFLICT(project_id, filename)"
                    " DO UPDATE SET size=excluded.size, uploaded_at=excluded.uploaded_at",
                    (project_id, fname, len(data), now),
                )
                con.commit()
            saved += 1
            _invalidate_package_cache(project_id)

        _recompute_project_fsnb_label(con, project_id)

        rows = con.execute(
            "SELECT id, filename, size, uploaded_at FROM project_files"
            " WHERE project_id=? ORDER BY filename",
            (project_id,),
        ).fetchall()
        return {
            "saved": saved,
            "skipped": skipped,
            "files": [
                {
                    "id": r["id"],
                    "filename": r["filename"],
                    "size": r["size"],
                    "uploaded_at": r["uploaded_at"],
                }
                for r in rows
            ],
        }
    finally:
        con.close()


@router.delete("/{project_id}/files/{file_id}", summary="Удалить файл из проекта")
async def delete_project_file(project_id: int, file_id: int, user=Depends(get_current_user)):
    con = _conn()
    try:
        _require_project_access(con, project_id, user)
        row = con.execute(
            "SELECT id, filename FROM project_files WHERE id=? AND project_id=?",
            (file_id, project_id),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Файл не найден в проекте")
        with _WRITE_LOCK:
            con.execute("DELETE FROM project_files WHERE id=?", (file_id,))
            con.commit()
            _invalidate_package_cache(project_id)
    finally:
        con.close()
    (_project_dir(project_id) / row["filename"]).unlink(missing_ok=True)
    return {"ok": True}

_PARSER_CACHE_VERSION = "3.01.4"


def _package_cache_path(project_id: int) -> Path:
    cache_dir = _project_dir(project_id) / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / "parsed_package.pkl.gz"


def _invalidate_package_cache(project_id: int) -> None:
    cache_file = _project_dir(project_id) / "cache" / "parsed_package.pkl.gz"
    cache_file.unlink(missing_ok=True)


def _compute_files_signature(project_id: int) -> list[tuple[str, int, int]]:
    target_dir = _project_dir(project_id)
    sig: list[tuple[str, int, int]] = []
    for p in sorted(target_dir.iterdir()):
        if p.is_file() and p.suffix.lower() in _ALLOWED_EXT:
            st = p.stat()
            sig.append((p.name, st.st_size, st.st_mtime_ns))
    return sig


def _get_or_parse_package_sync(project_id: int, raw_files: list[tuple[str, bytes]]) -> dict:
    """Возвращает разобранный package из дискового кэша проекта или парсит и сохраняет его."""
    sig = _compute_files_signature(project_id)
    cache_path = _package_cache_path(project_id)

    if cache_path.exists():
        try:
            with gzip.open(cache_path, "rb") as f:
                cached = pickle.load(f)
            if (
                isinstance(cached, dict)
                and cached.get("version") == _PARSER_CACHE_VERSION
                and cached.get("signature") == sig
                and isinstance(cached.get("package"), dict)
            ):
                logger.debug(f"Проект {project_id}: пакет загружен из кэша ({len(sig)} файлов)")
                return cached["package"]
        except Exception as exc:
            logger.warning(f"Проект {project_id}: ошибка чтения кэша пакета ({exc}), перепарсинг")

    package = parse_uploaded_package(raw_files)
    # Исключаем сырые байты вложений из дискового кэша, чтобы не раздувать файл
    cacheable_pkg = {k: v for k, v in package.items() if k != "attached_files_data"}
    try:
        tmp_path = cache_path.with_suffix(".tmp")
        with gzip.open(tmp_path, "wb", compresslevel=3) as f:
            pickle.dump(
                {"version": _PARSER_CACHE_VERSION, "signature": sig, "package": cacheable_pkg},
                f,
                protocol=pickle.HIGHEST_PROTOCOL,
            )
        tmp_path.replace(cache_path)
    except Exception as exc:
        logger.warning(f"Проект {project_id}: не удалось сохранить кэш пакета ({exc})")

    return package


def _load_project_files_sync(project_id: int) -> list[tuple[str, bytes]]:
    con = _conn()
    try:
        _get_project_or_404(con, project_id)
        rows = con.execute(
            "SELECT filename FROM project_files WHERE project_id=? ORDER BY filename",
            (project_id,),
        ).fetchall()
    finally:
        con.close()

    target_dir = _project_dir(project_id)
    raw_files: list[tuple[str, bytes]] = []
    for r in rows:
        path = target_dir / r["filename"]
        if path.exists():
            raw_files.append((r["filename"], path.read_bytes()))
    if not raw_files:
        raise HTTPException(
            status_code=400,
            detail="В проекте нет файлов для проверки. Загрузите .gge / .gsfx / .xml / .zip",
        )
    return raw_files

def _run_documents_sync(project_id: int) -> dict:
    from app.services.indices_service import get_missing_split_forms_for_package

    raw_files = _load_project_files_sync(project_id)
    package = _get_or_parse_package_sync(project_id, raw_files)
    light_docs = []
    for doc in package.get("documents", list()):
        d = {k: v for k, v in doc.items() if k not in ("raw_xml", "attached_files_data")}
        light_docs.append(d)
    return {
        "documents": light_docs,
        "missing_split_forms": get_missing_split_forms_for_package(package),
    }

def _create_audit_run_sync(project_id: int) -> int:
    con = _conn()
    try:
        with _WRITE_LOCK:
            cur = con.execute(
                "INSERT INTO audit_runs(project_id, started_at, status) VALUES(?, ?, 'running')",
                (project_id, datetime.now(timezone.utc).isoformat(timespec="seconds")),
            )
            con.commit()
            return int(cur.lastrowid)
    finally:
        con.close()


def _audit_pipeline_sync(project_id: int, run_id: int,
                         rules: Optional[List[str]], is_reexamination: bool) -> dict:
    
    """Полная проверка пакета. Полный протокол пишется в JSONL-файл (построчно,
    без накопления в памяти), в HTTP-ответ уходит превью (первые
    _PROTOCOL_PREVIEW_LIMIT записей) + агрегаты. Причина: сериализация сотен
    тысяч замечаний в JSON добавляет ~1,5 ГБ и приводит к OOM (см. отчёт
    нагрузочного теста).
    То же самое, что раньше делал _run_audit_sync, но для заранее созданного рана."""

    status = "error"
    finished_at: Optional[str] = None
    counts = {"total": 0, "errors": 0, "remarks": 0, "notices": 0}
    protocol_path: Optional[Path] = None
    raw_files: list[tuple[str, bytes]] = []
    try:
        raw_files = _load_project_files_sync(project_id)
        package = _get_or_parse_package_sync(project_id, raw_files)
        issues = run_package_audit(
            raw_files, package, selected_rules=rules, is_reexamination=is_reexamination
        )

        counts = {
            "total": len(issues),
            "errors": sum(1 for i in issues if i.severity == "Ошибка"),
            "remarks": sum(1 for i in issues if i.severity == "Замечание"),
            "notices": sum(1 for i in issues if i.severity == "Уведомление"),
        }

        # 1. Полный протокол — в файл, построчно (память не удваивается).
        protocol_path = _run_protocol_path(project_id, run_id)
        with protocol_path.open("w", encoding="utf-8") as f:
            for issue in issues:
                f.write(issue.model_dump_json())
                f.write("\n")

        # 2. Агрегаты (счётчики — дёшево) и превью (ограничено).
        by_document: dict[str, dict] = {}
        by_rule_counter: Counter = Counter()
        preview_all: list[dict] = []
        preview_by_file: dict[str, list[dict]] = {}
        for issue in issues:
            key = issue.filename or "Пакет в целом"
            d = by_document.setdefault(
                key,
                {"filename": key, "total": 0, "errors": 0, "remarks": 0, "notices": 0},
            )
            d["total"] += 1
            if issue.severity == "Ошибка":
                d["errors"] += 1
            elif issue.severity == "Замечание":
                d["remarks"] += 1
            elif issue.severity == "Уведомление":
                d["notices"] += 1
            by_rule_counter[(issue.rule_code, issue.check_name or issue.group)] += 1

            if len(preview_all) < _PROTOCOL_PREVIEW_LIMIT:
                preview_all.append(issue.model_dump())
            per_doc = preview_by_file.setdefault(key, [])
            if len(per_doc) < _PER_DOC_PREVIEW_LIMIT:
                per_doc.append(issue.model_dump())

        by_rule = [
            {"rule_code": code, "check_name": name, "total": total}
            for (code, name), total in by_rule_counter.most_common(_TOP_RULES_IN_AGGREGATES)
        ]
        by_document_list = sorted(by_document.values(), key=lambda x: -x["total"])

        result = {
            "documents": package["documents"],
            "protocol_all": preview_all,
            "protocol_by_document": preview_by_file,
            "summary": counts,
            "run_id": run_id,
            "full_count": counts["total"],
            "returned": len(preview_all),
            "truncated": counts["total"] > len(preview_all),
            "aggregates": {
                "by_document": by_document_list,
                "by_rule": by_rule,
            },
        }
        status = "done"
        finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return result
    except Exception:
        finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        raise
    finally:
        con = _conn()
        try:
            with _WRITE_LOCK:
                con.execute(
                    "UPDATE audit_runs SET status=?, finished_at=?, total=?, errors=?,"
                    " remarks=?, notices=?, files_count=?, protocol_path=? WHERE id=?",
                    (
                        status,
                        finished_at,
                        counts["total"],
                        counts["errors"],
                        counts["remarks"],
                        counts["notices"],
                        len(raw_files),
                        str(protocol_path) if protocol_path else None,
                        run_id,
                    ),
                )
                con.commit()
        finally:
            con.close()


def _run_audit_excel_sync(project_id: int, rules: Optional[List[str]], is_reexamination: bool):
    raw_files = _load_project_files_sync(project_id)
    package = _get_or_parse_package_sync(project_id, raw_files)
    issues = run_package_audit(
        raw_files, package, selected_rules=rules, is_reexamination=is_reexamination
    )
    return export_issues_to_excel(issues)

def _ensure_project_has_files_sync(project_id: int) -> None:
    con = _conn()
    try:
        _get_project_or_404(con, project_id)
        row = con.execute(
            "SELECT COUNT(*) FROM project_files WHERE project_id=?", (project_id,)
        ).fetchone()
    finally:
        con.close()
    if not row[0]:
        raise HTTPException(status_code=400, detail="В проекте нет файлов для проверки")


@router.get(
    "/{project_id}/documents",
    summary="Разбор сохранённых файлов проекта: экранные формы документов (без проверок)",
)
async def project_documents(project_id: int, user=Depends(get_current_user)):
    con = _conn()
    try:
        _require_project_access(con, project_id, user)
    finally:
        con.close()
    return await asyncio.to_thread(_run_documents_sync, project_id)

@router.post("/{project_id}/audit", summary="Запустить проверку (фоново), возвращает run_id")
async def audit_project(
    project_id: int,
    background: BackgroundTasks,
    rules: Optional[List[str]] = Query(None, description="Коды правил (если пусто — все)"),
    is_reexamination: bool = Query(False, description="Повторная экспертиза"),
    user=Depends(get_current_user),
):
    con = _conn()
    try:
        _require_project_access(con, project_id, user)
    finally:
        con.close()
    enforce_and_log_check(project_id, user_context(user))
    await asyncio.to_thread(_ensure_project_has_files_sync, project_id)    # 400/404 до создания рана
    run_id = _create_audit_run_sync(project_id)
    background.add_task(_run_audit_background, project_id, run_id, rules, is_reexamination)
    return {"run_id": run_id, "status": "running", "project_id": project_id}

async def _run_audit_background(project_id: int, run_id: int, rules, is_reexamination):
    async with _AUDIT_SEMAPHORE:              # семафор переехал из HTTP-слоя сюда
        await asyncio.to_thread(_audit_pipeline_sync, project_id, run_id, rules, is_reexamination)

@router.post("/{project_id}/audit-sync", summary="Старое синхронное поведение (для совместимости)")
async def audit_project_sync(
    project_id: int,
    rules: Optional[List[str]] = Query(None),
    is_reexamination: bool = Query(False),
    user=Depends(get_current_user),
):
    con = _conn()
    try:
        _require_project_access(con, project_id, user)
    finally:
        con.close()
    enforce_and_log_check(project_id, user_context(user))
    async with _AUDIT_SEMAPHORE:
        return await asyncio.to_thread(_run_audit_sync_legacy, project_id, rules, is_reexamination)

@router.post("/{project_id}/audit-excel", summary="Проверить проект и скачать Protocol_Audit.xlsx")
async def audit_project_excel(
    project_id: int,
    rules: Optional[List[str]] = Query(None),
    is_reexamination: bool = Query(False),
    user=Depends(get_current_user),
):
    con = _conn()
    try:
        _require_project_access(con, project_id, user)
    finally:
        con.close()
    enforce_and_log_check(project_id, user_context(user))
    async with _AUDIT_SEMAPHORE:
        excel_stream = await asyncio.to_thread(
            _run_audit_excel_sync, project_id, rules, is_reexamination
        )
    return StreamingResponse(
        excel_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Protocol_Audit.xlsx"'},
    )


@router.get("/{project_id}/audit-runs", summary="История проверок проекта")
async def list_audit_runs(project_id: int, user=Depends(get_current_user)):
    con = _conn()
    try:
        _require_project_access(con, project_id, user)
        rows = con.execute(
            "SELECT id, started_at, finished_at, status, total, errors, remarks, notices,"
            " files_count, protocol_path FROM audit_runs WHERE project_id=?"
            " ORDER BY id DESC LIMIT 50",
            (project_id,),
        ).fetchall()
        runs = []
        for r in rows:
            d = dict(r)
            d["has_protocol"] = bool(d.get("protocol_path") and Path(d["protocol_path"]).exists())
            d.pop("protocol_path", None)
            runs.append(d)
        return {"runs": runs}
    finally:
        con.close()


def _findings_page_sync(
    project_id: int,
    run_id: int,
    offset: int,
    limit: int,
    severity: Optional[str],
    rule_code: Optional[str],
    filename: Optional[str],
) -> dict:
    """Постраничное чтение полного протокола из JSONL-файла. Файл читается
    построчно (стрим), память не зависит от размера протокола."""
    con = _conn()
    try:
        run = _get_run_or_404(con, project_id, run_id)
    finally:
        con.close()

    path = Path(run["protocol_path"]) if run["protocol_path"] else None
    if not path or not path.exists():
        raise HTTPException(
            status_code=404, detail="Полный протокол этой проверки не сохранён"
        )

    items: List[dict] = []
    matched = 0
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            it = json.loads(line)
            if severity and it.get("severity") != severity:
                continue
            if rule_code and it.get("rule_code") != rule_code:
                continue
            if filename and (it.get("filename") or "Пакет в целом") != filename:
                continue
            if matched >= offset and len(items) < limit:
                items.append(it)
            matched += 1
    return {"total": matched, "offset": offset, "limit": limit, "items": items}


@router.get(
    "/{project_id}/audit-runs/{run_id}/findings",
    summary="Пагинация замечаний сохранённой проверки (полный протокол)",
)
async def audit_run_findings(
    project_id: int,
    run_id: int,
    offset: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=_FINDINGS_PAGE_MAX),
    severity: Optional[str] = Query(None, description="Ошибка | Замечание | Уведомление"),
    rule_code: Optional[str] = Query(None, description="Код правила"),
    filename: Optional[str] = Query(None, description="Имя файла документа"),
    user=Depends(get_current_user),
):
    con = _conn()
    try:
        _require_project_access(con, project_id, user)
    finally:
        con.close()
    return await asyncio.to_thread(
        _findings_page_sync, project_id, run_id, offset, limit, severity, rule_code, filename
    )

def _load_saved_run_result_sync(project_id: int, run_id: int) -> dict:
    """Собирает объект AuditResult из сохранённого JSONL-протокола и кэша пакета."""
    con = _conn()
    try:
        run = _get_run_or_404(con, project_id, run_id)
    finally:
        con.close()

    if run["status"] != "done":
        return {
            "run_id": run_id,
            "status": run["status"],          # 'running' или 'error'
            "started_at": run["started_at"],
            "finished_at": run["finished_at"],
            "total": run["total"], "errors": run["errors"],
            "remarks": run["remarks"], "notices": run["notices"],
        }
    
    path = Path(run["protocol_path"]) if run["protocol_path"] else None
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail="Файл протокола этой проверки не найден")

    raw_files = _load_project_files_sync(project_id)
    package = _get_or_parse_package_sync(project_id, raw_files)

    by_document: dict[str, dict] = {}
    by_rule_counter: Counter = Counter()
    preview_all: list[dict] = []
    preview_by_file: dict[str, list[dict]] = {}
    counts = {"total": 0, "errors": 0, "remarks": 0, "notices": 0}

    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            it = json.loads(line)
            counts["total"] += 1
            sev = it.get("severity")
            if sev == "Ошибка":
                counts["errors"] += 1
            elif sev == "Замечание":
                counts["remarks"] += 1
            elif sev == "Уведомление":
                counts["notices"] += 1

            key = it.get("filename") or "Пакет в целом"
            d = by_document.setdefault(
                key,
                {"filename": key, "total": 0, "errors": 0, "remarks": 0, "notices": 0},
            )
            d["total"] += 1
            if sev == "Ошибка":
                d["errors"] += 1
            elif sev == "Замечание":
                d["remarks"] += 1
            elif sev == "Уведомление":
                d["notices"] += 1

            by_rule_counter[(it.get("rule_code") or "", it.get("check_name") or it.get("group") or "")] += 1

            if len(preview_all) < _PROTOCOL_PREVIEW_LIMIT:
                preview_all.append(it)
            per_doc = preview_by_file.setdefault(key, [])
            if len(per_doc) < _PER_DOC_PREVIEW_LIMIT:
                per_doc.append(it)

    by_rule = [
        {"rule_code": code, "check_name": name, "total": total}
        for (code, name), total in by_rule_counter.most_common(_TOP_RULES_IN_AGGREGATES)
    ]
    by_document_list = sorted(by_document.values(), key=lambda x: -x["total"])

    return {
        "documents": package.get("documents", []),
        "protocol_all": preview_all,
        "protocol_by_document": preview_by_file,
        "summary": counts,
        "run_id": run_id,
        "full_count": counts["total"],
        "returned": len(preview_all),
        "truncated": counts["total"] > len(preview_all),
        "aggregates": {
            "by_document": by_document_list,
            "by_rule": by_rule,
        },
    }

def _run_audit_sync_legacy(project_id: int, rules: Optional[List[str]],
                           is_reexamination: bool) -> dict:
    run_id = _create_audit_run_sync(project_id)
    return _audit_pipeline_sync(project_id, run_id, rules, is_reexamination)


@router.get(
    "/{project_id}/audit-runs/{run_id}",
    summary="Получить сохранённый результат проверки (превью + агрегаты) без повторного запуска",
)
async def get_audit_run_result(project_id: int, run_id: int, user=Depends(get_current_user)):
    con = _conn()
    try:
        _require_project_access(con, project_id, user)
        run = _get_run_or_404(con, project_id, run_id)
    finally:
        con.close()

    if run["status"] != "done":
        return {
            "run_id": run_id,
            "status": run["status"],          # 'running' или 'error'
            "started_at": run["started_at"],
            "finished_at": run["finished_at"],
            "total": run["total"], "errors": run["errors"],
            "remarks": run["remarks"], "notices": run["notices"],
        }

    result = await asyncio.to_thread(_load_saved_run_result_sync, project_id, run_id)
    result["status"] = "done"        # <- ключ, которого ждёт поллинг
    result["started_at"] = run["started_at"]
    result["finished_at"] = run["finished_at"]
    return result

def _run_excel_from_protocol_sync(
    project_id: int,
    run_id: int,
    severity: Optional[str] = None,
    rule_code: Optional[str] = None,
    filename: Optional[str] = None,
):
    con = _conn()
    try:
        run = _get_run_or_404(con, project_id, run_id)
    finally:
        con.close()
    path = Path(run["protocol_path"]) if run["protocol_path"] else None
    if not path or not path.exists():
        raise HTTPException(
            status_code=404, detail="Полный протокол этой проверки не сохранён"
        )
    # Выгрузка по установленному фильтру (значимость/правило/документ):
    # протокол фильтруется теми же условиями, что и постраничный просмотр,
    # Excel собирается на лету (без кэша — комбинаций фильтра много).
    if severity or rule_code or filename:
        issues: List[AuditIssue] = []
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                it = json.loads(line)
                if severity and it.get("severity") != severity:
                    continue
                if rule_code and it.get("rule_code") != rule_code:
                    continue
                if filename and (it.get("filename") or "Пакет в целом") != filename:
                    continue
                issues.append(AuditIssue(**it))
        return io.BytesIO(export_issues_to_excel(issues).getvalue())
    # Полный протокол: кэш готового Excel рядом с JSONL — книга собирается
    # один раз, повторные скачивания отдают файл с диска без пересборки.
    excel_path = path.with_suffix(".xlsx")
    if not excel_path.exists() or excel_path.stat().st_mtime < path.stat().st_mtime:
        issues = []
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    issues.append(AuditIssue(**json.loads(line)))
        excel_stream = export_issues_to_excel(issues)
        tmp_path = excel_path.with_suffix(".xlsx.tmp")
        with tmp_path.open("wb") as out:
            out.write(excel_stream.getvalue())
        tmp_path.replace(excel_path)
    return io.BytesIO(excel_path.read_bytes())


@router.get(
    "/{project_id}/audit-runs/{run_id}/protocol-excel",
    summary="Полный Protocol_Audit.xlsx из сохранённого протокола (без повторной проверки)",
)
async def audit_run_protocol_excel(
    project_id: int,
    run_id: int,
    severity: Optional[str] = None,
    rule_code: Optional[str] = None,
    filename: Optional[str] = None,
    user=Depends(get_current_user),
):
    con = _conn()
    try:
        _require_project_access(con, project_id, user)
    finally:
        con.close()
    excel_stream = await asyncio.to_thread(
        _run_excel_from_protocol_sync, project_id, run_id, severity, rule_code, filename
    )
    return StreamingResponse(
        excel_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Protocol_Audit.xlsx"'},
    )

# Роут POST /{project_id}/protocol-excel удалён: он требовал передавать весь
# протокол JSON-ом из браузера (тяжело и при обрезке давал неполный Excel).
# Обе кнопки скачивания работают через лёгкий
# GET /{project_id}/audit-runs/{run_id}/protocol-excel (Excel из сохранённого
# JSONL прогона, с кэшем готового файла).
