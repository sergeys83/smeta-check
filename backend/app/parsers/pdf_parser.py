"""Парсер PDF-смет — извлечение таблиц и текста.

Использует pdfplumber для извлечения структурированных таблиц.
Тяжёлые PDF (более 50 страниц) обрабатываются в фоне через Celery.
"""
import re
import pdfplumber
from io import BytesIO

from app.parsers.gge_parser import ParsedPosition


# Эвристика: строка таблицы сметы содержит число + наименование + ед + число + число
ROW_PATTERN = re.compile(
    r"^[\s]*(?P<num>\d+[\.\d]*)[\s]+(?P<name>.+?)[\s]+(?P<unit>\S+?)[\s]+(?P<qty>[\d\.,]+)[\s]+(?P<cost>[\d\.,]+)",
    re.MULTILINE,
)


def parse_pdf(data: bytes) -> list[ParsedPosition]:
    """Извлекает позиции из PDF-сметы."""
    positions: list[ParsedPosition] = []
    with pdfplumber.open(BytesIO(data)) as pdf:
        for page in pdf.pages:
            # Сначала пытаемся извлечь как таблицу
            tables = page.extract_tables()
            for table in tables:
                for row in table:
                    pos = _row_to_position(row)
                    if pos:
                        positions.append(pos)
            # Если таблиц нет — парсим текст регуляркой
            if not tables:
                text = page.extract_text() or ""
                for m in ROW_PATTERN.finditer(text):
                    positions.append({
                        "chapter": 2,
                        "number": m.group("num"),
                        "fsnb_code": None,
                        "name": m.group("name").strip(),
                        "unit": m.group("unit"),
                        "quantity": _to_float(m.group("qty")),
                        "unit_cost": _to_float(m.group("cost")),
                        "overhead": None,
                        "profit": None,
                        "labor_cost": None,
                        "machine_cost": None,
                    })

    if not positions:
        raise ValueError("PDF: не удалось извлечь ни одной позиции. Возможно, скан — требуется OCR")
    return positions


def _row_to_position(row: list[str | None]) -> ParsedPosition | None:
    if not row or len(row) < 5:
        return None
    name = (row[1] or "").strip()
    if not name:
        return None
    num = (row[0] or "").strip()
    if not num or not num[0].isdigit():
        return None
    return {
        "chapter": 2,
        "number": num,
        "fsnb_code": None,
        "name": name,
        "unit": (row[2] or "шт").strip() or "шт",
        "quantity": _to_float(row[3]),
        "unit_cost": _to_float(row[4]),
        "overhead": None,
        "profit": None,
        "labor_cost": None,
        "machine_cost": None,
    }


def _to_float(s: str | None) -> float:
    if not s:
        return 0.0
    cleaned = str(s).strip().replace(" ", "").replace(",", ".").replace("\xa0", "")
    try:
        return float(cleaned)
    except ValueError:
        return 0.0
