"""Парсер файлов ГрандСметы (.gge) и XML-экспорта смет по схемам Минстроя РФ."""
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


def _text(node: etree._Element | None, xpath: str) -> str | None:
    if node is None:
        return None
    el = node.find(xpath)
    if el is not None and el.text:
        return el.text.strip()
    return None


def _parse_minstroy_lsr(root: etree._Element) -> list[ParsedPosition]:
    """Разбор официального XML-формата ЛСР Минстроя (БИМ и РИМ 3_01)."""
    positions: list[ParsedPosition] = []

    sections = root.findall(".//Sections/Section")
    for sec_idx, section in enumerate(sections, start=1):
        sec_code_raw = _text(section, "Code")
        try:
            chapter = max(1, min(12, int(sec_code_raw))) if sec_code_raw else min(12, sec_idx)
        except ValueError:
            chapter = min(12, sec_idx)

        for item in section.findall("./Items/Item"):
            cost = item.find("Cost")
            if cost is not None:
                # 1. Позиция-расценка (ГЭСН / ФЕР / ТЕР)
                prefix = _text(cost, "Prefix") or ""
                code = _text(cost, "Code") or ""
                fsnb_code = f"{prefix} {code}".strip() or None

                num = _text(cost, "Num") or str(len(positions) + 1)
                name = _text(cost, "Name") or "Без наименования"
                unit = _text(cost, "Unit") or "шт"
                qty = _to_float(_text(cost, "QuantityTotal")) or _to_float(_text(cost, "Quantity"))

                # Стоимость на единицу или всего в текущем/базисном уровне цен
                unit_cost = (
                    _to_float(_text(cost, "PerUnit/Base/Direct"))
                    or _to_float(_text(cost, "PerUnit/Current/Direct"))
                )
                if unit_cost == 0.0 and qty > 0:
                    total_cur = _to_float(_text(item, "Totals/Current")) or _to_float(_text(item, "Totals/Base"))
                    unit_cost = round(total_cur / qty, 2)

                overhead = _to_float(_text(item, "Overheads/PriceCur")) or _to_float(_text(item, "Overheads/PriceBase"))
                profit = _to_float(_text(item, "Profits/PriceCur")) or _to_float(_text(item, "Profits/PriceBase"))
                labor_cost = _to_float(_text(cost, "Totals/Current/WorkersSalary")) or _to_float(_text(cost, "Totals/Base/WorkersSalary"))
                machine_cost = _to_float(_text(cost, "Totals/Current/Machines")) or _to_float(_text(cost, "Totals/Base/Machines"))

                positions.append({
                    "chapter": chapter,
                    "number": num,
                    "fsnb_code": fsnb_code,
                    "name": name,
                    "unit": unit,
                    "quantity": qty,
                    "unit_cost": unit_cost,
                    "overhead": overhead or None,
                    "profit": profit or None,
                    "labor_cost": labor_cost or None,
                    "machine_cost": machine_cost or None,
                })
                continue

            # 2. Отдельная ресурсная позиция (Материал, Оборудование, Перевозка, Прочие)
            for res_tag in ("Material", "Equipment", "Machine", "Transport", "Other"):
                res = item.find(res_tag)
                if res is not None:
                    qty = _to_float(_text(res, "ConsumptionTotal")) or _to_float(_text(res, "Consumption"))
                    unit_cost = _to_float(_text(res, "PricePerUnitCur")) or _to_float(_text(res, "PricePerUnitBase"))
                    positions.append({
                        "chapter": chapter,
                        "number": _text(res, "Num") or str(len(positions) + 1),
                        "fsnb_code": _text(res, "Code"),
                        "name": _text(res, "Name") or "Ресурс",
                        "unit": _text(res, "Unit") or "шт",
                        "quantity": qty,
                        "unit_cost": unit_cost,
                        "overhead": None,
                        "profit": None,
                        "labor_cost": None,
                        "machine_cost": None,
                    })
                    break

    return positions


def parse_gge(data: bytes) -> list[ParsedPosition]:
    """Разбирает XML/GGE по схеме Минстроя и возвращает список позиций."""
    root = etree.fromstring(data)

    # Проверяем, официальный ли это формат Минстроя (корневой тег Construction)
    if etree.QName(root).localname == "Construction":
        positions = _parse_minstroy_lsr(root)
        if positions:
            return positions

    raise ValueError("GGE/XML: не удалось извлечь позиции сметы (проверьте структуру файла)")
