from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from app.core import users_db
from app.core.config import settings
from app.core.security import (
    COOKIE_NAME,
    create_access_token,
    decode_access_token,
    verify_password,
)
from app.api.deps import get_current_user, user_context

router = APIRouter()

_RATE_LOCK = threading.Lock()
_LOGIN_ATTEMPTS: dict[str, deque[float]] = defaultdict(deque)
_GUEST_CREATIONS: dict[str, deque[float]] = defaultdict(deque)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _check_rate_limit(bucket: dict[str, deque[float]], key: str, max_hits: int, window_sec: int, detail: str) -> None:
    now = time.monotonic()
    with _RATE_LOCK:
        q = bucket[key]
        while q and now - q[0] > window_sec:
            q.popleft()
        if len(q) >= max_hits:
            raise HTTPException(status_code=429, detail=detail)
        q.append(now)


class LoginBody(BaseModel):
    email: str
    password: str


def _profile(user) -> dict:
    ctx = user_context(user)
    usage = users_db.checks_count(user["id"])
    tariff = ctx["tariff"] or {}
    profile = {
        "id": user["id"],
        "email": user["email"],
        "name": user["name"],
        "role": user["role"],
        "is_active": bool(user["is_active"]),
        "created_at": user["created_at"],
        "last_login_at": user["last_login_at"],
        "tariff": (
            {
                "id": tariff.get("id"),
                "name": tariff.get("name"),
                "max_projects": tariff.get("max_projects"),
                "max_checks_per_day": tariff.get("max_checks_per_day"),
                "max_checks_per_month": tariff.get("max_checks_per_month"),
                "max_file_mb": tariff.get("max_file_mb"),
                "expires_at": user["tariff_expires_at"],
                "expired": ctx["expired"],
            }
            if tariff
            else None
        ),
        "usage": usage,
    }
    if user["role"] == "guest":
        profile["guest_ttl_hours"] = int(getattr(settings, "GUEST_TTL_HOURS", 12) or 12)
    return profile


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=bool(getattr(settings, "COOKIE_SECURE", False)),
        path="/",
        max_age=int(getattr(settings, "SESSION_EXPIRE_HOURS", 168)) * 3600,
    )


@router.post("/login", summary="Вход: e-mail + пароль")
async def login(body: LoginBody, request: Request, response: Response):
    ip = _client_ip(request)
    email_key = (body.email or "").strip().lower()
    _check_rate_limit(
        _LOGIN_ATTEMPTS,
        f"{ip}:{email_key}",
        max_hits=5,
        window_sec=60,
        detail="Слишком много попыток входа. Повторите через 1 минуту.",
    )
    user = users_db.get_user_by_email(body.email)
    if user is None or not verify_password(body.password or "", user["password_hash"]):
        raise HTTPException(status_code=401, detail="Неверный e-mail или пароль")
    if not user["is_active"]:
        raise HTTPException(status_code=403, detail="Учётная запись заблокирована администратором")
    with _RATE_LOCK:
        _LOGIN_ATTEMPTS.pop(f"{ip}:{email_key}", None)
    _set_session_cookie(response, create_access_token(user["id"], user["role"]))
    users_db.touch_last_login(user["id"])
    return _profile(user)


@router.post("/logout", summary="Выход: очистка cookie")
async def logout(response: Response):
    response.delete_cookie(key=COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me", summary="Текущий пользователь: профиль, тариф, счётчики")
async def me(user=Depends(get_current_user)):
    return _profile(user)


@router.post("/guest", summary="Гостевой вход: временная учётная запись без пароля")
async def guest_login(request: Request, response: Response):
    token = request.cookies.get(COOKIE_NAME)
    if token:
        payload = decode_access_token(token)
        if payload:
            try:
                uid = int(payload.get("sub") or 0)
            except (TypeError, ValueError):
                uid = 0
            if uid:
                u = users_db.get_user_by_id(uid)
                if u is not None and u["role"] == "guest" and u["is_active"]:
                    return _profile(u)

    ip = _client_ip(request)
    _check_rate_limit(
        _GUEST_CREATIONS,
        ip,
        max_hits=10,
        window_sec=3600,
        detail="Превышен лимит гостевых сессий. Войдите в учётную запись.",
    )
    user = users_db.create_guest_user()
    _set_session_cookie(response, create_access_token(user["id"], user["role"]))
    return _profile(user)
