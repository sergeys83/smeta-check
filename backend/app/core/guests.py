"""Гостевой режим: очистка просроченных гостевых учётных записей.

Каждый анонимный посетитель получает временную учётную запись role='guest'
с тарифом «Гостевой» (лимиты редактируются в админ-панели). Через
GUEST_TTL_HOURS часов (по умолчанию 12) учётная запись гостя и все его
проекты удаляются: при старте сервера и далее каждые 30 минут фоновой
задачей _guest_cleanup_loop (app/main.py).

Проекты лежат в projects.db — это другой файл БД, поэтому соединение
к нему открывается лениво внутри функции (без циклического импорта).
"""
from __future__ import annotations

import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from loguru import logger

from app.core import users_db
from app.core.config import settings


def _cutoff_iso() -> str:
    """Грань времени: гости, созданные раньше, подлежат удалению."""
    ttl_hours = int(getattr(settings, "GUEST_TTL_HOURS", 12) or 12)
    return (
        datetime.now(timezone.utc) - timedelta(hours=ttl_hours)
    ).isoformat(timespec="seconds")


def cleanup_expired_guests() -> int:
    """Удаляет гостей старше GUEST_TTL_HOURS вместе с их проектами и файлами.

    Возвращает количество удалённых гостевых учётных записей. Очистка
    идемпотентна: если просроченных гостей нет — ничего не делает.
    """
    from app.api import projects as projects_api

    cutoff = _cutoff_iso()
    ucon = users_db._conn()
    try:
        guest_ids = [
            int(r["id"])
            for r in ucon.execute(
                "SELECT id FROM users WHERE role='guest' AND created_at < ?",
                (cutoff,),
            ).fetchall()
        ]
    finally:
        ucon.close()
    if not guest_ids:
        return 0

    removed_dirs: list[Path] = []
    con = projects_api._conn()
    try:
        with projects_api._WRITE_LOCK:
            for gid in guest_ids:
                pids = [
                    int(r["id"])
                    for r in con.execute(
                        "SELECT id FROM projects WHERE owner_id=?", (gid,)
                    ).fetchall()
                ]
                for pid in pids:
                    con.execute("DELETE FROM project_files WHERE project_id=?", (pid,))
                    con.execute("DELETE FROM audit_runs WHERE project_id=?", (pid,))
                    con.execute("DELETE FROM projects WHERE id=?", (pid,))
                    removed_dirs.append(projects_api._project_dir(pid))
            con.commit()
    finally:
        con.close()
    for d in removed_dirs:
        shutil.rmtree(d, ignore_errors=True)

    ucon = users_db._conn()
    try:
        with users_db._WRITE_LOCK:
            ucon.executemany(
                "DELETE FROM checks_log WHERE user_id=?", [(gid,) for gid in guest_ids]
            )
            ucon.executemany(
                "DELETE FROM users WHERE id=?", [(gid,) for gid in guest_ids]
            )
            ucon.commit()
    finally:
        ucon.close()
    logger.info(
        f"Очистка гостей: удалено записей={len(guest_ids)}, проектов={len(removed_dirs)}"
    )
    return len(guest_ids)
