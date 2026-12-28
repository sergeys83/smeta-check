import re
from typing import Dict, List, Optional, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 3. Междокументный аудит сметного пакета"
GROUP = "Проверка в ОСР показателей величины сметной стоимости в целом и в разрезе видов затрат"


def _strip_prefix(num_str: str, prefix: str) -> str:
    s = str(num_str or "").strip()
    if s.upper().startswith(prefix.upper()):
        s = s[len(prefix):].strip()
    return s


def _detect_kind(*parts: str) -> str:
    raw = " ".join(str(p or "") for p in parts).lower()
    if re.search(r"(?:^|[\s(._-])искл(?:[\s)._-]|$)", raw) or "исключ" in raw:
        return "exclude"
    if re.search(r"(?:^|[\s(._-])(?:доб|доп)(?:[\s)._-]|$)", raw) or "добавл" in raw:
        return "add"
    return "regular"


def _doc_key(doc: dict) -> Tuple[str, str]:
    s_num = str(doc.get("short_num") or "").strip()
    kind = doc.get("change_kind") or _detect_kind(
        doc.get("full_num", ""), doc.get("filename", ""), doc.get("name", "")
    )
    return (s_num, kind)


def _find_matching_lsr(
    item: dict,
    osr_kind: str,
    lsr_by_key: Dict[Tuple[str, str], dict],
    lsr_by_short: Dict[str, dict],
) -> Optional[dict]:
    short_num = str(item.get("short_num") or "").strip()
    if not short_num:
        return None
    item_kind = item.get("change_kind") or _detect_kind(
        item.get("reason", ""), item.get("link_file", ""), item.get("name", "")
    )
    if item_kind == "regular" and osr_kind in ("add", "exclude"):
        item_kind = osr_kind

    if (short_num, item_kind) in lsr_by_key:
        return lsr_by_key[(short_num, item_kind)]
    if item_kind == "regular" and short_num in lsr_by_short:
        return lsr_by_short[short_num]
    return None


def _compare_osr_cost(package: dict, cost_key: str, cost_label: str, rule_code: str) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    lsr_by_key: Dict[Tuple[str, str], dict] = {}
    lsr_by_short: Dict[str, dict] = {}

    for d in package.get("ЛСР", []):
        s_num, kind = _doc_key(d)
        if not s_num:
            continue
        lsr_by_key[(s_num, kind)] = d
        if s_num not in lsr_by_short or kind == "regular":
            lsr_by_short[s_num] = d

    for osr in package.get("ОСР", []):
        _, osr_kind = _doc_key(osr)
        osr_clean = _strip_prefix(osr.get("full_num") or osr.get("short_num"), "ОСР")
        is_pnr_osr = "ПНР" in str(osr.get("reason", "")).upper()
        osr_level = osr.get("price_level", "current")
        level_text = "базисном" if osr_level == "base" else "текущем"

        for item in osr.get("items", []):
            lsr = _find_matching_lsr(item, osr_kind, lsr_by_key, lsr_by_short)
            if not lsr:
                continue

            lsr_clean = _strip_prefix(lsr.get("full_num") or item.get("short_num", ""), "ЛСР")
            osr_val = round(float(item.get(cost_key, 0.0)), 2)

            if is_pnr_osr and cost_key in ("total", "other"):
                idle_key = "idle_total_base_rub" if osr_level == "base" else "idle_total_rub"
                idle_rub = float(lsr.get(idle_key, 0.0))
                if idle_rub > 0:
                    lsr_val = round(idle_rub / 1000.0, 2)
                else:
                    rub_key = f"{cost_key}_base_rub" if osr_level == "base" else f"{cost_key}_rub"
                    lsr_val = round(float(lsr.get(rub_key, 0.0)) / 1000.0, 2)
            else:
                rub_key = f"{cost_key}_base_rub" if osr_level == "base" else f"{cost_key}_rub"
                lsr_val = round(float(lsr.get(rub_key, 0.0)) / 1000.0, 2)

            if abs(osr_val - lsr_val) > 0.015:
                issues.append(
                    AuditIssue(
                        rule_code=rule_code,
                        filename=osr["filename"],
                        doc_type="ОСР",
                        smeta_num=osr.get("full_num", ""),
                        position=str(item.get("num", "")),
                        check_name=GROUP,
                        stage=STAGE,
                        description=(
                            f"{cost_label} в позиции ({item.get('num', '')}) ОСР ({osr_clean}) "
                            f"в {level_text} уровне цен не соответствует показателю в ЛСР ({lsr_clean})."
                        ),
                        expected=f"{lsr_val:.2f}",
                        actual=f"{osr_val:.2f}",
                        severity="Ошибка",
                    )
                )
    return issues



@register_rule(
    code="CC-04-01",
    name="Сверка итоговой стоимости ЛСР с графой 8 (Всего) позиции ОСР",
    stage=STAGE,
    group=GROUP,
)
def cc_04_01_osr_total(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_osr_cost(package, "total", "Итоговая сметная стоимость", "CC-04-01")


@register_rule(
    code="CC-04-02",
    name="Сверка стоимости строительных работ ЛСР с графой 4 ОСР",
    stage=STAGE,
    group=GROUP,
)
def cc_04_02_osr_mounting(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_osr_cost(package, "mounting", "Сметная стоимость монтажных работ", "CC-04-02")


@register_rule(
    code="CC-04-03",
    name="Сверка стоимости монтажных работ ЛСР с графой 5 ОСР",
    stage=STAGE,
    group=GROUP,
)
def cc_04_03_osr_equipment(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_osr_cost(package, "equipment", "Сметная стоимость оборудования", "CC-04-03")


@register_rule(
    code="CC-04-04",
    name="Сверка стоимости оборудования ЛСР с графой 6 ОСР",
    stage=STAGE,
    group=GROUP,
)
def cc_04_04_osr_other(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_osr_cost(package, "other", "Сметная стоимость прочих затрат", "CC-04-04")


@register_rule(
    code="CC-04-05",
    name="Сверка стоимости прочих затрат ЛСР с графой 7 ОСР",
    stage=STAGE,
    group=GROUP,
)
def cc_04_05_osr_building(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_osr_cost(package, "building", "Сметная стоимость строительных работ", "CC-04-05")
