from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

# Корень репозитория smeta-check (на два уровня выше app/core/config.py)
ROOT_DIR = Path(__file__).resolve().parents[3]

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    BACKEND_CORS_ORIGINS: list[str] = ["http://localhost:3000"]
    
    # Точные пути к папке infra в корне репозитория
    FSBC_DICTIONARY_PATH: Path = ROOT_DIR / "infra" / "dictionaries" / "fsbc"
    XSD_SCHEMAS_PATH: Path = ROOT_DIR / "infra" / "xsd"

settings = Settings()
