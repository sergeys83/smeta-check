"""
Модуль проверки общих итогов (Всего) ОСР (Этап 3. Проверка расчетов -> Проверка расчета общих итогов (Всего) ОСР).

РЕАЛИЗОВАНО В ЭТОМ ФАЙЛЕ (11 арифметических проверок без внешних справочных таблиц):
- CALC-09-01: Проверка значения итогов по ЛСР сметной стоимости монтажных работ (графа 5)
- CALC-09-02: Проверка значения итогов по ЛСР сметной стоимости оборудования (графа 6)
- CALC-09-03: Проверка значения итогов по ЛСР сметной стоимости по всем видам работ (графа 8)
- CALC-09-04: Проверка значения итогов по ЛСР сметной стоимости прочих работ (графа 7)
- CALC-09-05: Проверка значения итогов по ЛСР сметной стоимости строительных работ (графа 4)
- CALC-09-06: Проверка значения итогов сметной стоимости монтажных работ (графа 5) — итог ОСР с учетом ВЗиС/ЗУ/прочих
- CALC-09-07: Проверка значения итогов сметной стоимости оборудования (графа 6) — итог ОСР
- CALC-09-08: Проверка значения итогов сметной стоимости по всем видам работ (графа 8) — вертикальный итог ОСР
- CALC-09-09: Проверка значения итогов сметной стоимости по всем видам работ (графа 8) — горизонтальный итог ОСР
- CALC-09-10: Проверка значения итогов сметной стоимости прочих работ (графа 7) — итог ОСР с учетом ВЗиС/ЗУ/прочих
- CALC-09-11: Проверка значения итогов сметной стоимости строительных работ (графа 4) — итог ОСР с учетом ВЗиС/ЗУ/прочих

(Примечание: 5 перекрестных проверок строк ОСР против файлов ЛСР уже реализованы в cc_04_osr_costs.py: CC-04-01 .. CC-04-05).

ОСТАЛОСЬ ДОБАВИТЬ ПОСЛЕ ЗАГРУЗКИ СПРАВОЧНЫХ ТАБЛИЦ НОРМАТИВОВ (2 проверки):
1. CALC-09-12 — Проверка ДЗ для работ, проводимых в зимнее время
   (требуется справочник нормативов дополнительных затрат в зимнее время по температурным зонам и видам строительства — Приказ Минстроя № 325/пр).
2. CALC-09-13 — Проверка соответствия затрат на ВЗиС
   (требуется справочник нормативов затрат на строительство титульных временных зданий и сооружений по видам объектов — Приказ Минстроя № 332/пр).
"""

from typing import Dict, List
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 2. Математический и индексный аудит расчетов"
GROUP = "Финальный вертикальный и горизонтальный баланс ОСР по графам 4–8"

RUB_TOLERANCE = 0.02


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _sum_rows_by_key(rows: list, key: str) -> float:
    return round(sum(_flt(r.get(key)) for r in (rows or []) if isinstance(r, dict)), 2)


def _calc_expected_osr_summary(osr: dict) -> Dict[str, float]:
    """Считает ожидаемые общие итоги ОСР (<Object>/<Summary>) по строкам ЛСР + ВЗиС + ЗУ + Прочие."""
    sub = osr.get("osr_subtotals") or {}
    items = osr.get("items") or []
    tb_rows = sub.get("temp_buildings") or []
    add_rows = sub.get("additions") or []
    extra_rows = sub.get("extra") or []

    res: Dict[str, float] = {}
    for k in ("building", "mounting", "equipment", "other", "total"):
        lsr_sum = _sum_rows_by_key(items, k)
        tb_sum = _sum_rows_by_key(tb_rows, k)
        add_sum = _sum_rows_by_key(add_rows, k)
        ext_sum = _sum_rows_by_key(extra_rows, k)
        res[k] = round(lsr_sum + tb_sum + add_sum + ext_sum, 2)
    return res


def _check_lsr_subsummary_col(
    package: dict,
    rule_code: str,
    check_name: str,
    col_key: str,
    col_label: str,
) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for osr in package.get("ОСР") or []:
        if not isinstance(osr, dict):
            continue
        sub = osr.get("osr_subtotals") or {}
        s1 = sub.get("sub_summary_1")
        items = osr.get("items") or []
        if not isinstance(s1, dict) or not items:
            continue

        fn = osr.get("filename", "")
        osr_num = osr.get("full_num") or osr.get("short_num") or fn

        expected = _sum_rows_by_key(items, col_key)
        actual = round(_flt(s1.get(col_key)), 2)

        if abs(actual - expected) > RUB_TOLERANCE:
            issues.append(
                AuditIssue(
                    rule_code=rule_code,
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="ОСР",
                    smeta_num=osr_num,
                    position="Итого по ЛСР",
                    check_name=check_name,
                    description=(
                        f"В ОСР ({osr_num}) значение итогов по ЛСР по {col_label} ({actual:.2f} тыс. руб.) "
                        f"не совпадает с суммой по строкам локальных сметных расчетов ({expected:.2f} тыс. руб.)."
                    ),
                    expected=f"{expected:.2f} тыс. руб.",
                    actual=f"{actual:.2f} тыс. руб.",
                    severity="Ошибка",
                )
            )
    return issues


def _check_osr_grand_summary_col(
    package: dict,
    rule_code: str,
    check_name: str,
    col_key: str,
    col_label: str,
) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for osr in package.get("ОСР") or []:
        if not isinstance(osr, dict):
            continue
        items = osr.get("items") or []
        if not items:
            continue

        costs = osr.get("costs") if isinstance(osr.get("costs"), dict) else {}
        actual = round(_flt(costs.get(col_key) if costs.get(col_key) is not None else osr.get(col_key)), 2)
        expected_map = _calc_expected_osr_summary(osr)
        expected = expected_map[col_key]

        if abs(actual - expected) > RUB_TOLERANCE:
            fn = osr.get("filename", "")
            osr_num = osr.get("full_num") or osr.get("short_num") or fn
            issues.append(
                AuditIssue(
                    rule_code=rule_code,
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="ОСР",
                    smeta_num=osr_num,
                    position="Всего по ОСР",
                    check_name=check_name,
                    description=(
                        f"В ОСР ({osr_num}) общий итог сметной стоимости по {col_label} ({actual:.2f} тыс. руб.) "
                        f"не совпадает с суммой по строкам сметы и дополнительных затрат ({expected:.2f} тыс. руб.)."
                    ),
                    expected=f"{expected:.2f} тыс. руб.",
                    actual=f"{actual:.2f} тыс. руб.",
                    severity="Ошибка",
                )
            )
    return issues


# ==============================================================================
# 1–5. Итоги по ЛСР в составе ОСР (SubSummary1) по графам 4, 5, 6, 7, 8
# ==============================================================================
@register_rule(
    code="CALC-09-01",
    name="Проверка расчета значения итогов по ЛСР сметной стоимости монтажных работ (графа 5)",
    stage=STAGE,
    group=GROUP,
)
def calc_09_01_osr_lsr_mounting(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_lsr_subsummary_col(
        package,
        rule_code="CALC-09-01",
        check_name="Проверка расчета значения итогов по ЛСР сметной стоимости монтажных работ (графа 5)",
        col_key="mounting",
        col_label="графе 5 (монтажные работы)",
    )


@register_rule(
    code="CALC-09-02",
    name="Проверка расчета значения итогов по ЛСР сметной стоимости оборудования (графа 6)",
    stage=STAGE,
    group=GROUP,
)
def calc_09_02_osr_lsr_equipment(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_lsr_subsummary_col(
        package,
        rule_code="CALC-09-02",
        check_name="Проверка расчета значения итогов по ЛСР сметной стоимости оборудования (графа 6)",
        col_key="equipment",
        col_label="графе 6 (оборудование)",
    )


@register_rule(
    code="CALC-09-03",
    name="Проверка расчета значения итогов по ЛСР сметной стоимости по всем видам работ (графа 8)",
    stage=STAGE,
    group=GROUP,
)
def calc_09_03_osr_lsr_total(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_lsr_subsummary_col(
        package,
        rule_code="CALC-09-03",
        check_name="Проверка расчета значения итогов по ЛСР сметной стоимости по всем видам работ (графа 8)",
        col_key="total",
        col_label="графе 8 (всего по ЛСР)",
    )


@register_rule(
    code="CALC-09-04",
    name="Проверка расчета значения итогов по ЛСР сметной стоимости прочих работ (графа 7)",
    stage=STAGE,
    group=GROUP,
)
def calc_09_04_osr_lsr_other(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_lsr_subsummary_col(
        package,
        rule_code="CALC-09-04",
        check_name="Проверка расчета значения итогов по ЛСР сметной стоимости прочих работ (графа 7)",
        col_key="other",
        col_label="графе 7 (прочие затраты)",
    )


@register_rule(
    code="CALC-09-05",
    name="Проверка расчета значения итогов по ЛСР сметной стоимости строительных работ (графа 4)",
    stage=STAGE,
    group=GROUP,
)
def calc_09_05_osr_lsr_building(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_lsr_subsummary_col(
        package,
        rule_code="CALC-09-05",
        check_name="Проверка расчета значения итогов по ЛСР сметной стоимости строительных работ (графа 4)",
        col_key="building",
        col_label="графе 4 (строительные работы)",
    )


# ==============================================================================
# 6–11. Общие итоги ОСР (<Object>/<Summary>) по графам 4, 5, 6, 7, 8
# ==============================================================================
@register_rule(
    code="CALC-09-06",
    name="Проверка расчета значения итогов сметной стоимости монтажных работ (графа 5)",
    stage=STAGE,
    group=GROUP,
)
def calc_09_06_osr_total_mounting(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_osr_grand_summary_col(
        package,
        rule_code="CALC-09-06",
        check_name="Проверка расчета значения итогов сметной стоимости монтажных работ (графа 5)",
        col_key="mounting",
        col_label="графе 5 (монтажные работы)",
    )


@register_rule(
    code="CALC-09-07",
    name="Проверка расчета значения итогов сметной стоимости оборудования (графа 6)",
    stage=STAGE,
    group=GROUP,
)
def calc_09_07_osr_total_equipment(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_osr_grand_summary_col(
        package,
        rule_code="CALC-09-07",
        check_name="Проверка расчета значения итогов сметной стоимости оборудования (графа 6)",
        col_key="equipment",
        col_label="графе 6 (оборудование)",
    )


@register_rule(
    code="CALC-09-08",
    name="Проверка расчета значения итогов сметной стоимости по всем видам работ (графа 8, вертикальный итог)",
    stage=STAGE,
    group=GROUP,
)
def calc_09_08_osr_total_all_vertical(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_osr_grand_summary_col(
        package,
        rule_code="CALC-09-08",
        check_name="Проверка расчета значения итогов сметной стоимости по всем видам работ (графа 8, вертикальный итог)",
        col_key="total",
        col_label="графе 8 (всего по ОСР)",
    )


@register_rule(
    code="CALC-09-09",
    name="Проверка расчета значения итогов сметной стоимости по всем видам работ (графа 8, сумма граф 4–7)",
    stage=STAGE,
    group=GROUP,
)
def calc_09_09_osr_total_all_horizontal(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет горизонтальный баланс общих итогов ОСР: Building + Mounting + Equipment + Other == Total."""
    issues: List[AuditIssue] = []
    for osr in package.get("ОСР") or []:
        if not isinstance(osr, dict):
            continue
        costs = osr.get("costs") if isinstance(osr.get("costs"), dict) else {}
        b = _flt(costs.get("building") if costs.get("building") is not None else osr.get("building"))
        m = _flt(costs.get("mounting") if costs.get("mounting") is not None else osr.get("mounting"))
        e = _flt(costs.get("equipment") if costs.get("equipment") is not None else osr.get("equipment"))
        o = _flt(costs.get("other") if costs.get("other") is not None else osr.get("other"))
        tot = round(_flt(costs.get("total") if costs.get("total") is not None else osr.get("total")), 2)

        expected = round(b + m + e + o, 2)
        if abs(tot - expected) > RUB_TOLERANCE:
            fn = osr.get("filename", "")
            osr_num = osr.get("full_num") or osr.get("short_num") or fn
            issues.append(
                AuditIssue(
                    rule_code="CALC-09-09",
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="ОСР",
                    smeta_num=osr_num,
                    position="Всего по ОСР",
                    check_name="Проверка расчета значения итогов сметной стоимости по всем видам работ (графа 8, сумма граф 4–7)",
                    description=(
                        f"В ОСР ({osr_num}) общий итог по графе 8 (Всего) ({tot:.2f} тыс. руб.) не равен сумме "
                        f"графы 4 ({b:.2f}), графы 5 ({m:.2f}), графы 6 ({e:.2f}) и графы 7 ({o:.2f})."
                    ),
                    expected=f"{expected:.2f} тыс. руб.",
                    actual=f"{tot:.2f} тыс. руб.",
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(
    code="CALC-09-10",
    name="Проверка расчета значения итогов сметной стоимости прочих работ (графа 7)",
    stage=STAGE,
    group=GROUP,
)
def calc_09_10_osr_total_other(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_osr_grand_summary_col(
        package,
        rule_code="CALC-09-10",
        check_name="Проверка расчета значения итогов сметной стоимости прочих работ (графа 7)",
        col_key="other",
        col_label="графе 7 (прочие затраты)",
    )


@register_rule(
    code="CALC-09-11",
    name="Проверка расчета значения итогов сметной стоимости строительных работ (графа 4)",
    stage=STAGE,
    group=GROUP,
)
def calc_09_11_osr_total_building(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_osr_grand_summary_col(
        package,
        rule_code="CALC-09-11",
        check_name="Проверка расчета значения итогов сметной стоимости строительных работ (графа 4)",
        col_key="building",
        col_label="графе 4 (строительные работы)",
    )
