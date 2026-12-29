"""Безопасность: хеширование паролей (PBKDF2-SHA256) и JWT-токены (PyJWT).

Пароли: PBKDF2-HMAC-SHA256, 120000 итераций, соль 16 байт.
Формат: pbkdf2_sha256$<iterations>$<salt_hex>$<hash_hex>

Токены: HS256 JWT, payload = {sub: user_id, role: "admin"|"user", exp}.
Секрет: settings.AUTH_SECRET; если не задан — генерируется при первом
запуске и сохраняется в users.db (таблица meta), чтобы сессии переживали
перезапуск сервера.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from typing import Any, Optional

import jwt

from app.core.config import settings

COOKIE_NAME = "smeta_session"
_PBKDF2_ITERATIONS = 120_000
_ALGORITHM = "HS256"
_TOKEN_TTL_SECONDS = int(getattr(settings, "SESSION_EXPIRE_HOURS", 168)) * 3600


# ---------- Пароли ----------

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Проверка пароля; поддерживает старые форматы (bcrypt-совместимость не нужна)."""
    try:
        algo, iterations, salt_hex, hash_hex = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
        )
        return hmac.compare_digest(dk.hex(), hash_hex)
    except (ValueError, AttributeError):
        return False


# ---------- Секрет для подписи токенов ----------

def _get_secret() -> str:
    secret = (getattr(settings, "AUTH_SECRET", "") or "").strip()
    if secret:
        return secret
    # Fallback: постоянный секрет в users.db (meta), чтобы сессии
    # не слетали при перезапуске сервера.
    from app.core.users_db import meta_get, meta_set

    stored = meta_get("auth_secret")
    if stored:
        return stored
    generated = secrets.token_urlsafe(48)
    meta_set("auth_secret", generated)
    return generated


# ---------- JWT ----------

def create_access_token(user_id: int, role: str) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role,
        "iat": now,
        "exp": now + _TOKEN_TTL_SECONDS,
    }
    return jwt.encode(payload, _get_secret(), algorithm=_ALGORITHM)


def decode_access_token(token: str) -> Optional[dict[str, Any]]:
    """Возвращает payload или None (истёк / неверная подпись / неверный формат)."""
    try:
        return jwt.decode(token, _get_secret(), algorithms=[_ALGORITHM])
    except jwt.PyJWTError:
        return None
