import re
from typing import List, Optional
from app.validators.engine import register_rule, AuditIssue
from app.validators.rules.snb_helpers import lookup_resource_for_code, norm_text

STAGE = "Этап 1. Аудит нормативной базы и состава сметных позиций"
GROUP = "Контроль классификации ресурсов: Материалы vs Оборудование (по КСР)"

# В КСР (Классификаторе строительных ресурсов) книги 61–69 относятся к оборудованию (Методика № 421/пр)
EQUIPMENT_KSR_BOOKS = tuple(f"{i:02d}." for i in range(61, 70))

# По п. 113–115 Методики № 421/пр к оборудованию также относятся мебель/инвентарь
# первоначального оснащения и технологические емкости/резервуары по конъюнктурному анализу (ТЦ_)
TC_EQUIPMENT_EXCEPTIONS = (
    "мебел", "стол ", "стул", "кресл", "шкаф ", "тумб", "стеллаж", "диван",
    "резервуар", "емкост", "бассейн", "градирн", "котл", "станци", "установк",
    "комплекс", "модул", "агрегат", "аппарат", "блок-бокс", "контейнер ",
)

# Маркеры в наименовании, характерные для оборудования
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


def _extract_ksr_prefix(raw_code: str) -> str:
    """Извлекает код группы/позиции КСР из шифра (включая шифры КА вида ТЦ_61.1.01.01_...)."""
    c = raw_code.strip()
    if not c:
        return ""
    c_clean = re.sub(r"^(?:ТЦ|КА|ФСБЦ|ФССЦ|ТССЦ)[_\-\s:]+", "", c, flags=re.IGNORECASE)
    m = re.match(r"^(\d{2}\.\d+\.\d{2}\.\d{2}(?:-\d+)?)", c_clean)
    return m.group(1) if m else ""


def _is_tc_code(raw_code: str) -> bool:
    return bool(re.match(r"^(?:ТЦ|КА)[_\-\s:]", raw_code.strip(), flags=re.IGNORECASE))


def _classify_resource_domain(lsr: dict, item: dict) -> Optional[str]:
    """
    Определяет ожидаемую принадлежность ресурсной позиции по данным ФСНБ, КСР и наименованию:
    - 'Equipment' — оборудование
    - 'Material' — материал
    - None — однозначно определить нельзя
    """
    raw_code = str(item.get("code") or "").strip()
    name_norm = f" {norm_text(item.get('name'))} "
    ksr_code = _extract_ksr_prefix(raw_code)

    # 1. Если в шифре (включая ТЦ_18.4.01.04_...) явно указан код КСР:
    # книги 61–69 — оборудование, книги 01–59 — строительные материалы
    if ksr_code:
        if ksr_code.startswith(EQUIPMENT_KSR_BOOKS) or ksr_code.startswith(("77.", "89.")):
            return "Equipment"
        book_num = int(ksr_code[:2])
        if 1 <= book_num <= 59:
            return "Material"


    # 2. Позиции КА без кода КСР (с кодом ОКПД2 вида ТЦ_104_38_...):
    # по п. 113–115 Методики № 421/пр мебель/инвентарь и технологические емкости относятся к оборудованию
    if _is_tc_code(raw_code):
        if any(h in name_norm for h in EQUIPMENT_NAME_HINTS) or any(h in name_norm for h in TC_EQUIPMENT_EXCEPTIONS):
            return "Equipment"
        if any(h in name_norm for h in MATERIAL_NAME_HINTS):
            return "Material"
        return None

    # 3. Проверка по справочнику ФСБЦ / ФССЦ через snb_helpers
    if raw_code:
        db_res = lookup_resource_for_code(lsr, raw_code)
        if db_res:
            db_type = str(db_res.get("res_type") or db_res.get("type") or "").strip().lower()
            if db_type in ("equipment", "оборудование"):
                return "Equipment"
            if db_type in ("material", "материал"):
                return "Material"

    # 4. Эвристика по явным ключевым словам в наименовании (только для позиций без кода КСР)
    if any(h in name_norm for h in EQUIPMENT_NAME_HINTS):
        return "Equipment"
    if any(h in name_norm for h in MATERIAL_NAME_HINTS):
        return "Material"

    return None



@register_rule(
    code="BASE-06-01",
    name="Выявление строительных материалов, ошибочно отнесенных в «Оборудование»",
    stage=STAGE,
    group=GROUP,
)
def base_06_01_resource_as_material(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = list()
    for lsr in package.get("ЛСР", list()):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", list()):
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
                        check_name="Выявление строительных материалов, ошибочно отнесенных в «Оборудование»",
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
    name="Выявление оборудования, ошибочно учтенного в составе «Материалов»",
    stage=STAGE,
    group=GROUP,
)
def base_06_02_resource_as_equipment(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = list()
    for lsr in package.get("ЛСР", list()):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", list()):
            if item.get("is_work", True):
                continue

            res_type = str(item.get("res_type") or "").strip()
            if res_type not in ("Material", "Equipment"):
                continue

            expected_domain = _classify_resource_domain(lsr, item)
            if expected_domain != "Equipment":
                continue

            if res_type == "Material":
                pos = str(item.get("num", ""))
                raw_code = str(item.get("code") or "").strip()
                name = str(item.get("name") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="BASE-06-02",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Выявление оборудования, ошибочно учтенного в составе «Материалов»",
                        description=(
                            f"Ресурсная позиция {pos} ({raw_code} — «{name[:80]}») в ЛСР ({lsr_num}) "
                            f"по классификации ФСНБ/КСР относится к оборудованию, но в XML определена как материал."
                        ),
                        expected="Определение позиции в состав «Оборудование» (<Equipment>)",
                        actual="Тег <Material> (Материал)",
                        severity="Ошибка",
                    )
                )
    return issues
