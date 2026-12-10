from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

# Корень репозитория smeta-check (на три уровня выше app/core/config.py)
ROOT_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    BACKEND_CORS_ORIGINS: list[str] = ["http://localhost:3000"]

    # Пути к ресурсам и локальным хранилищам
    XSD_SCHEMAS_PATH: Path = ROOT_DIR / "infra" / "xsd"
    LOCAL_STORAGE_PATH: Path = ROOT_DIR / "backend" / "uploads"
    DATABASE_URL: str = f"sqlite+aiosqlite:///{(ROOT_DIR / 'backend' / 'smeta.db').as_posix()}"

    # Отдельная база проектов (SQLite, stdlib sqlite3 в app/api/projects.py).
    # Отдельная настройка, чтобы не зависеть от DATABASE_URL окружения.
    PROJECTS_DB_PATH: Path = ROOT_DIR / "backend" / "projects.db"


settings = Settings()
