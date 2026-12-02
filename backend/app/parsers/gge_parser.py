"""Парсер файлов ГрандСметы (.gge) и XML-экспорта смет.

ГрандСмета выгружает сметы в XML-формате с расширением .gge.
Структура документа зависит от версии, поэтому поддерживаются
несколько вариантов тегов: row, position, item.
"""
from lxml import etree
from typing import TypedDict


class ParsedPosition(TypedDict):
    chapter: int
    number: str
    fsnb_code: str | None
    name: str
    unit: str
    quantity: float
    unit_cost: float
    overhead: float | None
    profit: float | None
    labor_cost: float | None
    machine_cost: float | None


def _to_float(value: str | None) -> float:
    if not value:
        return 0.0
    cleaned = value.strip().replace(" ", "").replace(",", ".").replace("\xa0", "")
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


# Маппинг имён тегов → ключей в ParsedPosition
FIELD_MAP = {
    "name": ["name", "workName", "caption", "title", "Наименование"],
    "fsnb_code": ["fsnb", "code", "cipher", "priceCode", "fsnbCode", "Шифр"],
    "number": ["number", "num", "no", "numberRow", "Номер"],
    "unit": ["unit", "measure", "unitName", "ЕдИзм", "Ед"],
    "quantity": ["quantity", "qty", "volume", "amount", "Кол-во", "Количество"],
    "unit_cost": ["cost", "unitCost", "price", "baseCost", "directCost", "Стоимость", "Цена"],
    "overhead": ["overhead", "overheadRate", "overheads", "Накладные"],
    "profit": ["profit", "profitRate", "profitMargin", "Прибыль"],
    "labor_cost": ["laborCost", "labor", "workCost", "Трудозатраты", "Зарплата"],
    "machine_cost": ["machineCost", "machine", "machineWork", "Маш"],
    "chapter": ["chapter", "chapterNo", "section", "Глава"],
}

ROW_TAGS = {"row", "position", "item", "positionRow", "Строка"}


def _extract(node, keys: list[str]) -> str | None:
    for k in keys:
        child = node.find(k)
        if child is not None and child.text:
            return child.text.strip()
        attr = node.get(k)
        if attr:
            return attr.strip()
    return None


def parse_gge(data: bytes) -> list[ParsedPosition]:
    """Разбирает XML/GGE и возвращает список позиций."""
    root = etree.fromstring(data)
    positions: list[ParsedPosition] = []

    for row in root.iter(*ROW_TAGS):
        name = _extract(row, FIELD_MAP["name"])
        if not name:
            continue

        chapter_raw = _extract(row, FIELD_MAP["chapter"])
        try:
            chapter = max(1, min(12, int(chapter_raw))) if chapter_raw else 2
        except ValueError:
            chapter = 2

        positions.append({
            "chapter": chapter,
            "number": _extract(row, FIELD_MAP["number"]) or str(len(positions) + 1),
            "fsnb_code": _extract(row, FIELD_MAP["fsnb_code"]),
            "name": name,
            "unit": _extract(row, FIELD_MAP["unit"]) or "шт",
            "quantity": _to_float(_extract(row, FIELD_MAP["quantity"])),
            "unit_cost": _to_float(_extract(row, FIELD_MAP["unit_cost"])),
            "overhead": _to_float(_extract(row, FIELD_MAP["overhead"])) or None,
            "profit": _to_float(_extract(row, FIELD_MAP["profit"])) or None,
            "labor_cost": _to_float(_extract(row, FIELD_MAP["labor_cost"])) or None,
            "machine_cost": _to_float(_extract(row, FIELD_MAP["machine_cost"])) or None,
        })

    if not positions:
        raise ValueError("GGE/XML: не найдено ни одной позиции с тегами name/quantity/unit")
    return positions
