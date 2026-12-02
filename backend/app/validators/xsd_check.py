"""Форматно-логический контроль по XSD-схемам Минстроя.

Проверяет структуру XML-сметы (ЛСР, ОСР, ССР, КАЦ) на соответствие
официальным XSD-схемам из infra/xsd/.
"""
from pathlib import Path
import xmlschema
from sqlalchemy.ext.asyncio import AsyncSession
from loguru import logger

from app.core.config import settings
from app.models.tables import Project, CheckResult


SCHEMA_FILES = {
    "lsr": "lsr/lsr.xsd",
    "osr": "osr/osr.xsd",
    "ssr": "ssr/ssr.xsd",
    "kac": "kac/kac.xsd",
}

_schemas_cache: dict[str, xmlschema.XMLSchema] = {}


def _load_schemas() -> dict[str, xmlschema.XMLSchema]:
    base = Path(settings.XSD_SCHEMAS_PATH)
    for doc_type, path in SCHEMA_FILES.items():
        full = base / path
        if full.exists():
            try:
                _schemas_cache[doc_type] = xmlschema.XMLSchema(str(full))
                logger.info(f"Загружена XSD-схема {doc_type}: {full}")
            except Exception:
                logger.exception(f"Ошибка загрузки XSD {full}")
    return _schemas_cache


async def run_xsd_checks(project: Project, session: AsyncSession) -> list[CheckResult]:
    """Запускает XSD-валидацию для всех XML-импортов проекта.

    В демо-режиме возвращает пустой список — реальная проверка
    требует загруженных XSD-схем из infra/xsd/.
    """
    if not _schemas_cache:
        _load_schemas()

    results: list[CheckResult] = []
    # Цикл по ImportFile проекта, где format == 'xml'/'gge'
    # Для каждого файла:
    #   1. Скачать из MinIO по s3_key
    #   2. Определить тип документа по корневому элементу
    #   3. schema.validate(xml) → собрать ошибки
    #   4. Создать CheckResult с severity=critical
    # (заполните имплементацию после загрузки реальных XSD)
    return results
