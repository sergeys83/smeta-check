"""API проектов: создание, список, загрузка файлов (группой или папкой),
запуск пакетной проверки по уже сохранённым файлам проекта.
"""
import asyncio
import shutil
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Body, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from loguru import logger

from app.core.config import settings
from app.parsers.package_parser import parse_uploaded_package
from app.validators.engine import AuditIssue, run_package_audit, export_issues_to_excel

router = APIRouter()

_DB_PATH = str(settings.PROJECTS_DB_PATH)
_WRITE_LOCK = threading.Lock()
_ALLOWED_EXT = (".gge", ".xml", ".gsfx", ".zip")
_PROJECT_COLUMNS = ("code", "obj_date", "price_zone", "address")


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
            con.commit()
    finally:
        con.close()


def _project_dir(project_id: int) -> Path:
    base = Path(settings.LOCAL_STORAGE_PATH) / "projects" / str(project_id)
    base.mkdir(parents=True, exist_ok=True)
    return base


def _get_project_or_404(con: sqlite3.Connection, project_id: int) -> sqlite3.Row:
    row = con.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Проект {project_id} не найден")
    return row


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
    }


@router.get("", summary="Список проектов")
async def list_projects():
    con = _conn()
    try:
        rows = con.execute(
            "SELECT p.*, (SELECT COUNT(*) FROM project_files f WHERE f.project_id = p.id)"
            " AS files_count FROM projects p ORDER BY p.id ASC"
        ).fetchall()
        return {
            "projects": [{**_project_row(r), "files_count": r["files_count"]} for r in rows]
        }
    finally:
        con.close()


@router.post("", status_code=201, summary="Создать проект")
async def create_project(body: ProjectCreate):
    name = (body.name or "").strip()
    con = _conn()
    try:
        with _WRITE_LOCK:
            cur = con.execute(
                "INSERT INTO projects(name, code, obj_date, price_zone, address, created_at)"
                " VALUES(?, ?, ?, ?, ?, ?)",
                (
                    name,
                    (body.code or "").strip() or None,
                    (body.obj_date or "").strip() or None,
                    (body.price_zone or "").strip() or None,
                    (body.address or "").strip() or None,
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
async def get_project(project_id: int):
    con = _conn()
    try:
        p = _get_project_or_404(con, project_id)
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
async def delete_project(project_id: int):
    con = _conn()
    try:
        _get_project_or_404(con, project_id)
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
):
    con = _conn()
    try:
        _get_project_or_404(con, project_id)
        target_dir = _project_dir(project_id)
        saved = 0
        skipped: List[str] = []
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")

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
            (target_dir / fname).write_bytes(data)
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
async def delete_project_file(project_id: int, file_id: int):
    con = _conn()
    try:
        _get_project_or_404(con, project_id)
        row = con.execute(
            "SELECT id, filename FROM project_files WHERE id=? AND project_id=?",
            (file_id, project_id),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Файл не найден в проекте")
        with _WRITE_LOCK:
            con.execute("DELETE FROM project_files WHERE id=?", (file_id,))
            con.commit()
    finally:
        con.close()
    (_project_dir(project_id) / row["filename"]).unlink(missing_ok=True)
    return {"ok": True}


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
    raw_files = _load_project_files_sync(project_id)
    package = parse_uploaded_package(raw_files)
    return {"documents": package["documents"]}


def _run_audit_sync(project_id: int, rules: Optional[List[str]], is_reexamination: bool) -> dict:
    raw_files = _load_project_files_sync(project_id)
    package = parse_uploaded_package(raw_files)
    issues = run_package_audit(
        raw_files, package, selected_rules=rules, is_reexamination=is_reexamination
    )
    issues_by_file: dict[str, list] = {}
    for issue in issues:
        key = issue.filename or "Пакет в целом"
        issues_by_file.setdefault(key, []).append(issue.model_dump())
    return {
        "documents": package["documents"],
        "protocol_all": [i.model_dump() for i in issues],
        "protocol_by_document": issues_by_file,
        "summary": {
            "total": len(issues),
            "errors": sum(1 for i in issues if i.severity == "Ошибка"),
            "remarks": sum(1 for i in issues if i.severity == "Замечание"),
            "notices": sum(1 for i in issues if i.severity == "Уведомление"),
        },
    }


def _run_audit_excel_sync(project_id: int, rules: Optional[List[str]], is_reexamination: bool):
    raw_files = _load_project_files_sync(project_id)
    package = parse_uploaded_package(raw_files)
    issues = run_package_audit(
        raw_files, package, selected_rules=rules, is_reexamination=is_reexamination
    )
    return export_issues_to_excel(issues)


@router.get(
    "/{project_id}/documents",
    summary="Разбор сохранённых файлов проекта: экранные формы документов (без проверок)",
)
async def project_documents(project_id: int):
    return await asyncio.to_thread(_run_documents_sync, project_id)


@router.post("/{project_id}/audit", summary="Проверить сохранённые файлы проекта (JSON для фронтенда)")
async def audit_project(
    project_id: int,
    rules: Optional[List[str]] = Query(None, description="Коды правил (если пусто — все)"),
    is_reexamination: bool = Query(False, description="Повторная экспертиза"),
):
    return await asyncio.to_thread(_run_audit_sync, project_id, rules, is_reexamination)


@router.post("/{project_id}/audit-excel", summary="Проверить проект и скачать Protocol_Audit.xlsx")
async def audit_project_excel(
    project_id: int,
    rules: Optional[List[str]] = Query(None),
    is_reexamination: bool = Query(False),
):
    excel_stream = await asyncio.to_thread(
        _run_audit_excel_sync, project_id, rules, is_reexamination
    )
    return StreamingResponse(
        excel_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Protocol_Audit.xlsx"'},
    )


@router.post(
    "/{project_id}/protocol-excel",
    summary="Выгрузить Protocol_Audit.xlsx из переданного протокола (без запуска проверок)",
)
async def protocol_excel_from_issues(
    project_id: int,
    payload: dict = Body(...),
):
    """Принимает JSON {protocol_all: [...]} (или просто список issues) и заполняет
    шаблон Protocol_Audit.xlsx без повторного запуска проверок. Используется
    кнопкой «Excel-протокол», когда протокол уже получен кнопкой «Проверить»."""
    con = _conn()
    try:
        _get_project_or_404(con, project_id)
    finally:
        con.close()
    raw_issues = payload.get("protocol_all") if isinstance(payload, dict) else payload
    if not isinstance(raw_issues, list):
        raise HTTPException(status_code=422, detail="Ожидается {protocol_all: [...]} или список issues")
    issues = [AuditIssue(**{k: v for k, v in (it or {}).items() if k in AuditIssue.model_fields})
              for it in raw_issues]
    excel_stream = await asyncio.to_thread(export_issues_to_excel, issues)
    return StreamingResponse(
        excel_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Protocol_Audit.xlsx"'},
    )
