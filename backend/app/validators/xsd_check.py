"""Форматно-логический контроль по XSD-схемам Минстроя РФ."""
from pathlib import Path
from lxml import etree
import xmlschema
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from loguru import logger

from app.core.config import settings
from app.core.storage import download_file
from app.models.tables import Project, ImportFile, CheckResult


# Пути к твоим реальным XSD-схемам в infra/xsd/
SCHEMA_FILES = {
    "lsr_bim": "lsr_bim/LocalEstimateBaseIndexMethod-3_01.xsd",
    "lsr_rim": "lsr_rim/LocalEstimateResourceIndexMethod-3_01.xsd",
    "osr": "osr/ObjectEstimate-3_01.xsd",
    "ssr": "ssr/SummaryEstimate-3_01.xsd",
    "kac": "kac/MarketAnalysis-4_02.xsd",
    "vor": "vor/QuantityTakeoff-3_01.xsd",
    "pz": "pz/ExplanatoryNoteEstimate-4_01.xsd",
}

_schemas_cache: dict[str, xmlschema.XMLSchema] = {}


def _load_schemas() -> dict[str, xmlschema.XMLSchema]:
    base = Path(settings.XSD_SCHEMAS_PATH)
    for doc_type, rel_path in SCHEMA_FILES.items():
        full = base / rel_path
        if full.exists():
            try:
                _schemas_cache[doc_type] = xmlschema.XMLSchema(str(full))
                logger.info(f"Загружена XSD-схема {doc_type}: {full.name}")
            except Exception:
                logger.exception(f"Ошибка загрузки XSD {full}")
        else:
            logger.warning(f"XSD-схема не найдена: {full}")
    return _schemas_cache


def detect_doc_type(xml_bytes: bytes) -> str | None:
    """Определяет тип документа Минстроя по корневому тегу и структуре XML."""
    try:
        root = etree.fromstring(xml_bytes)
    except etree.XMLSyntaxError:
        return None

    # Убираем namespace из имени корневого тега, если он есть
    tag = etree.QName(root).localname

    if tag == "MarketAnalysis":
        return "kac"
    if tag == "SummaryEstimate":
        return "ssr"
    if tag == "ObjectEstimate":
        return "osr"
    if tag == "QuantityTakeoff":
        return "vor"
    if tag == "ExplanatoryNoteEstimate":
        return "pz"
    if tag == "Construction":
        # Различаем БИМ и РИМ по характерным узлам внутри ЛСР
        if root.find(".//ResourcesInternal") is not None or root.find(".//PricePerUnitCur") is not None:
            return "lsr_rim"
        return "lsr_bim"

    return None


async def run_xsd_checks(project: Project, session: AsyncSession) -> list[CheckResult]:
    """Запускает XSD-валидацию для всех XML/GGE файлов проекта."""
    if not _schemas_cache:
        _load_schemas()

    query = select(ImportFile).where(ImportFile.project_id == project.id)
    files = (await session.execute(query)).scalars().all()

    results: list[CheckResult] = []

    for f in files:
        if not f.filename.lower().endswith((".xml", ".gge")):
            continue

        try:
            xml_bytes = download_file(f.s3_key)
        except FileNotFoundError:
            logger.warning(f"Файл не найден в хранилище: {f.s3_key}")
            continue

        doc_type = detect_doc_type(xml_bytes)
        if not doc_type or doc_type not in _schemas_cache:
            results.append(CheckResult(
                project_id=project.id,
                category="xsd",
                severity="warning",
                title=f"Не удалось определить XSD-схему для файла {f.filename}",
                description="Корневой тег документа не соответствует стандартным схемам Минстроя (ЛСР, ОСР, ССР, КАЦ, ВОР).",
            ))
            continue

        schema = _schemas_cache[doc_type]
        errors = list(schema.iter_errors(xml_bytes))

        for err in errors[:50]:  # Ограничиваем до 50 ошибок на файл, чтобы не перегружать отчет
            results.append(CheckResult(
                project_id=project.id,
                category="xsd",
                severity="critical",
                title=f"Ошибка XSD ({doc_type.upper()}) в {f.filename}: {err.reason}",
                description=f"Путь: {err.path} | {err.message[:300]}",
            ))

    return results
