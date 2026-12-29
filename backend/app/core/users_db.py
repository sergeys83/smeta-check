"""users.db — пользователи, тарифы и журнал проверок.

Отдельная SQLite-база (как projects.db), подключение — тот же паттерн
raw sqlite3 + threading.Lock. Хранит:

- users    — учётные записи (email, PBKDF2-хеш пароля, роль, тариф, срок)
- tariffs  — шаблоны тарифов (лимиты; None/NULL = без ограничения)
- checks_log — журнал запусков проверок (для дневных/месячных квот)
- meta     — служебные ключи (auth_secret и пр.)

При первом запуске создаётся администратор из переменных окружения
ADMIN_EMAIL / ADMIN_PASSWORD (по умолчанию admin@smeta.local / admin123)
и шаблоны тарифов: Гостевой / Базовый / Профессиональный / Безлимитный.

Гостевой режим: анонимный посетитель получает временную учётную запись
role='guest' с тарифом «Гостевой» (create_guest_user); проекты гостя
удаляются через GUEST_TTL_HOURS часов (см. app/core/guests.py).
"""
from __future__ import annotations

import os
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from loguru import logger

from app.core.config import settings
from app.core.security import hash_password

_DB_PATH = str(Path(settings.PROJECTS_DB_PATH).parent / "users.db")
_WRITE_LOCK = threading.Lock()


def _conn() -> sqlite3.Connection:
    con = sqlite3.connect(_DB_PATH, timeout=30.0, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def meta_get(key: str) -> Optional[str]:
    con = _conn()
    try:
        row = con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None
    finally:
        con.close()


def meta_set(key: str, value: str) -> None:
    con = _conn()
    try:
        with _WRITE_LOCK:
            con.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
            con.commit()
    finally:
        con.close()


# ---------- Пользователи ----------

def get_user_by_id(user_id: int) -> Optional[sqlite3.Row]:
    con = _conn()
    try:
        return con.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    finally:
        con.close()


def get_user_by_email(email: str) -> Optional[sqlite3.Row]:
    con = _conn()
    try:
        return con.execute(
            "SELECT * FROM users WHERE lower(email)=lower(?)", (email.strip(),)
        ).fetchone()
    finally:
        con.close()


def count_users() -> int:
    con = _conn()
    try:
        return con.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
    finally:
        con.close()


def first_admin() -> Optional[sqlite3.Row]:
    con = _conn()
    try:
        return con.execute(
            "SELECT * FROM users WHERE role='admin' ORDER BY id LIMIT 1"
        ).fetchone()
    finally:
        con.close()


def create_user(
    email: str,
    password: str,
    name: str = "",
    role: str = "user",
    tariff_id: Optional[int] = None,
    tariff_days: Optional[int] = None,
) -> int:
    """Создание пользователя; tariff_days — срок действия тарифа в днях от сейчас."""
    expires = None
    if tariff_days is not None:
        expires = (datetime.now(timezone.utc) + timedelta(days=tariff_days)).isoformat(
            timespec="seconds"
        )
    con = _conn()
    try:
        with _WRITE_LOCK:
            cur = con.execute(
                "INSERT INTO users(email, name, password_hash, role, is_active,"
                " tariff_id, tariff_expires_at, created_at)"
                " VALUES(?, ?, ?, ?, 1, ?, ?, ?)",
                (
                    email.strip().lower(),
                    (name or "").strip(),
                    hash_password(password),
                    role,
                    tariff_id,
                    expires,
                    _now(),
                ),
            )
            con.commit()
            return int(cur.lastrowid)
    finally:
        con.close()


def touch_last_login(user_id: int) -> None:
    con = _conn()
    try:
        with _WRITE_LOCK:
            con.execute(
                "UPDATE users SET last_login_at=? WHERE id=?", (_now(), user_id)
            )
            con.commit()
    finally:
        con.close()


# ---------- Тарифы ----------

def get_tariff(tariff_id: int) -> Optional[sqlite3.Row]:
    con = _conn()
    try:
        return con.execute("SELECT * FROM tariffs WHERE id=?", (tariff_id,)).fetchone()
    finally:
        con.close()


def tariff_for_user(user: sqlite3.Row) -> Optional[sqlite3.Row]:
    """Тариф пользователя (активный на данный момент)."""
    tid = user["tariff_id"]
    if tid is None:
        return None
    return get_tariff(int(tid))


def tariff_expired(user: sqlite3.Row) -> bool:
    """True, если срок тарифа истёк (а тариф был назначен с датой окончания)."""
    exp = user["tariff_expires_at"]
    if not exp:
        return False
    try:
        return datetime.fromisoformat(exp) < datetime.now(timezone.utc)
    except ValueError:
        return False


# ---------- Гостевой режим ----------

GUEST_TARIFF_NAME = "Гостевой"


def guest_tariff_id() -> Optional[int]:
    """id гостевого тарифа из meta (или None, если ещё не создан)."""
    val = meta_get("guest_tariff_id")
    if not val:
        return None
    try:
        return int(val)
    except ValueError:
        return None


def ensure_guest_tariff() -> int:
    """id тарифа «Гостевой»; если тариф удалён — пересоздаётся по умолчанию.

    id сохраняется в meta (guest_tariff_id): все гости получают один и тот же
    тариф, лимиты которого правятся в админ-панели на вкладке «Тарифы».
    """
    con = _conn()
    try:
        row = con.execute(
            "SELECT id FROM tariffs WHERE name=?", (GUEST_TARIFF_NAME,)
        ).fetchone()
    finally:
        con.close()
    if row:
        tariff_id = int(row["id"])
    else:
        defaults = next(t for t in _DEFAULT_TARIFFS if t["name"] == GUEST_TARIFF_NAME)
        con = _conn()
        try:
            with _WRITE_LOCK:
                cur = con.execute(
                    "INSERT INTO tariffs(name, description, max_projects,"
                    " max_checks_per_day, max_checks_per_month, max_file_mb,"
                    " price, currency, duration_days, is_active, created_at)"
                    " VALUES(?, ?, ?, ?, ?, ?, ?, 'RUB', ?, 1, ?)",
                    (
                        defaults["name"],
                        defaults["description"],
                        defaults["max_projects"],
                        defaults["max_checks_per_day"],
                        defaults["max_checks_per_month"],
                        defaults["max_file_mb"],
                        defaults["price"],
                        defaults["duration_days"],
                        _now(),
                    ),
                )
                con.commit()
                tariff_id = int(cur.lastrowid)
        finally:
            con.close()
        logger.info("Гостевой тариф отсутствовал — создан заново с лимитами по умолчанию")
    meta_set("guest_tariff_id", str(tariff_id))
    return tariff_id


def create_guest_user() -> sqlite3.Row:
    """Временная учётная запись для анонимного посетителя (role='guest').

    Каждый гость получает отдельную запись, поэтому проекты одного гостя
    не видны другому. Пароль генерируется случайно и нигде не показывается —
    попасть в гостя можно только по cookie, выданной бэкендом.
    Срок жизни: GUEST_TTL_HOURS часов (по умолчанию 12), затем учётная запись
    и все проекты гостя удаляются очисткой (app/core/guests.py).
    """
    tariff_id = ensure_guest_tariff()
    ttl_hours = int(getattr(settings, "GUEST_TTL_HOURS", 12) or 12)
    expires = (
        datetime.now(timezone.utc) + timedelta(hours=ttl_hours)
    ).isoformat(timespec="seconds")
    uid = create_user(
        email=f"guest-{secrets.token_hex(8)}@guest.local",
        password=secrets.token_urlsafe(32),
        name="Гость",
        role="guest",
        tariff_id=tariff_id,
    )
    con = _conn()
    try:
        with _WRITE_LOCK:
            con.execute(
                "UPDATE users SET tariff_expires_at=? WHERE id=?", (expires, uid)
            )
            con.commit()
    finally:
        con.close()
    user = get_user_by_id(uid)
    logger.info(f"Создан гость id={uid} (запись и проекты будут удалены через {ttl_hours} ч)")
    return user


# ---------- Журнал проверок (квоты) ----------

def log_check(user_id: int, project_id: Optional[int]) -> None:
    con = _conn()
    try:
        with _WRITE_LOCK:
            con.execute(
                "INSERT INTO checks_log(user_id, project_id, created_at) VALUES(?, ?, ?)",
                (user_id, project_id, _now()),
            )
            con.commit()
    finally:
        con.close()


def checks_count(user_id: int) -> dict:
    """Количество запусков проверок пользователем: за сегодня и за текущий месяц (UTC)."""
    con = _conn()
    try:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        month = datetime.now(timezone.utc).strftime("%Y-%m")
        day = con.execute(
            "SELECT COUNT(*) AS n FROM checks_log WHERE user_id=? AND created_at LIKE ?",
            (user_id, f"{today}%"),
        ).fetchone()["n"]
        mon = con.execute(
            "SELECT COUNT(*) AS n FROM checks_log WHERE user_id=? AND created_at LIKE ?",
            (user_id, f"{month}%"),
        ).fetchone()["n"]
        return {"day": day, "month": mon}
    finally:
        con.close()


# ---------- Инициализация ----------

_DEFAULT_TARIFFS = [
    {
        "name": "Гостевой",
        "description": "Работа без входа: 3 проекта, 5 проверок в день, файлы до 50 МБ;"
        " проекты гостя автоматически удаляются через 12 часов",
        "max_projects": 3,
        "max_checks_per_day": 5,
        "max_checks_per_month": 15,
        "max_file_mb": 50,
        "price": 0.0,
        "duration_days": 0,
    },
    {
        "name": "Безлимитный",
        "description": "Без ограничений (для администраторов и ключевых клиентов)",
        "max_projects": None,
        "max_checks_per_day": None,
        "max_checks_per_month": None,
        "max_file_mb": None,
        "price": 0.0,
        "duration_days": 3650,
    },
    {
        "name": "Базовый",
        "description": "Стартовый тариф: 5 проектов, 2 проверки в день, 20 в месяц",
        "max_projects": 5,
        "max_checks_per_day": 2,
        "max_checks_per_month": 20,
        "max_file_mb": 100,
        "price": 0.0,
        "duration_days": 365,
    },
    {
        "name": "Профессиональный",
        "description": "50 проектов, 10 проверок в день, 200 в месяц",
        "max_projects": 50,
        "max_checks_per_day": 10,
        "max_checks_per_month": 200,
        "max_file_mb": 500,
        "price": 9900.0,
        "duration_days": 365,
    },
]


def init_users_db() -> None:
    """Создание схемы users.db, bootstrap-админа и шаблонов тарифов."""
    Path(_DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    con = _conn()
    try:
        with _WRITE_LOCK:
            con.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
            con.execute(
                "CREATE TABLE IF NOT EXISTS users ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " email TEXT NOT NULL UNIQUE,"
                " name TEXT NOT NULL DEFAULT '',"
                " password_hash TEXT NOT NULL,"
                " role TEXT NOT NULL DEFAULT 'user',"
                " is_active INTEGER NOT NULL DEFAULT 1,"
                " tariff_id INTEGER REFERENCES tariffs(id),"
                " tariff_expires_at TEXT,"
                " created_at TEXT NOT NULL,"
                " last_login_at TEXT)"
            )
            con.execute(
                "CREATE TABLE IF NOT EXISTS tariffs ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " name TEXT NOT NULL UNIQUE,"
                " description TEXT,"
                " max_projects INTEGER,"
                " max_checks_per_day INTEGER,"
                " max_checks_per_month INTEGER,"
                " max_file_mb INTEGER,"
                " price REAL NOT NULL DEFAULT 0,"
                " currency TEXT NOT NULL DEFAULT 'RUB',"
                " duration_days INTEGER,"
                " is_active INTEGER NOT NULL DEFAULT 1,"
                " created_at TEXT NOT NULL)"
            )
            con.execute(
                "CREATE TABLE IF NOT EXISTS checks_log ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,"
                " project_id INTEGER,"
                " created_at TEXT NOT NULL)"
            )
            con.execute("CREATE INDEX IF NOT EXISTS ix_checks_log_user ON checks_log(user_id, id)")
            con.commit()
    finally:
        con.close()

    # Шаблоны тарифов
    con = _conn()
    try:
        n = con.execute("SELECT COUNT(*) AS n FROM tariffs").fetchone()["n"]
    finally:
        con.close()
    if n == 0:
        con = _conn()
        try:
            with _WRITE_LOCK:
                for t in _DEFAULT_TARIFFS:
                    con.execute(
                        "INSERT INTO tariffs(name, description, max_projects,"
                        " max_checks_per_day, max_checks_per_month, max_file_mb,"
                        " price, currency, duration_days, is_active, created_at)"
                        " VALUES(?, ?, ?, ?, ?, ?, ?, 'RUB', ?, 1, ?)",
                        (
                            t["name"],
                            t["description"],
                            t["max_projects"],
                            t["max_checks_per_day"],
                            t["max_checks_per_month"],
                            t["max_file_mb"],
                            t["price"],
                            t["duration_days"],
                            _now(),
                        ),
                    )
                con.commit()
        finally:
            con.close()
        logger.info("Созданы шаблоны тарифов: Гостевой / Безлимитный / Базовый / Профессиональный")

    # Гостевой тариф должен существовать всегда (в т.ч. в уже развёрнутых базах,
    # где шаблоны создавались до появления гостевого режима)
    ensure_guest_tariff()

    # Bootstrap-администратор
    if count_users() == 0:
        email = (os.getenv("ADMIN_EMAIL") or "admin@smeta.local").strip().lower()
        password = os.getenv("ADMIN_PASSWORD") or "admin123"
        con = _conn()
        try:
            unlimited = con.execute(
                "SELECT id FROM tariffs WHERE name='Безлимитный'"
            ).fetchone()
        finally:
            con.close()
        uid = create_user(
            email=email,
            password=password,
            name="Администратор",
            role="admin",
            tariff_id=int(unlimited["id"]) if unlimited else None,
        )
        logger.warning(
            f"Создан первый администратор: {email} (пароль из ADMIN_PASSWORD или admin123 —"
            " смените его в админ-панели сразу после входа!)"
        )
        logger.info(f"Bootstrap: admin id={uid}")

    logger.info(f"users.db готова: {_DB_PATH}")
