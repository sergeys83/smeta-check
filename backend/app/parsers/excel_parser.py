"""Парсер Excel-смет (.xlsx, .xls)."""
import openpyxl
import xlrd
from typing import BinaryIO

from app.parsers.gge_parser import ParsedPosition

# Поддерживаемые варианты заголовков столбцов
COLUMN_ALIASES = {
    "number": ["№", "номер", "поз", "no", "num", "позиция"],
    "fsnb_code": ["шифр", "код", "fsnb", "расценка", "фснб", "шифр фснб"],
    "name": ["наименование", "работа", "описание", "name", "наим"],
    "unit": ["ед", "измер", "единица", "unit", "ед.изм"],
    "quantity": ["кол-во", "количество", "объем", "объём", "quantity", "qty"],
    "unit_cost": ["стоимость", "цена", "стоим", "cost", "price", "стоим. ед"],
    "chapter": ["глава", "разд", "chapter"],
}


def _find_column(headers: list[str], aliases: list[str]) -> int | None:
    for i, h in enumerate(headers):
        h_lower = str(h).strip().lower()
        for a in aliases:
            if a in h_lower:
                return i
    return None


def parse_excel(data: bytes) -> list[ParsedPosition]:
    """Разбирает .xlsx/.xls и возвращает позиции."""
    if data[:4] == b"\x50\x4b\x03\x04":  # xlsx (zip)
        wb = openpyxl.load_workbook(__import__("io").BytesIO(data), read_only=True, data_only=True)
        ws = wb.active
        rows_iter = ws.iter_rows(values_only=True)
        headers = [str(c or "") for c in next(rows_iter)]
        data_rows = list(rows_iter)
    elif data[:4] == b"\xd0\xcf\x11\xe0":  # xls (OLE)
        book = xlrd.open_workbook(file_contents=data)
        sheet = book.sheet_by_index(0)
        headers = [str(sheet.cell_value(0, c)) for c in range(sheet.ncols)]
        data_rows = [
            [sheet.cell_value(r, c) for c in range(sheet.ncols)]
            for r in range(1, sheet.nrows)
        ]
    else:
        raise ValueError("Неверный формат файла Excel")

    cols = {k: _find_column(headers, aliases) for k, aliases in COLUMN_ALIASES.items()}

    if cols["name"] is None:
        raise ValueError("Excel: не найден столбец с наименованием работ")

    positions: list[ParsedPosition] = []
    for i, row in enumerate(data_rows):
        name = str(row[cols["name"]] or "").strip()
        if not name:
            continue
        chapter_raw = row[cols["chapter"]] if cols["chapter"] is not None else 2
        try:
            chapter = max(1, min(12, int(float(chapter_raw))))
        except (ValueError, TypeError):
            chapter = 2
        positions.append({
            "chapter": chapter,
            "number": str(row[cols["number"]] if cols["number"] is not None else str(i + 1)).strip(),
            "fsnb_code": str(row[cols["fsnb_code"]] or "").strip() or None if cols["fsnb_code"] is not None else None,
            "name": name,
            "unit": str(row[cols["unit"]] or "шт").strip() if cols["unit"] is not None else "шт",
            "quantity": _to_float(row[cols["quantity"]] if cols["quantity"] is not None else 0),
            "unit_cost": _to_float(row[cols["unit_cost"]] if cols["unit_cost"] is not None else 0),
            "overhead": None,
            "profit": None,
            "labor_cost": None,
            "machine_cost": None,
        })

    if not positions:
        raise ValueError("Excel: нет строк с наименованием работы")
    return positions


def _to_float(v) -> float:
    if v is None or v == "":
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(" ", "").replace(",", ".").replace("\xa0", "")
    try:
        return float(s)
    except ValueError:
        return 0.0
