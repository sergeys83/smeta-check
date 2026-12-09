import re
from typing import List, Optional, Tuple
from app.validators.engine import register_rule, AuditIssue
from app.services.fsnb_service import find_resource

STAGE = "Сверка с Базой"
GROUP = "Проверка определения позиций в оборудование"

# В КСР (Классификаторе строительных ресурсов) книги 61–69 относятся к оборудованию (Методика № 421/пр)
# Примеры кодов КСР: 61.1.01.01-0001, ТЦ_62.1.02.03_...
EQUIPMENT_KSR_BOOKS = tuple(f"{i:02d}." for i in range(61, 70))

# Маркеры в наименовании, характерные для оборудования (приборы, агрегаты, установки, шкафы управления и т.п.)
EQUIPMENT_NAME_HINTS = (
    "насос ", "насосный агрегат", "вентилятор ", "кондиционер ", "чиллер ",
    "котел ", "водонагреватель ", "теплообменник ", "трансформатор ",
    "щит распределительный", "шкаф управления", "шкаф автоматики",
    "прибор приемно-контрольный", "извещатель ", "видеокамера ", "коммутатор ",
    "сервер ", "источник бесперебойного питания", "ибп ", "дизель-генератор",
    "лифт ", "эскалатор ", "кран-балка", "таль электрическая",
)

# Маркеры в наименовании, характерные для строительных материалов и изделий
MATERIAL_NAME_HINTS = (
    "бетон ", "раствор ", "песок ", "щебень ", "гравий ", "цемент ",
    "кирпич ", "блок стеновой", "арматура ", "проволока ", "труба стальная",
    "труба полиэтиленовая", "труба полипропиленовая", "кабель ", "провод ",
    "краска ", "эмаль ", "грунтовка ", "шпатлевка ", "штукатурка ",
    "плитка ", "линолеум ", "утеплитель ", "теплоизоляция ", "геотекстиль ",
    "болт ", "гайка ", "шайба ", "саморез ", "дюбель ", "электрод ",
)


def _norm_text(s: Optional[str]) -> str:
    return re.sub(r"\s+", " ", str(s or "").lower().replace("\xa0", " ").replace("ё", "е")).strip()


def _extract_ksr_prefix(raw_code: str) -> str:
    """Извлекает код группы/позиции КСР из шифра (включая шифры КА вида ТЦ_61.1.01.01_...)."""
    c = raw_code.strip()
    if not c:
        return ""
    c_clean = re.sub(r"^(?:ТЦ|КА|ФСБЦ|ФССЦ|ТССЦ)[_\-\s:]+", "", c, flags=re.IGNORECASE)
    m = re.match(r"^(\d{2}\.\d+\.\d{2}\.\d{2}(?:-\d+)?)", c_clean)
    return m.group(1) if m else ""


def _split_prefix_and_code(raw_code: str) -> Tuple[Optional[str], str]:
    c = raw_code.strip()
    if not c:
        return None, ""
    m = re.match(
        r"^(ФСБЦ|ФСЭМ|ФССЦпг|ФССЦ|ТССЦпг|ТСЭМ|ТССЦ)[\s\-_:]+(.+)$",
        c,
        re.IGNORECASE,
    )
    if m:
        return m.group(1), m.group(2).strip()
    return None, c


def _detect_base_year(lsr: dict, prefix: Optional[str]) -> str:
    snb_type = str(lsr.get("snb_type") or lsr.get("snb_name") or "").upper()
    method = str(lsr.get("method") or "").upper()
    pref_u = (prefix or "").upper()
    if "2020" in snb_type or method == "БИМ" or pref_u.startswith(("ФЕР", "ФССЦ", "ФСЭМ")):
        return "2020"
    return "2022"


def _classify_resource_domain(lsr: dict, item: dict) -> Optional[str]:
    """
    Определяет ожидаемую принадлежность ресурсной позиции по данным ФСНБ, КСР и наименованию:
    - 'Equipment' — оборудование
    - 'Material' — материал
    - None — однозначно определить нельзя
    """
    raw_code = str(item.get("code") or "").strip()
    name_norm = f" {_norm_text(item.get('name'))} "
    ksr_code = _extract_ksr_prefix(raw_code)

    # 1. Проверка по книге КСР (книги 61–69 — оборудование, книги 01–59 — строительные материалы и изделия)
    if ksr_code:
        if ksr_code.startswith(EQUIPMENT_KSR_BOOKS):
            return "Equipment"
        book_num = int(ksr_code[:2])
        if 1 <= book_num <= 59:
            return "Material"

    # 2. Проверка по справочнику ФСБЦ / ФССЦ
    if raw_code and not raw_code.upper().startswith(("ТЦ_", "КА_", "ПРАЙС", "СЧЕТ", "КП")):
        prefix, clean_code = _split_prefix_and_code(raw_code)
        if clean_code:
            base_year = _detect_base_year(lsr, prefix)
            supplement = str(lsr.get("snb_addon") or "").strip() or None
            db_res = find_resource(clean_code, supplement=supplement, base_year=base_year)
            if db_res:
                db_type = str(db_res.get("res_type") or db_res.get("type") or "").strip().lower()
                if db_type in ("equipment", "оборудование"):
                    return "Equipment"
                if db_type in ("material", "материал"):
                    return "Material"

    # 3. Эвристика по явным ключевым словам в наименовании (только для позиций без кода КСР)
    if not ksr_code:
        if any(h in name_norm for h in EQUIPMENT_NAME_HINTS):
            return "Equipment"
        if any(h in name_norm for h in MATERIAL_NAME_HINTS):
            return "Material"

    return None


@register_rule(
    code="BASE-06-01",
    name="Проверка определения ресурсных позиций в состав «Материал»",
    stage=STAGE,
    group=GROUP,
)
def base_06_01_resource_as_material(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            if item.get("is_work", True):
                continue

            res_type = str(item.get("res_type") or "").strip()
            summary_type = str(item.get("summary_type") or "").strip()
            if res_type not in ("Material", "Equipment"):
                continue

            expected_domain = _classify_resource_domain(lsr, item)
            if expected_domain != "Material":
                continue

            wrong_tag = res_type == "Equipment"
            wrong_summary = summary_type == "Оборудование"

            if wrong_tag or wrong_summary:
                pos = str(item.get("num", ""))
                raw_code = str(item.get("code") or "").strip()
                name = str(item.get("name") or "").strip()
                actual_desc = (
                    "Тег <Equipment> (Оборудование)"
                    if wrong_tag
                    else f"SummaryType = {summary_type}"
                )
                issues.append(
                    AuditIssue(
                        rule_code="BASE-06-01",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка определения ресурсных позиций в состав «Материал»",
                        description=(
                            f"Ресурсная позиция {pos} ({raw_code} — «{name[:80]}») в ЛСР ({lsr_num}) "
                            f"по классификации ФСНБ/КСР относится к материалам, но в XML определена как оборудование."
                        ),
                        expected="Определение позиции в состав «Материал» (<Material>)",
                        actual=actual_desc,
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="BASE-06-02",
    name="Проверка определения ресурсных позиций в состав «Оборудование»",
    stage=STAGE,
    group=GROUP,
)
def base_06_02_resource_as_equipment(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            if item.get("is_work", True):
                continue

            res_type = str(item.get("res_type") or "").strip()
            summary_type = str(item.get("summary_type") or "").strip()
            if res_type not in ("Material", "Equipment"):
                continue

            expected_domain = _classify_resource_domain(lsr, item)
            if expected_domain != "Equipment":
                continue

            wrong_tag = res_type == "Material"
            wrong_summary = bool(summary_type) and summary_type != "Оборудование"

            if wrong_tag or wrong_summary:
                pos = str(item.get("num", ""))
                raw_code = str(item.get("code") or "").strip()
                name = str(item.get("name") or "").strip()
                actual_desc = (
                    "Тег <Material> (Материал)"
                    if wrong_tag
                    else f"SummaryType = {summary_type}"
                )
                issues.append(
                    AuditIssue(
                        rule_code="BASE-06-02",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка определения ресурсных позиций в состав «Оборудование»",
                        description=(
                            f"Ресурсная позиция {pos} ({raw_code} — «{name[:80]}») в ЛСР ({lsr_num}) "
                            f"по классификации ФСНБ/КСР относится к оборудованию, но в XML определена как материал."
                        ),
                        expected="Определение позиции в состав «Оборудование» (<Equipment>)",
                        actual=actual_desc,
                        severity="Ошибка",
                    )
                )
    return issues
