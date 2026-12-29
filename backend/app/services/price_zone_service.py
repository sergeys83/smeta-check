import re
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional
from lxml import etree

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DICT_ROOT = PROJECT_ROOT / "infra" / "dictionaries"
PRICE_ZONE_DIR = DICT_ROOT / "Price zone"
PRICE_ZONE_XSD_DIR = DICT_ROOT / "xsd" / "Price zone"
DB_INDICES_PATH = DICT_ROOT / "indices.db"

_SAFE_XML_PARSER = etree.XMLParser(
    resolve_entities=False,
    no_network=True,
    dtd_validation=False,
    load_dtd=False,
    huge_tree=False,
)


def _norm_text(val: str) -> str:
    s = str(val or "").strip().lower()
    s = s.replace("ё", "е")
    s = re.sub(r"\s+", " ", s)
    return s


def _norm_region_code(val: str) -> str:
    s = str(val or "").strip()
    return s.zfill(2) if s.isdigit() else s


def get_latest_price_zone_xml() -> Optional[Path]:
    if not PRICE_ZONE_DIR.exists():
        return None
    files = sorted(PRICE_ZONE_DIR.glob("*.xml"), key=lambda p: p.name, reverse=True)
    return files[0] if files else None


def get_latest_price_zone_xsd() -> Optional[Path]:
    if not PRICE_ZONE_XSD_DIR.exists():
        return None
    files = sorted(PRICE_ZONE_XSD_DIR.glob("*.xsd"), key=lambda p: p.name, reverse=True)
    return files[0] if files else None


def validate_price_zone_xml(xml_path: Optional[Path] = None, xsd_path: Optional[Path] = None) -> tuple[bool, str]:
    """Проверяет XML-файл ценовых зон по XSD-схеме из infra/dictionaries/xsd/Price zone/."""
    xp = xml_path or get_latest_price_zone_xml()
    sp = xsd_path or get_latest_price_zone_xsd()
    if not xp or not xp.exists():
        return False, f"XML-файл ценовых зон не найден в {PRICE_ZONE_DIR}"
    if not sp or not sp.exists():
        return False, f"XSD-схема ценовых зон не найдена в {PRICE_ZONE_XSD_DIR}"

    try:
        schema_doc = etree.parse(str(sp), parser=_SAFE_XML_PARSER)
        schema = etree.XMLSchema(schema_doc)
        xml_doc = etree.parse(str(xp), parser=_SAFE_XML_PARSER)

        is_valid = schema.validate(xml_doc)
        if is_valid:
            return True, "OK"
        errors = "; ".join(str(err) for err in schema.error_log[:5])
        return False, f"Ошибки XSD-валидации: {errors}"
    except Exception as exc:
        return False, f"Ошибка чтения XML/XSD: {exc}"


@lru_cache(maxsize=2)
def _load_price_zones_cached(xml_mtime: float, xml_path_str: str) -> dict[str, Any]:
    """Парсит и кэширует справочник ценовых зон в памяти по mtime файла."""
    doc = etree.parse(xml_path_str, parser=_SAFE_XML_PARSER)
    root = doc.getroot()

    meta = {
        "base_name": root.get("baseName", ""),
        "publication_date": root.get("publicationDate", ""),
        "filename": Path(xml_path_str).name,
    }

    zones_by_code: dict[str, dict[str, Any]] = {}
    zones_by_subject: dict[str, list[dict[str, Any]]] = {}
    all_zones: list[dict[str, Any]] = []

    for subj in root.findall("subject"):
        subj_code = _norm_region_code(subj.get("subjectCode", ""))
        subj_name = (subj.get("subjectName") or "").strip()
        zones_by_subject.setdefault(subj_code, [])

        for pz in subj.findall("priceZone"):
            pz_code = (pz.get("priceZoneCode") or "").strip()
            pz_name = (pz.get("priceZoneName") or "").strip()
            center_el = pz.find("center")
            center_name = (center_el.get("centerName") or "").strip() if center_el is not None else ""

            municipalities: list[str] = []
            if center_el is not None:
                for mun in center_el.findall("municipality"):
                    m_name = (mun.get("municipalityName") or "").strip()
                    if m_name:
                        municipalities.append(m_name)

            is_subzone = "." in pz_code

            record = {
                "subject_code": subj_code,
                "subject_name": subj_name,
                "price_zone_code": pz_code,
                "price_zone_name": pz_name,
                "center_name": center_name,
                "municipalities": municipalities,
                "is_subzone": is_subzone,
            }
            zones_by_code[pz_code] = record
            zones_by_subject[subj_code].append(record)
            all_zones.append(record)

    return {
        "meta": meta,
        "zones_by_code": zones_by_code,
        "zones_by_subject": zones_by_subject,
        "all_zones": all_zones,
    }


def get_price_zones_data() -> dict[str, Any]:
    xp = get_latest_price_zone_xml()
    if not xp or not xp.exists():
        return {"meta": {}, "zones_by_code": {}, "zones_by_subject": {}, "all_zones": []}
    return _load_price_zones_cached(xp.stat().st_mtime, str(xp))


def get_price_zone_by_code(zone_code: str) -> Optional[dict[str, Any]]:
    """Ищет ценовую зону по точному коду (например, '03.1', '14.05', '77', '84')."""
    code = str(zone_code or "").strip()
    if not code:
        return None
    data = get_price_zones_data()
    if code in data["zones_by_code"]:
        return data["zones_by_code"][code]
    norm = _norm_region_code(code)
    if norm in data["zones_by_code"]:
        return data["zones_by_code"][norm]
    subj_zones = data["zones_by_subject"].get(norm, [])
    return subj_zones[0] if subj_zones else None


def get_zones_for_subject(subject_code: str) -> list[dict[str, Any]]:
    """Возвращает все ценовые зоны субъекта РФ (включая базовую и подзоны .1, .2...)."""
    reg = _norm_region_code(subject_code)
    data = get_price_zones_data()
    return data["zones_by_subject"].get(reg, [])


def resolve_price_zone(
    subject_code: str = "",
    municipality: str = "",
    center_name: str = "",
    zone_code: str = "",
) -> dict[str, Any]:
    """
    Определяет ценовую зону объекта строительства по комбинации параметров из сметы/ПД:
    - zone_code (если указан напрямую, например '24.03' или '24.3')
    - subject_code + municipality / center_name
    Возвращает словарь с найденными зонами и флагом однозначности (exact: bool).
    """
    data = get_price_zones_data()
    if not data["all_zones"]:
        return {"found": False, "exact": False, "matches": [], "reason": "Справочник ценовых зон не загружен"}

    if zone_code:
        z_clean = str(zone_code).strip()
        direct = get_price_zone_by_code(z_clean)
        if direct:
            return {"found": True, "exact": True, "matches": [direct], "reason": "Найдено по коду ценовой зоны"}
        if "." in z_clean:
            p1, p2 = z_clean.split(".", 1)
            alt_1 = f"{_norm_region_code(p1)}.{p2.lstrip('0') or '0'}"
            alt_2 = f"{_norm_region_code(p1)}.{p2.zfill(2)}"
            for alt in (alt_1, alt_2):
                if alt in data["zones_by_code"]:
                    return {
                        "found": True,
                        "exact": True,
                        "matches": [data["zones_by_code"][alt]],
                        "reason": f"Найдено по нормализованному коду ({alt})",
                    }

    reg = _norm_region_code(subject_code)
    candidates = data["zones_by_subject"].get(reg, []) if reg else data["all_zones"]
    if not candidates:
        return {"found": False, "exact": False, "matches": [], "reason": f"Субъект '{subject_code}' не найден"}

    if len(candidates) == 1:
        return {"found": True, "exact": True, "matches": candidates, "reason": "В субъекте выделена единственная ценовая зона"}

    subzones = [z for z in candidates if z["is_subzone"]]
    mun_norm = _norm_text(municipality)
    cen_norm = _norm_text(center_name)

    matched = subzones if subzones else candidates

    if mun_norm:
        mun_hits = []
        mun_core = re.sub(r"\b(м\.р-н|г\.о\.|м\.о\.|город|район|муниципальный|округ)\b", "", mun_norm).strip()
        for z in matched:
            for m in z["municipalities"]:
                m_n = _norm_text(m)
                if mun_norm in m_n or m_n in mun_norm or (mun_core and mun_core in m_n):
                    mun_hits.append(z)
                    break
        if mun_hits:
            matched = mun_hits

    if cen_norm and len(matched) > 1:
        cen_core = re.sub(r"\b(г\.|с\.|пгт\.|п\.|рп\.|гп\.|город|село|поселок)\b", "", cen_norm).strip()
        cen_hits = [
            z for z in matched
            if cen_norm in _norm_text(z["center_name"]) or (cen_core and cen_core in _norm_text(z["center_name"]))
        ]
        if cen_hits:
            matched = cen_hits

    if len(matched) == 1:
        return {"found": True, "exact": True, "matches": matched, "reason": "Определена однозначная ценовая зона"}

    return {
        "found": True,
        "exact": False,
        "matches": matched,
        "reason": "Найдено несколько возможных зон; требуется уточнение муниципалитета или центра зоны",
    }


def sync_price_zones_to_sqlite() -> int:
    """Сохраняет ценовые зоны в indices.db (таблица price_zones) для быстрых SQL-запросов."""
    data = get_price_zones_data()
    zones = data["all_zones"]
    if not zones:
        return 0

    DB_INDICES_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_INDICES_PATH) as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS price_zones (
                price_zone_code TEXT PRIMARY KEY,
                subject_code TEXT NOT NULL,
                subject_name TEXT NOT NULL,
                price_zone_name TEXT NOT NULL,
                center_name TEXT DEFAULT '',
                municipalities_text TEXT DEFAULT '',
                is_subzone INTEGER DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_pz_subject ON price_zones(subject_code);
        """)
        conn.execute("DELETE FROM price_zones")
        conn.executemany(
            """INSERT INTO price_zones
               (price_zone_code, subject_code, subject_name, price_zone_name, center_name, municipalities_text, is_subzone)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    z["price_zone_code"],
                    z["subject_code"],
                    z["subject_name"],
                    z["price_zone_name"],
                    z["center_name"],
                    " | ".join(z["municipalities"]),
                    1 if z["is_subzone"] else 0,
                )
                for z in zones
            ],
        )
        return len(zones)
