"""Админ-API: пользователи, тарифы, все проекты, статистика.

Все маршруты требуют роль admin (Depends(require_admin)):
- GET/POST/PATCH/DELETE /api/admin/users
- GET/POST/PATCH/DELETE /api/admin/tariffs
- GET /api/admin/projects, DELETE /api/admin/projects/{id}
- GET /api/admin/stats
"""
from __future__ import annotations

import shutil
import sqlite3
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from loguru import logger

from app.api.deps import require_admin
from app.core.config import settings
from app.core import users_db
from app.api import projects as projects_api

router = APIRouter()


# ---------- Схемы ----------

class UserCreate(BaseModel):
    email: str
    password: str
    name: str = ""
    role: str = "user"
    tariff_id: Optional[int] = None
    tariff_days: Optional[int] = None  # срок действия тарифа в днях


class UserPatch(BaseModel):
    name: Optional[str] = None
    password: Optional[str] = None
    role: Optional[str] = None
    is_active: Optional[bool] = None
    tariff_id: Optional[int] = None  # null — снять тариф
    tariff_days: Optional[int] = None  # продлить на N дней от сейчас


class TariffCreate(BaseModel):
    name: str
    description: str = ""
    max_projects: Optional[int] = None
    max_checks_per_day: Optional[int] = None
    max_checks_per_month: Optional[int] = None
    max_file_mb: Optional[int] = None
    price: float = 0.0
    currency: str = "RUB"
    duration_days: Optional[int] = None
    is_active: bool = True


class TariffPatch(TariffCreate):
    name: Optional[str] = None  # имя можно не менять


# ---------- Хелперы ----------

def _user_row(con: sqlite3.Connection, u) -> dict:
    tariff = None
    if u["tariff_id"]:
        t = con.execute("SELECT name, max_projects FROM tariffs WHERE id=?", (u["tariff_id"],)).fetchone()
        if t:
            tariff = {"id": u["tariff_id"], "name": t["name"], "max_projects": t["max_projects"]}
    # Счётчик проектов — в projects.db (users.db его не содержит)
    pcon = projects_api._conn()
    try:
        projects_n = pcon.execute(
            "SELECT COUNT(*) AS n FROM projects WHERE owner_id=?", (u["id"],)
        ).fetchone()["n"]
    finally:
        pcon.close()
    return {
        "id": u["id"],
        "email": u["email"],
        "name": u["name"],
        "role": u["role"],
        "is_active": bool(u["is_active"]),
        "tariff": tariff,
        "tariff_expires_at": u["tariff_expires_at"],
        "created_at": u["created_at"],
        "last_login_at": u["last_login_at"],
        "projects_count": projects_n,
        "checks": users_db.checks_count(u["id"]),
    }


def _get_user_or_404(user_id: int):
    u = users_db.get_user_by_id(user_id)
    if u is None:
        raise HTTPException(status_code=404, detail=f"Пользователь {user_id} не найден")
    return u


# ---------- Пользователи ----------

@router.get("/users", summary="Список пользователей (гости — по флагу include_guests)")
async def list_users(include_guests: bool = False, admin=Depends(require_admin)):
    # Гости — ephemeral-записи анонимных посетителей (role='guest'); по
    # умолчанию не показываем, чтобы не засорять список реальных пользователей.
    con = users_db._conn()
    try:
        if include_guests:
            rows = con.execute("SELECT * FROM users ORDER BY id").fetchall()
        else:
            rows = con.execute(
                "SELECT * FROM users WHERE role<>'guest' ORDER BY id"
            ).fetchall()
        return {"users": [_user_row(con, u) for u in rows]}
    finally:
        con.close()


@router.post("/users", status_code=201, summary="Создать пользователя")
async def create_user(body: UserCreate, admin=Depends(require_admin)):
    email = (body.email or "").strip().lower()
    if "@" not in email or "." not in email:
        raise HTTPException(status_code=422, detail="Некорректный e-mail")
    if not body.password or len(body.password) < 6:
        raise HTTPException(status_code=422, detail="Пароль не менее 6 символов")
    if body.role not in ("user", "admin"):
        raise HTTPException(status_code=422, detail="Роль: user или admin")
    if users_db.get_user_by_email(email) is not None:
        raise HTTPException(status_code=409, detail="Пользователь с таким e-mail уже существует")
    if body.tariff_id is not None and users_db.get_tariff(body.tariff_id) is None:
        raise HTTPException(status_code=404, detail="Тариф не найден")
    uid = users_db.create_user(
        email=email,
        password=body.password,
        name=body.name,
        role=body.role,
        tariff_id=body.tariff_id,
        tariff_days=body.tariff_days,
    )
    logger.info(f"Админ {admin['email']} создал пользователя {email} (id={uid})")
    u = _get_user_or_404(uid)
    con = users_db._conn()
    try:
        return _user_row(con, u)
    finally:
        con.close()


@router.patch("/users/{user_id}", summary="Изменить пользователя (роль, тариф, блокировка, пароль)")
async def patch_user(user_id: int, body: UserPatch, admin=Depends(require_admin)):
    u = _get_user_or_404(user_id)
    updates: list[tuple[str, object]] = []
    if body.role is not None:
        if body.role not in ("user", "admin"):
            raise HTTPException(status_code=422, detail="Роль: user или admin")
        if u["id"] == admin["id"] and body.role != "admin":
            raise HTTPException(status_code=409, detail="Нельзя снять роль админа с самого себя")
        updates.append(("role", body.role))
    if body.is_active is not None:
        if u["id"] == admin["id"] and not body.is_active:
            raise HTTPException(status_code=409, detail="Нельзя заблокировать самого себя")
        updates.append(("is_active", 1 if body.is_active else 0))
    if body.name is not None:
        updates.append(("name", body.name.strip()))
    if body.password:
        if len(body.password) < 6:
            raise HTTPException(status_code=422, detail="Пароль не менее 6 символов")
        from app.core.security import hash_password

        updates.append(("password_hash", hash_password(body.password)))
    if body.tariff_id is not None:
        if users_db.get_tariff(body.tariff_id) is None:
            raise HTTPException(status_code=404, detail="Тариф не найден")
        updates.append(("tariff_id", body.tariff_id))
    if body.tariff_days is not None:
        from datetime import datetime, timedelta, timezone

        exp = (datetime.now(timezone.utc) + timedelta(days=body.tariff_days)).isoformat(timespec="seconds")
        updates.append(("tariff_expires_at", exp))
    if body.tariff_id is None and "tariff_id" in body.model_fields_set and body.tariff_days is None:
        updates.append(("tariff_id", None))  # явное снятие тарифа

    if updates:
        con = users_db._conn()
        try:
            with users_db._WRITE_LOCK:
                con.execute(
                    f"UPDATE users SET {', '.join(f'{k}=?' for k, _ in updates)} WHERE id=?",
                    (*[v for _, v in updates], user_id),
                )
                con.commit()
        finally:
            con.close()
    u2 = _get_user_or_404(user_id)
    con = users_db._conn()
    try:
        return _user_row(con, u2)
    finally:
        con.close()


@router.delete("/users/{user_id}", summary="Удалить пользователя (delete_projects=true — вместе с проектами)")
async def delete_user(user_id: int, delete_projects: bool = False, admin=Depends(require_admin)):
    if user_id == admin["id"]:
        raise HTTPException(status_code=409, detail="Нельзя удалить самого себя")
    u = _get_user_or_404(user_id)
    con = projects_api._conn()
    try:
        pids = [r["id"] for r in con.execute(
            "SELECT id FROM projects WHERE owner_id=?", (user_id,)
        ).fetchall()]
        if pids and not delete_projects:
            raise HTTPException(
                status_code=409,
                detail=f"У пользователя {len(pids)} проектов. Укажите delete_projects=true для удаления вместе с проектами.",
            )
        for pid in pids:
            con.execute("DELETE FROM project_files WHERE project_id=?", (pid,))
            con.execute("DELETE FROM projects WHERE id=?", (pid,))
        con.commit()
    finally:
        con.close()
    for pid in pids:
        shutil.rmtree(projects_api._project_dir(pid), ignore_errors=True)
    con = users_db._conn()
    try:
        with users_db._WRITE_LOCK:
            con.execute("DELETE FROM checks_log WHERE user_id=?", (user_id,))
            con.execute("DELETE FROM users WHERE id=?", (user_id,))
            con.commit()
    finally:
        con.close()
    logger.info(f"Админ {admin['email']} удалил пользователя {u['email']} (id={user_id}, проектов={len(pids)})")
    return {"ok": True, "deleted_projects": len(pids)}


# ---------- Тарифы ----------

@router.get("/tariffs", summary="Список тарифов (шаблоны)")
async def list_tariffs(admin=Depends(require_admin)):
    con = users_db._conn()
    try:
        rows = con.execute(
            "SELECT t.*, (SELECT COUNT(*) FROM users u WHERE u.tariff_id = t.id) AS users_count"
            " FROM tariffs t ORDER BY t.id"
        ).fetchall()
        return {"tariffs": [dict(r) for r in rows]}
    finally:
        con.close()


def _tariff_fields(body) -> dict:
    return {
        "description": body.description or "",
        "max_projects": body.max_projects,
        "max_checks_per_day": body.max_checks_per_day,
        "max_checks_per_month": body.max_checks_per_month,
        "max_file_mb": body.max_file_mb,
        "price": float(body.price or 0),
        "currency": body.currency or "RUB",
        "duration_days": body.duration_days,
        "is_active": 1 if body.is_active else 0,
    }


@router.post("/tariffs", status_code=201, summary="Создать тариф (шаблон)")
async def create_tariff(body: TariffCreate, admin=Depends(require_admin)):
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="Укажите название тарифа")
    con = users_db._conn()
    try:
        exists = con.execute("SELECT 1 FROM tariffs WHERE name=?", (name,)).fetchone()
        if exists:
            raise HTTPException(status_code=409, detail="Тариф с таким названием уже существует")
        f = _tariff_fields(body)
        with users_db._WRITE_LOCK:
            cur = con.execute(
                "INSERT INTO tariffs(name, description, max_projects, max_checks_per_day,"
                " max_checks_per_month, max_file_mb, price, currency, duration_days,"
                " is_active, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,datetime('now'))",
                (name, f["description"], f["max_projects"], f["max_checks_per_day"],
                 f["max_checks_per_month"], f["max_file_mb"], f["price"], f["currency"],
                 f["duration_days"], f["is_active"]),
            )
            con.commit()
            tid = cur.lastrowid
        row = con.execute("SELECT * FROM tariffs WHERE id=?", (tid,)).fetchone()
        return dict(row)
    finally:
        con.close()


@router.patch("/tariffs/{tariff_id}", summary="Изменить тариф")
async def patch_tariff(tariff_id: int, body: TariffPatch, admin=Depends(require_admin)):
    con = users_db._conn()
    try:
        row = con.execute("SELECT * FROM tariffs WHERE id=?", (tariff_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Тариф не найден")
        f = _tariff_fields(body)
        name = (body.name or row["name"]).strip() or row["name"]
        dup = con.execute(
            "SELECT 1 FROM tariffs WHERE name=? AND id<>?", (name, tariff_id)
        ).fetchone()
        if dup:
            raise HTTPException(status_code=409, detail="Тариф с таким названием уже существует")
        with users_db._WRITE_LOCK:
            con.execute(
                "UPDATE tariffs SET name=?, description=?, max_projects=?,"
                " max_checks_per_day=?, max_checks_per_month=?, max_file_mb=?, price=?,"
                " currency=?, duration_days=?, is_active=? WHERE id=?",
                (name, f["description"], f["max_projects"], f["max_checks_per_day"],
                 f["max_checks_per_month"], f["max_file_mb"], f["price"], f["currency"],
                 f["duration_days"], f["is_active"], tariff_id),
            )
            con.commit()
        row = con.execute("SELECT * FROM tariffs WHERE id=?", (tariff_id,)).fetchone()
        return dict(row)
    finally:
        con.close()


@router.delete("/tariffs/{tariff_id}", summary="Удалить тариф")
async def delete_tariff(tariff_id: int, admin=Depends(require_admin)):
    guest_tid = users_db.guest_tariff_id()
    if guest_tid and tariff_id == guest_tid:
        raise HTTPException(
            status_code=409,
            detail="Это гостевой тариф — он нужен для работы анонимных посетителей и не "
            "может быть удалён. Чтобы запретить гостевую работу, снимите флажок «Тариф активен».",
        )
    con = users_db._conn()
    try:
        n = con.execute("SELECT COUNT(*) AS n FROM users WHERE tariff_id=?", (tariff_id,)).fetchone()["n"]
        if n:
            raise HTTPException(
                status_code=409,
                detail=f"Тариф назначен {n} пользователям — сначала снимите его (или отключите тариф).",
            )
        with users_db._WRITE_LOCK:
            con.execute("DELETE FROM tariffs WHERE id=?", (tariff_id,))
            con.commit()
    finally:
        con.close()
    return {"ok": True}


# ---------- Проекты (все) ----------

@router.get("/projects", summary="Все проекты со владельцами")
async def admin_list_projects(admin=Depends(require_admin)):
    con = projects_api._conn()
    try:
        rows = con.execute(
            "SELECT p.*, (SELECT COUNT(*) FROM project_files f WHERE f.project_id = p.id)"
            " AS files_count, (SELECT COUNT(*) FROM audit_runs r WHERE r.project_id = p.id)"
            " AS runs_count"
            " FROM projects p ORDER BY p.id ASC"
        ).fetchall()
    finally:
        con.close()
    # owner_email берём отдельным запросом из users.db (другой файл БД — JOIN невозможен)
    owner_emails: dict[int, str] = {}
    ucon = users_db._conn()
    try:
        for u in ucon.execute("SELECT id, email FROM users").fetchall():
            owner_emails[int(u["id"])] = u["email"]
    finally:
        ucon.close()
    return {
        "projects": [
            {
                **projects_api._project_row(r),
                "files_count": r["files_count"],
                "runs_count": r["runs_count"],
                "owner_email": owner_emails.get(r["owner_id"]) if r["owner_id"] else None,
            }
            for r in rows
        ]
    }


@router.delete("/projects/{project_id}", summary="Удалить любой проект")
async def admin_delete_project(project_id: int, admin=Depends(require_admin)):
    con = projects_api._conn()
    try:
        row = con.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"Проект {project_id} не найден")
        with projects_api._WRITE_LOCK:
            con.execute("DELETE FROM project_files WHERE project_id=?", (project_id,))
            con.execute("DELETE FROM projects WHERE id=?", (project_id,))
            con.commit()
    finally:
        con.close()
    shutil.rmtree(projects_api._project_dir(project_id), ignore_errors=True)
    logger.info(f"Админ {admin['email']} удалил проект {project_id}")
    return {"ok": True}


# ---------- Статистика ----------

@router.get("/stats", summary="Сводка: пользователи, гости, проекты, проверки")
async def admin_stats(admin=Depends(require_admin)):
    uc = users_db._conn()
    pc = projects_api._conn()
    try:
        # Реальные пользователи (гости — ephemeral, считаются отдельно)
        users_total = uc.execute(
            "SELECT COUNT(*) AS n FROM users WHERE role<>'guest'"
        ).fetchone()["n"]
        users_active = uc.execute(
            "SELECT COUNT(*) AS n FROM users WHERE is_active=1 AND role<>'guest'"
        ).fetchone()["n"]
        guests_active = uc.execute(
            "SELECT COUNT(*) AS n FROM users WHERE role='guest'"
        ).fetchone()["n"]
        guest_ids = [
            int(r["id"])
            for r in uc.execute("SELECT id FROM users WHERE role='guest'").fetchall()
        ]
        guest_projects = 0
        if guest_ids:
            # JOIN по разным файлам БД невозможен — передаём id гостей в IN (...)
            qmarks = ",".join("?" * len(guest_ids))
            guest_projects = pc.execute(
                f"SELECT COUNT(*) AS n FROM projects WHERE owner_id IN ({qmarks})",
                guest_ids,
            ).fetchone()["n"]
        projects_total = pc.execute("SELECT COUNT(*) AS n FROM projects").fetchone()["n"]
        files_total = pc.execute("SELECT COUNT(*) AS n FROM project_files").fetchone()["n"]
        storage_bytes = pc.execute(
            "SELECT COALESCE(SUM(size),0) AS s FROM project_files"
        ).fetchone()["s"]
        checks = uc.execute("SELECT COUNT(*) AS n FROM checks_log").fetchone()["n"]
        today = uc.execute(
            "SELECT COUNT(*) AS n FROM checks_log WHERE created_at LIKE ? || '%'",
            (__import__("datetime").datetime.utcnow().strftime("%Y-%m-%d"),),
        ).fetchone()["n"]
        month = uc.execute(
            "SELECT COUNT(*) AS n FROM checks_log WHERE created_at LIKE ? || '%'",
            (__import__("datetime").datetime.utcnow().strftime("%Y-%m"),),
        ).fetchone()["n"]
        return {
            "users": {"total": users_total, "active": users_active},
            "guests": {
                "active": guests_active,
                "projects": guest_projects,
                "ttl_hours": int(getattr(settings, "GUEST_TTL_HOURS", 12) or 12),
            },
            "projects": {"total": projects_total, "files": files_total,
                         "storage_mb": round(storage_bytes / (1024 * 1024), 1)},
            "checks": {"total": checks, "today": today, "month": month},
        }
    finally:
        uc.close()
        pc.close()
