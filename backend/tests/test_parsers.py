"""Тесты парсеров на реальных примерах смет.

Запуск:
    pytest backend/tests/ -v
"""
import pytest
from lxml import etree


def test_gge_parser_basic():
    """Парсер GGE должен извлечь позиции из простого XML."""
    from app.parsers.gge_parser import parse_gge

    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <document>
        <row>
            <number>1.1</number>
            <fsnb>01-01-001-01</fsnb>
            <name>Снятие растительного слоя</name>
            <unit>1000 м3</unit>
            <quantity>2.5</quantity>
            <cost>5823.40</cost>
        </row>
        <row>
            <number>1.2</number>
            <name>Планировка площадей</name>
            <unit>1000 м2</unit>
            <quantity>8.2</quantity>
            <cost>1245.80</cost>
        </row>
    </document>
    """
    positions = parse_gge(xml)
    assert len(positions) == 2
    assert positions[0]["name"] == "Снятие растительного слоя"
    assert positions[0]["fsnb_code"] == "01-01-001-01"
    assert positions[0]["quantity"] == 2.5
    assert positions[0]["unit_cost"] == 5823.40


def test_gge_parser_empty_raises():
    """Пустой XML без позиций должен вызывать ValueError."""
    from app.parsers.gge_parser import parse_gge

    xml = b"""<?xml version="1.0"?><document></document>"""
    with pytest.raises(ValueError):
        parse_gge(xml)


def test_excel_parser_columns():
    """Парсер Excel должен найти колонки по заголовкам."""
    from app.parsers.excel_parser import parse_excel
    from openpyxl import Workbook
    from io import BytesIO

    wb = Workbook()
    ws = wb.active
    ws.append(["№", "Шифр ФСНБ", "Наименование", "Ед. изм.", "Кол-во", "Стоимость ед.", "Глава"])
    ws.append(["1", "07-01-011-02", "Кладка стен кирпичных", "1 м3", 100, 4128.90, 2])
    ws.append(["2", "", "Дополнительные работы", "комплект", 1, 50000, 9])

    buf = BytesIO()
    wb.save(buf)
    positions = parse_excel(buf.getvalue())

    assert len(positions) == 2
    assert positions[0]["fsnb_code"] == "07-01-011-02"
    assert positions[0]["chapter"] == 2
    assert positions[1]["fsnb_code"] is None
