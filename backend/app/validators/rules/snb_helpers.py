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

# Соответствие номеров приказов Минстроя к ФСНБ-2022 номерам дополнений
ORDER_TO_ADDON_2022 = {
    "905/пр": "1", "1070/пр": "2", "1133/пр": "3", "91/пр": "4",
    "344/пр": "5", "556/пр": "6", "777/пр": "7", "928/пр": "8",
    "114/пр": "9", "345/пр": "10", "557/пр": "11", "782/пр": "12",
    "935/пр": "13", "299/пр": "14", "403/пр": "15", "520/пр": "16",
    "610/пр": "17", "110/пр": "18", "310/пр": "19", "727/пр": "20",
}



def flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def norm_text(s: Optional[str]) -> str:
    return re.sub(r"\s+", " ", str(s or "").lower().replace("\xa0", " ").replace("ё", "е")).strip()


def norm_unit(u: Optional[str]) -> str:
    return norm_text(u).rstrip(".")


def normalize_code_format(code: str) -> str:
    """Приводит пробелы в хвосте шифра КСР/ФСБЦ к дефису: '08.3.11.01 1100' -> '08.3.11.01-1100'."""
    c = re.sub(r"\s+", " ", code.strip())
    # Если после 4-х групп цифр через точку идет пробел и номер позиции (напр. 08.3.11.01 1100)
    c = re.sub(r"^(\d{2}\.\d+\.\d{2}\.\d{2})\s+(\d+)$", r"\1-\2", c)
    return c


def split_prefix_and_code(raw_code: str) -> Tuple[Optional[str], str]:
    c = raw_code.strip()
    if not c:
        return None, ""
    m = re.match(
        r"^(ГЭСНмр|ГЭСНп|ГЭСНм|ГЭСНр|ГЭСН|ФЕРмр|ФЕРп|ФЕРм|ФЕРр|ФЕР|ФСБЦ|ФСЭМ|ФССЦпг|ФССЦ|ТССЦпг|ТСЭМ|ТССЦ)[\s\-_:]+(.+)$",
        c,
        re.IGNORECASE,
    )
    if m:
        return m.group(1), normalize_code_format(m.group(2))
    return None, normalize_code_format(c)


def extract_addon_from_lsr(lsr: dict) -> Optional[str]:
    """Извлекает номер дополнения ФСНБ-2022 из snb_addon или текста приказов <Legal>."""
    addon = str(lsr.get("snb_addon") or "").strip()
    if addon:
        m = re.search(r"(\d+(?:\.\d+)?)", addon)
        if m:
            return m.group(1)
    legal_text = " ".join(
        str(lsr.get(k) or "") for k in ("snb_name", "snb_reg_num", "legal_main", "legal_info")
    )
    for order_num, add_num in reversed(list(ORDER_TO_ADDON_2022.items())):
        if order_num.lower() in legal_text.lower():
            return add_num
    return None


def detect_base_year(lsr: dict, prefix: Optional[str] = None) -> str:
    """Точно определяет редакцию базы ('2020' или '2022') по реквизитам ЛСР и префиксу."""
    snb_type = str(lsr.get("snb_type") or lsr.get("snb_name") or "").upper()
    method = str(lsr.get("method") or "").upper()
    base_year_meta = str(lsr.get("base_year") or lsr.get("price_level_base_year") or "").strip()
    pref_u = (prefix or "").upper()

    # Явные маркеры ФСНБ-2020 (ФЕР, ФССЦ, ТЕР, метод БИМ)
    if pref_u.startswith(("ФЕР", "ФССЦ", "ТЕР", "ТССЦ")):
        return "2020"
    if "2020" in snb_type or base_year_meta == "2020" or method == "БИМ":
        return "2020"

    # Явные маркеры ФСНБ-2022 (ГЭСН, ФСБЦ, метод РИМ, год 2022)
    if pref_u.startswith(("ГЭСН", "ФСБЦ")):
        return "2022"
    if "2022" in snb_type or base_year_meta == "2022" or "РИМ" in method:
        return "2022"

    return "2022"
def enrich_norm_from_resources(db_norm: dict) -> dict:
    """
    Вычисляет нормативные трудозатраты из состава ресурсов расценки в БД:
    - Код '1' или '1-*' -> unit_zt (затраты труда рабочих)
    - Код '2' или '2-*' -> unit_ztm (затраты труда машинистов)
    """
    res_list = db_norm.get("resources") or []
    if not res_list:
        return db_norm

    if db_norm.get("unit_zt") in (None, "", 0, 0.0):
        zt_sum = sum(
            flt(r.get("quantity"))
            for r in res_list
            if str(r.get("res_code") or "").strip() == "1"
            or str(r.get("res_code") or "").strip().startswith("1-")
        )
        if zt_sum > 0:
            db_norm["unit_zt"] = zt_sum

    if db_norm.get("unit_ztm") in (None, "", 0, 0.0):
        ztm_sum = sum(
            flt(r.get("quantity"))
            for r in res_list
            if str(r.get("res_code") or "").strip() == "2"
            or str(r.get("res_code") or "").strip().startswith("2-")
        )
        if ztm_sum > 0:
            db_norm["unit_ztm"] = ztm_sum

    return db_norm


def lookup_norm_for_item(lsr: dict, item: dict) -> Optional[dict]:
    """Ищет расценку в нужной базе (2020 или 2022) и дополнении, с fallback на доступную редакцию."""
    raw_code = str(item.get("code") or "").strip()
    if not raw_code or raw_code.upper().startswith(NON_BASE_PREFIXES):
        return None

    prefix, clean_code = split_prefix_and_code(raw_code)
    if not clean_code:
        return None

    base_year = detect_base_year(lsr, prefix)
    supplement = extract_addon_from_lsr(lsr) if base_year == "2022" else None

    db_norm = find_norm(clean_code, code_prefix=prefix, supplement=supplement, base_year=base_year)
    if db_norm is None and prefix:
        db_norm = find_norm(clean_code, code_prefix=None, supplement=supplement, base_year=base_year)
    # Если в БД загружено другое дополнение ФСНБ-2022, пробуем найти в последнем доступном
    if db_norm is None and supplement:
        db_norm = find_norm(clean_code, code_prefix=prefix, supplement=None, base_year=base_year)
        if db_norm is None and prefix:
            db_norm = find_norm(clean_code, code_prefix=None, supplement=None, base_year=base_year)

    if db_norm is not None:
        enrich_norm_from_resources(db_norm)
    return db_norm


def lookup_resource_for_code(lsr: dict, raw_code: str) -> Optional[dict]:
    """Ищет ресурс (ФСБЦ/ФССЦ/ФСЭМ) в нужной базе с нормализацией пробелов и дефисов."""
    c = raw_code.strip()
    if not c or c.upper().startswith(NON_BASE_PREFIXES):
        return None

    prefix, clean_code = split_prefix_and_code(c)
    if not clean_code:
        return None

    base_year = detect_base_year(lsr, prefix)
    supplement = extract_addon_from_lsr(lsr) if base_year == "2022" else None

    db_res = find_resource(clean_code, supplement=supplement, base_year=base_year)
    if db_res is None and supplement:
        db_res = find_resource(clean_code, supplement=None, base_year=base_year)
    return db_res
