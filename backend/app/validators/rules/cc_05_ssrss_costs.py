from typing import List
from app.validators.engine import register_rule, AuditIssue

STAGE = "Перекрестные проверки"
GROUP = "Проверка в ССРСС показателей величины сметной стоимости в целом и в разрезе видов затрат"


def _strip_prefix(num_str: str, prefix: str) -> str:
    s = str(num_str or "").strip()
    if s.upper().startswith(prefix.upper()):
        s = s[len(prefix):].strip()
    return s


def _compare_ssrss_cost(package: dict, cost_key: str, cost_label: str, rule_code: str) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    osr_by_short = {d["short_num"]: d for d in package.get("ОСР", []) if d.get("short_num")}
    lsr_by_short = {d["short_num"]: d for d in package.get("ЛСР", []) if d.get("short_num")}

    for ssr in package.get("ССРСС", []):
        ssr_clean = _strip_prefix(ssr.get("full_num") or ssr.get("short_num"), "ССРСС")
        ssr_clean = _strip_prefix(ssr_clean, "ССР")
        level = ssr.get("price_level", "current")
        level_text = "базисном" if level == "base" else "текущем"

        for item in ssr.get("items", []):
            short_num = item.get("short_num", "")
            ssr_val = round(float(item.get(cost_key, 0.0)), 2)

            if short_num in osr_by_short:
                osr = osr_by_short[short_num]
                osr_clean = _strip_prefix(osr.get("full_num") or short_num, "ОСР")
                ref_val = round(float(osr.get(cost_key, 0.0)), 2)
                if abs(ssr_val - ref_val) > 0.015:
                    issues.append(
                        AuditIssue(
                            rule_code=rule_code,
                            stage=STAGE,
                            filename=ssr["filename"],
                            doc_type="ССРСС",
                            smeta_num=ssr.get("full_num", ""),
                            position=str(item.get("num", "")),
                            check_name=GROUP,
                            description=(
                                f"{cost_label} в позиции ({item.get('num', '')}) ССРСС ({ssr_clean}) "
                                f"в {level_text} уровне цен не соответствует показателю в ОСР ({osr_clean})."
                            ),
                            expected=f"{ref_val:.2f}",
                            actual=f"{ssr_val:.2f}",
                            severity="Ошибка",
                        )
                    )
            elif short_num in lsr_by_short:
                lsr = lsr_by_short[short_num]
                lsr_clean = _strip_prefix(lsr.get("full_num") or short_num, "ЛСР")
                if level == "base":
                    ref_val = round(float(lsr.get(f"{cost_key}_base_rub", 0.0)) / 1000.0, 2)
                else:
                    ref_val = round(float(lsr.get(f"{cost_key}_rub", 0.0)) / 1000.0, 2)

                if abs(ssr_val - ref_val) > 0.015:
                    issues.append(
                        AuditIssue(
                            rule_code=rule_code,
                            stage=STAGE,
                            filename=ssr["filename"],
                            doc_type="ССРСС",
                            smeta_num=ssr.get("full_num", ""),
                            position=str(item.get("num", "")),
                            check_name=GROUP,
                            description=(
                                f"{cost_label} в позиции ({item.get('num', '')}) ССРСС ({ssr_clean}) "
                                f"в {level_text} уровне цен не соответствует показателю в ЛСР ({lsr_clean})."
                            ),
                            expected=f"{ref_val:.2f}",
                            actual=f"{ssr_val:.2f}",
                            severity="Ошибка",
                        )
                    )
    return issues


@register_rule(
    code="CC-05-01",
    name="Проверка итоговой сметной стоимости в позиции ССРСС",
    stage=STAGE,
    group=GROUP,
)
def cc_05_01_ssrss_total(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_ssrss_cost(package, "total", "Итоговая сметная стоимость", "CC-05-01")


@register_rule(
    code="CC-05-02",
    name="Проверка сметной стоимости монтажных работ в позиции ССРСС",
    stage=STAGE,
    group=GROUP,
)
def cc_05_02_ssrss_mounting(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_ssrss_cost(package, "mounting", "Сметная стоимость монтажных работ", "CC-05-02")


@register_rule(
    code="CC-05-03",
    name="Проверка сметной стоимости оборудования в позиции ССРСС",
    stage=STAGE,
    group=GROUP,
)
def cc_05_03_ssrss_equipment(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_ssrss_cost(package, "equipment", "Сметная стоимость оборудования", "CC-05-03")


@register_rule(
    code="CC-05-04",
    name="Проверка сметной стоимости прочих затрат в позиции ССРСС",
    stage=STAGE,
    group=GROUP,
)
def cc_05_04_ssrss_other(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_ssrss_cost(package, "other", "Сметная стоимость прочих затрат", "CC-05-04")


@register_rule(
    code="CC-05-05",
    name="Проверка сметной стоимости строительных работ в позиции ССРСС",
    stage=STAGE,
    group=GROUP,
)
def cc_05_05_ssrss_building(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_ssrss_cost(package, "building", "Сметная стоимость строительных работ", "CC-05-05")
