"""FastAPI-зависимости авторизации и тарифных лимитов.

Схема доступа:
- токен читается из httpOnly-cookie smeta_session либо из заголовка
  Authorization: Bearer <jwt> (для curl/интеграций);
- get_current_user — любой активный пользователь (иначе 401);
- require_admin — только роль admin (иначе 403);
- тарифные лимиты: enforce_* функции возвращают 403 с понятным текстом.

Гостевой режим: гость — обычный пользователь с role='guest' и тарифом
«Гостевой»; лимиты к нему применяются те же, в сообщениях — подсказка
о входе в учётную запись.
"""
from __future__ import annotations

import sqlite3
from typing import Optional

from fastapi import Depends, HTTPException, Request

from app.core.config import settings
from app.core.security import COOKIE_NAME, decode_access_token
from app.core import users_db


def _token_from_request(request: Request) -> Optional[str]:
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip() or None
    return request.cookies.get(COOKIE_NAME)


def get_current_user(request: Request) -> sqlite3.Row:
    """Обязательная авторизация: 401, если нет/просрочен токен или юзер заблокирован."""
    token = _token_from_request(request)
    if not token:
        raise HTTPException(status_code=401, detail="Не выполнен вход в систему")
    payload = decode_access_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Сессия истекла — войдите заново")
    try:
        user_id = int(payload.get("sub") or 0)
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Некорректная сессия")
    user = users_db.get_user_by_id(user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Пользователь не найден")
    if not user["is_active"]:
        raise HTTPException(status_code=403, detail="Учётная запись заблокирована администратором")
    return user


def get_optional_user(request: Request) -> Optional[sqlite3.Row]:
    """Мягкая авторизация: возвращает пользователя или None (для старых эндпоинтов)."""
    try:
        return get_current_user(request)
    except HTTPException:
        return None


def require_admin(user: sqlite3.Row = Depends(get_current_user)) -> sqlite3.Row:
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Доступ только для администратора")
    return user


# ---------- Тарифы и лимиты ----------

def user_context(user: sqlite3.Row) -> dict:
    """Снимок тарифа пользователя: лимиты и признак истечения срока."""
    tariff = users_db.tariff_for_user(user)
    expired = users_db.tariff_expired(user)
    return {
        "user": user,
        "tariff": dict(tariff) if tariff else None,
        "expired": expired,
    }


def _limit(tariff: Optional[dict], key: str) -> Optional[int]:
    """Значение лимита тарифа или None (без ограничения)."""
    if not tariff:
        return None
    val = tariff.get(key)
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def assert_tariff_active(ctx: dict) -> None:
    """Действие требует действующего (не истёкшего) тарифа; админ работает всегда."""
    user = ctx["user"]
    if user["role"] == "admin":
        return
    if ctx["expired"]:
        if user["role"] == "guest":
            ttl = int(getattr(settings, "GUEST_TTL_HOURS", 12) or 12)
            raise HTTPException(
                status_code=403,
                detail=f"Срок гостевого доступа истёк ({ttl} ч). Обновите страницу — "
                "система выдаст новую гостевую сессию, либо войдите в учётную запись.",
            )
        raise HTTPException(
            status_code=403,
            detail="Срок действия тарифа истёк. Продлите тариф у администратора.",
        )
    tariff = ctx["tariff"]
    if tariff is None:
        # Пользователь без тарифа не может создавать проекты и запускать проверки
        raise HTTPException(
            status_code=403,
            detail="Тариф не назначен. Обратитесь к администратору для выбора тарифа.",
        )
    if not tariff.get("is_active", 1):
        raise HTTPException(status_code=403, detail="Тариф отключён администратором")


def _guest_hint(role: str) -> str:
    """Подсказка гостю в сообщениях о лимитах тарифа."""
    if role == "guest":
        return " Вы работаете как гость — войдите в учётную запись для больших лимитов."
    return ""


def enforce_project_quota(con: sqlite3.Connection, ctx: dict) -> None:
    """Проверка лимита «количество проектов» перед созданием проекта."""
    assert_tariff_active(ctx)
    user = ctx["user"]
    if user["role"] == "admin":
        return
    max_projects = _limit(ctx["tariff"], "max_projects")
    if max_projects is None:
        return
    n = con.execute(
        "SELECT COUNT(*) AS n FROM projects WHERE owner_id=?", (user["id"],)
    ).fetchone()["n"]
    if n >= max_projects:
        raise HTTPException(
            status_code=403,
            detail=f"Достигнут лимит тарифа «{ctx['tariff'].get('name')}»: не более "
            f"{max_projects} проектов. Удалите ненужные проекты или смените тариф."
            + _guest_hint(user["role"]),
        )


def enforce_file_size(ctx: dict, size_bytes: Optional[int], filename: str = "") -> None:
    """Проверка лимита «размер файла» (МБ)."""
    if size_bytes is None:
        return
    max_mb = _limit(ctx["tariff"], "max_file_mb")
    if max_mb is None:
        return
    if size_bytes > max_mb * 1024 * 1024:
        raise HTTPException(
            status_code=403,
            detail=(
                f"Файл «{filename or 'без имени'}» ({size_bytes // (1024 * 1024)} МБ) превышает"
                f" лимит тарифа {max_mb} МБ."
            ),
        )


def enforce_and_log_check(project_id: Optional[int], ctx: dict) -> None:
    """Проверка квот «проверок в день/в месяц» и запись в журнал. Вызывать при старте аудита."""
    assert_tariff_active(ctx)
    user = ctx["user"]
    if user["role"] == "admin":
        users_db.log_check(user["id"], project_id)
        return
    max_day = _limit(ctx["tariff"], "max_checks_per_day")
    max_month = _limit(ctx["tariff"], "max_checks_per_month")
    usage = users_db.checks_count(user["id"])
    if max_day is not None and usage["day"] >= max_day:
        raise HTTPException(
            status_code=403,
            detail=f"Достигнут дневной лимит проверок тарифа «{ctx['tariff'].get('name')}» "
            f"({max_day} в день). Продолжите завтра или смените тариф."
            + _guest_hint(user["role"]),
        )
    if max_month is not None and usage["month"] >= max_month:
        raise HTTPException(
            status_code=403,
            detail=f"Достигнут месячный лимит проверок тарифа «{ctx['tariff'].get('name')}» "
            f"({max_month} в месяц). Продлите тариф у администратора.",
        )
    users_db.log_check(user["id"], project_id)
