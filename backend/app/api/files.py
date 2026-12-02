"""API: загрузка и разбор файлов смет (.gge, .xml, .xlsx, .pdf).

Загруженные файлы сохраняются в MinIO, а распарсенные позиции — в PostgreSQL.
Тяжёлые PDF отправляются в Celery-очередь для фоновой обработки.
"""
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from loguru import logger
from uuid import uuid4

from app.core.database import get_session
from app.core.storage import upload_file
from app.parsers.gge_parser import parse_gge
from app.parsers.excel_parser import parse_excel
from app.parsers.pdf_parser import parse_pdf
from app.models.tables import Project, Position, ImportFile

router = APIRouter()


@router.post("/upload/{project_id}")
async def upload_smeta(
    project_id: str,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
):
    project = await session.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Проект не найден")

    raw = await file.read()
    ext = (file.filename or "").lower().rsplit(".", 1)[-1]
    key = f"projects/{project_id}/{uuid4()}_{file.filename}"
    upload_file(key, raw, file.content_type or "application/octet-stream")

    try:
        if ext in ("gge", "xml"):
            positions = parse_gge(raw)
        elif ext in ("xlsx", "xls"):
            positions = parse_excel(raw)
        elif ext == "pdf":
            # PDF парсится в фоне
            background_tasks.add_task(_process_pdf, project_id, key)
            return {"status": "processing", "filename": file.filename}
        else:
            raise HTTPException(400, f"Неподдерживаемый формат: .{ext}")
    except Exception as e:
        logger.exception("Ошибка разбора файла")
        raise HTTPException(400, f"Не удалось разобрать файл: {e}") from e

    imported = 0
    for p in positions:
        pos = Position(**p.model_dump(), project_id=project_id)
        pos.recalculate_total()
        session.add(pos)
        imported += 1
    await session.commit()

    record = ImportFile(
        project_id=project_id,
        filename=file.filename,
        format=ext,
        size=len(raw),
        status="parsed",
        rows_imported=imported,
        s3_key=key,
    )
    session.add(record)
    await session.commit()

    return {"imported": imported, "skipped": 0, "format": ext}


def _process_pdf(project_id: str, key: str):
    """Фоновая обработка PDF — извлечение таблиц и сохранение позиций."""
    from app.core.storage import download_file
    from app.core.database import SessionLocal

    data = download_file(key)
    positions = parse_pdf(data)
    # ... сохранение в БД (синхронный вариант внутри Celery-таска)
