import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


def _detect_root_dir() -> Path:
    if env_root := os.getenv("SMETA_ROOT_DIR"):
        return Path(env_root).resolve()
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "infra").exists():
            return parent
    return current.parents[2]


ROOT_DIR = _detect_root_dir()
BACKEND_DIR = ROOT_DIR / "backend" if (ROOT_DIR / "backend").exists() else ROOT_DIR


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    BACKEND_CORS_ORIGINS: list[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    # Пути к справочникам (всегда от корня проекта)
    XSD_SCHEMAS_PATH: Path = ROOT_DIR / "infra" / "xsd"
    DICTIONARIES_PATH: Path = ROOT_DIR / "infra" / "dictionaries"
    LOCAL_STORAGE_PATH: Path = BACKEND_DIR / "uploads"

    # По умолчанию — SQLite (для флешки и дома).
    # На сервере достаточно прописать DATABASE_URL=postgresql+asyncpg://... в .env
    DATABASE_URL: str = f"sqlite+aiosqlite:///{(BACKEND_DIR / 'smeta.db').as_posix()}"
    PROJECTS_DB_PATH: Path = BACKEND_DIR / "projects.db"


settings = Settings()


