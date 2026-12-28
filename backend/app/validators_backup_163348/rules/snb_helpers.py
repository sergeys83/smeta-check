"""Единые утилиты для сверки смет с базами ФСНБ-2020 и ФСНБ-2022."""
import re
from typing import Optional, Tuple
from app.services.fsnb_service import find_norm, find_resource

NON_BASE_PREFIXES = (
    "ТЦ_", "ТЦ-", "КА_", "ПРАЙС", "СЧЕТ", "КП", "ПЕРЕВОЗ", "ПГ_", "ПГ-",
    "ФССЦПГ", "ТССЦПГ", "ОССЦЖ", "ОССПЖ", "ОСЭМЖ", "ОСОЦЖО", "421/ПР",
)

WORK_PREFIXES = (
    "ГЭСНМР", "ГЭСНП", "ГЭСНМ", "ГЭСНР", "ГЭСН",
    "ФЕРМР", "ФЕРП", "ФЕРМ", "ФЕРР", "ФЕР",
)

RES_PREFIXES = ("ФСБЦ", "ФСЭМ", "ФССЦ", "ТСЭМ", "ТССЦ")

ORDER_TO_ADDON_2022 = {
    "378/пр": "1", "703/пр": "2", "905/пр": "3", "1133/пр": "4",
    "84/пр": "5", "335/пр": "6", "551/пр": "7", "817/пр": "8",
    "102/пр": "9", "323/пр": "10", "524/пр": "11", "747/пр": "12",
    "69/пр": "13", "299/пр": "14", "490/пр": "15", "696/пр": "16",
    "91/пр": "17", "301/пр": "18", "435/пр": "18.1", "527/пр": "19", "727/пр": "20",
}

PNR_LEGACY_TO_CANONICAL = {
    "10-1-1": "3-100-01",
    "10-1-2": "3-100-02",
    "10-1-3": "3-100-03",
    "10-3-1": "3-200-01",
    "10-3-2": "3-200-02",
    "10-3-3": "3-200-03",
    "10-2-1": "3-300-01",
    "10-3-0": "3-300-01",
    "10-4-1": "3-400-01",
}

SHORT_LABOR_CODE_RE = re.compile(r"^([145])-(\d)-(\d)$")
DB_ENG_CODE_RE = re.compile(r"^3-(\d)00-0?(\d)$")


def normalize_resource_code(raw_code: str, is_pnr: bool = False) -> str:
    """
    Приводит шифры затрат труда всех 5 категорий к каноническому формату ФСНБ-2022 и Сплит-формы ФГИС ЦС:
    - 1-100-10..80 (рабочие СМР по среднему разряду)
    - 2-100-01..08 (рабочие ПНР 1-8 разряда)
    - 3-100-01..03, 3-200-01..03, 3-300-01, 3-400-01 (техники, инженеры, ведущий инженер, гл. технолог)
    - 4-100-010..100 (машинисты с 3-значным разрядом)
    - 5-100-01..08 (реставраторы 1-8 разряда)
    """
    code = str(raw_code or "").strip()
    if not code:
        return ""

    if code in PNR_LEGACY_TO_CANONICAL:
        return PNR_LEGACY_TO_CANONICAL[code]

    m = SHORT_LABOR_CODE_RE.match(code)
    if m:
        prefix, whole_grade, tenth_grade = m.groups()
        if prefix == "4":
            return f"4-100-0{whole_grade}{tenth_grade}"
        if prefix == "5" and tenth_grade == "0" and 1 <= int(whole_grade) <= 8:
            return f"5-100-0{whole_grade}"
        if prefix == "1" and tenth_grade == "0" and 1 <= int(whole_grade) <= 8 and is_pnr:
            return f"2-100-0{whole_grade}"
        return f"{prefix}-100-{whole_grade}{tenth_grade}"

    m_eng = DB_ENG_CODE_RE.match(code)
    if m_eng:
        cat_group, grade = m_eng.groups()
        return f"3-{cat_group}00-0{grade}"

    return code


normalize_norm_resource_code = normalize_resource_code

def is_pnr_item(item: dict) -> bool:
    raw_code = str(item.get("code") or "").strip().upper()
    pref = str(item.get("prefix") or "").strip().upper()
    wt = str(item.get("work_type") or "").strip().lower()
    return (
        pref.startswith(("ГЭСНП", "ФЕРП"))
        or raw_code.startswith(("ГЭСНП", "ФЕРП"))
        or "пусконалад" in wt
        or "пнр" in wt
    )


def flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).replace(",", ".").replace(" ", "").strip())
    except (ValueError, TypeError):
        return 0.0

#Нормализация текста в разных кодировках.

_HOMOGLYPHS = str.maketrans("abcehkmnoptxyABCEHKMNOPTXY", "авсенкмнортхуАВСЕНКМНОРТХУ")

def norm_text(s: Optional[str]) -> str:
    if not s:
        return ""
    text = str(s).lower().replace("ё", "е").translate(_HOMOGLYPHS)
    text = re.sub(r"[«»\"'()\[\],;:—–\-]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text

def norm_unit(u: Optional[str]) -> str:
    if not u:
        return ""
    s = str(u).lower().replace("ё", "е").replace(".", "").replace(" ", "").strip()
    s = s.replace("м2", "м²").replace("м3", "м³")
    return s

def split_prefix_and_code(raw_code: str) -> Tuple[str, str]:
    s = re.sub(r"\s+", " ", str(raw_code or "").strip())
    if not s:
        return "", ""
    up = s.upper()
    for pref in WORK_PREFIXES:
        if up.startswith(pref):
            rest = s[len(pref):].lstrip(" -:")
            return pref, rest
    for pref in RES_PREFIXES:
        if up.startswith(pref):
            rest = s[len(pref):].lstrip(" -:")
            return pref, rest
    parts = s.split(None, 1)
    if len(parts) == 2 and re.match(r"^[А-ЯA-ZЁ\-]+$", parts[0], re.IGNORECASE):
        return parts[0].upper(), parts[1].strip()
    return "", s

def detect_base_year(lsr: dict, prefix: Optional[str] = None) -> str:
    snb_type = str(lsr.get("snb_type") or lsr.get("snb_name") or "").upper()
    method = str(lsr.get("method") or "").upper()
    pref_u = (prefix or "").upper()

    if pref_u.startswith(("ГЭСН", "ФСБЦ")):
        return "2022"
    if pref_u.startswith(("ФЕР", "ФССЦ", "ТЕР", "ТССЦ")):
        return "2020"
    if "РИМ" in method or "2022" in snb_type or "1046/ПР" in snb_type:
        return "2022"
    if method == "БИМ" or "2020" in snb_type or "519/ПР" in snb_type:
        return "2020"
    return "2022"

def detect_addon_2022(lsr: dict) -> Optional[str]:
    addon_raw = str(lsr.get("snb_addon") or "").lower()
    if not addon_raw:
        return None
    m_num = re.search(r"доп(?:олнение|\.)?\s*№?\s*(\d+)", addon_raw)
    if m_num:
        return m_num.group(1)
    for order_num in reversed(list(ORDER_TO_ADDON_2022.keys())):
        if order_num in addon_raw:
            return ORDER_TO_ADDON_2022[order_num]
    return None

def enrich_norm_from_resources(db_norm: dict) -> dict:
    """
    Вычисляет нормативные трудозатраты из состава ресурсов ФСНБ (ИАС ЦС):
    - Рабочие (unit_zt): код '1' (итоговый) либо сумма '1-*' (средний разряд) / '2-100-*' (разрядная сетка рабочих)
    - Машинисты (unit_ztm): код '2'
    """
    res_list = db_norm.get("resources") or []
    if not res_list:
        return db_norm

    seen_res = set()
    unique_res = []
    for r in res_list:
        rc = str(r.get("res_code") or "").strip()
        if rc and rc not in seen_res:
            seen_res.add(rc)
            unique_res.append(r)

    if db_norm.get("unit_zt") in (None, "", 0, 0.0):
        exact_1 = [flt(r.get("quantity")) for r in unique_res if str(r.get("res_code") or "").strip() == "1"]
        detail_1 = [
            flt(r.get("quantity"))
            for r in unique_res
            if str(r.get("res_code") or "").strip().startswith(("1-", "2-100-"))
        ]
        zt_sum = sum(exact_1) if exact_1 else sum(detail_1)
        if zt_sum > 0:
            db_norm["unit_zt"] = zt_sum

    if db_norm.get("unit_ztm") in (None, "", 0, 0.0):
        exact_2 = [flt(r.get("quantity")) for r in unique_res if str(r.get("res_code") or "").strip() == "2"]
        if exact_2 and sum(exact_2) > 0:
            db_norm["unit_ztm"] = sum(exact_2)

    return db_norm


def is_non_norm_item(item: dict) -> bool:
    if not item.get("is_work", True):
        return True
    work_type = str(item.get("work_type") or "").strip().lower()
    pref = str(item.get("prefix") or "").strip().upper()
    raw_code = str(item.get("code") or "").strip().upper()
    if work_type == "перевозка" or item.get("is_transport"):
        return True
    if pref in ("ФССЦПГ", "ТССЦПГ", "ПГ", "ПЕРЕВОЗ") or raw_code.startswith(NON_BASE_PREFIXES):
        return True
    if not pref and re.match(r"^(?:\d{2}-\d{2}-\d-\d{2}-\d{4}|\d{2}-\d+)$", raw_code):
        return True
    return False

def lookup_norm_for_item(lsr: dict, item: dict) -> Optional[dict]:
    if is_non_norm_item(item):
        return None
    raw_code = str(item.get("code") or "").strip()
    if not raw_code:
        return None

    prefix, clean_code = split_prefix_and_code(raw_code)
    if not clean_code:
        return None

    base_year = detect_base_year(lsr, prefix)
    addon = detect_addon_2022(lsr) if base_year == "2022" else None

    res = find_norm(clean_code, base_year=base_year, prefix=prefix or None, addon=addon)
    if not res and addon:
        res = find_norm(clean_code, base_year=base_year, prefix=prefix or None, addon=None)
    if not res and prefix:
        res = find_norm(clean_code, base_year=base_year, prefix=None, addon=None)
    return enrich_norm_from_resources(res) if res else None

def lookup_norm_strict_edition(lsr: dict, item: dict) -> Optional[dict]:
    """
    Ищет расценку строго в той редакции/дополнении ФСНБ, которая указана в заголовке сметы
    (без тихого переключения на другие дополнения, если в указанной редакции шифра нет).
    """
    if is_non_norm_item(item):
        return None
    raw_code = str(item.get("code") or "").strip()
    if not raw_code:
        return None

    prefix, clean_code = split_prefix_and_code(raw_code)
    if not clean_code:
        return None

    base_year = detect_base_year(lsr, prefix)
    addon = detect_addon_2022(lsr) if base_year == "2022" else None

    res = find_norm(clean_code, base_year=base_year, prefix=prefix or None, addon=addon)
    if not res and addon and "." in addon:
        res = find_norm(clean_code, base_year=base_year, prefix=prefix or None, addon=addon.split(".")[0])
    if not res and prefix:
        res = find_norm(clean_code, base_year=base_year, prefix=None, addon=addon)
    return enrich_norm_from_resources(res) if res else None


def lookup_resource_for_code(lsr: dict, raw_code: str) -> Optional[dict]:
    code_s = str(raw_code or "").strip()
    if not code_s or code_s.upper().startswith(NON_BASE_PREFIXES):
        return None
    prefix, clean_code = split_prefix_and_code(code_s)
    if not clean_code:
        return None
    base_year = detect_base_year(lsr, prefix)
    addon = detect_addon_2022(lsr) if base_year == "2022" else None
    res = find_resource(clean_code, base_year=base_year, prefix=prefix or None, addon=addon)
    if not res and addon:
        res = find_resource(clean_code, base_year=base_year, prefix=prefix or None, addon=None)
    if not res and prefix:
        res = find_resource(clean_code, base_year=base_year, prefix=None, addon=None)
    return res
# Алиас для обратной совместимости с base_02_code_presence.py и base_03_norm_params.py
extract_addon_from_lsr = detect_addon_2022
