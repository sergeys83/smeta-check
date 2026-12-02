"""Локальное файловое хранилище (замена MinIO для разработки без Docker)."""
from pathlib import Path
from loguru import logger

from app.core.config import settings


def _base_dir() -> Path:
    path = Path(settings.LOCAL_STORAGE_PATH)
    path.mkdir(parents=True, exist_ok=True)
    return path


async def init_minio():
    """Создаёт локальную папку uploads при старте (название функции оставлено для совместимости)."""
    base = _base_dir()
    logger.info(f"Локальное хранилище файлов готово: {base.resolve()}")


def upload_file(key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
    """Сохраняет файл на диск."""
    file_path = _base_dir() / key
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_bytes(data)
    return str(file_path)


def download_file(key: str) -> bytes:
    """Читает файл с диска."""
    file_path = _base_dir() / key
    if not file_path.exists():
        raise FileNotFoundError(f"Файл не найден: {file_path}")
    return file_path.read_bytes()

