from typing import List
from app.validators.engine import register_rule, AuditIssue

STAGE = "Перекрестные проверки"
GROUP = "Проверка в ОСР показателей величины сметной стоимости в целом и в разрезе видов затрат"


def _strip_prefix(num_str: str, prefix: str) -> str:
    s = str(num_str or "").strip()
    if s.upper().startswith(prefix.upper()):
        s = s[len(prefix):].strip()
    return s


def _compare_osr_cost(package: dict, cost_key: str, cost_label: str, rule_code: str) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    lsr_by_short = {d["short_num"]: d for d in package.get("ЛСР", []) if d.get("short_num")}

    for osr in package.get("ОСР", []):
        osr_clean = _strip_prefix(osr.get("full_num") or osr.get("short_num"), "ОСР")
        is_pnr_osr = "ПНР" in str(osr.get("reason", "")).upper()

        for item in osr.get("items", []):
            short_num = item.get("short_num", "")
            lsr = lsr_by_short.get(short_num)
            if not lsr:
                continue

            lsr_clean = _strip_prefix(lsr.get("full_num") or short_num, "ЛСР")
            osr_val = round(float(item.get(cost_key, 0.0)), 2)

            if is_pnr_osr and cost_key in ("total", "other") and lsr.get("idle_total_rub", 0.0) > 0:
                lsr_val = round(float(lsr["idle_total_rub"]) / 1000.0, 2)
            else:
                lsr_val = round(float(lsr.get(f"{cost_key}_rub", 0.0)) / 1000.0, 2)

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
                            f"в текущем уровне цен не соответствует показателю в ЛСР ({lsr_clean})."
                        ),
                        expected=f"{lsr_val:.2f}",
                        actual=f"{osr_val:.2f}",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CC-04-01",
    name="Проверка итоговой сметной стоимости в позиции ОСР",
    stage=STAGE,
    group=GROUP,
)
def cc_04_01_osr_total(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_osr_cost(package, "total", "Итоговая сметная стоимость", "CC-04-01")


@register_rule(
    code="CC-04-02",
    name="Проверка сметной стоимости монтажных работ в позиции ОСР",
    stage=STAGE,
    group=GROUP,
)
def cc_04_02_osr_mounting(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_osr_cost(package, "mounting", "Сметная стоимость монтажных работ", "CC-04-02")


@register_rule(
    code="CC-04-03",
    name="Проверка сметной стоимости оборудования в позиции ОСР",
    stage=STAGE,
    group=GROUP,
)
def cc_04_03_osr_equipment(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_osr_cost(package, "equipment", "Сметная стоимость оборудования", "CC-04-03")


@register_rule(
    code="CC-04-04",
    name="Проверка сметной стоимости прочих затрат в позиции ОСР",
    stage=STAGE,
    group=GROUP,
)
def cc_04_04_osr_other(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_osr_cost(package, "other", "Сметная стоимость прочих затрат", "CC-04-04")


@register_rule(
    code="CC-04-05",
    name="Проверка сметной стоимости строительных работ в позиции ОСР",
    stage=STAGE,
    group=GROUP,
)
def cc_04_05_osr_building(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_osr_cost(package, "building", "Сметная стоимость строительных работ", "CC-04-05")
