"""Конфигурация приложения через pydantic-settings."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Локальная база SQLite (файл создастся сам в папке backend)
    DATABASE_URL: str = "sqlite+aiosqlite:///./smeta.db"

    # Локальная папка вместо MinIO
    LOCAL_STORAGE_PATH: str = "./uploads"

    # CORS
    BACKEND_CORS_ORIGINS: list[str] = ["http://localhost:3000"]

    # Справочники
    FSNB_DICTIONARY_PATH: str = "./infra/dictionaries/fsnb"
    XSD_SCHEMAS_PATH: str = "./infra/xsd"


settings = Settings()
