"""
Модуль проверки общих итогов ССРСС (Этап 3. Проверка расчетов -> Проверка расчета общих итогов ССРСС).
Все 5 проверок по графам 4, 5, 6, 7 и 8 финального блока <Summary> работают без внешних справочных таблиц.
"""

from typing import List
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 2. Математический и индексный аудит расчетов"
GROUP = "Финальный вертикальный и горизонтальный баланс ССРСС"

RUB_TOLERANCE = 0.02


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0

def _check_ssrss_grand_column(
    package: dict,
    rule_code: str,
    check_name: str,
    col_key: str,
    col_label: str,
) -> List[AuditIssue]:
    issues: List[AuditIssue] = []

    for ssr in package.get("ССРСС") or []:
        if not isinstance(ssr, dict):
            continue
        ssr_data = ssr.get("ssr") or {}
        chapters = ssr_data.get("chapters") or []
        extra_rows = ssr_data.get("extra_rows") or []
        grand_total = ssr_data.get("grand_total") or {}
        if (not chapters and not extra_rows) or not isinstance(grand_total, dict):
            continue

        fn = ssr.get("filename", "")
        ssr_num = ssr.get("full_num") or ssr.get("short_num") or fn

        chapters_sum = sum(
            _flt((ch.get("summary") or {}).get(col_key))
            for ch in chapters
            if isinstance(ch, dict)
        )
        extra_sum = sum(
            _flt(r.get(col_key))
            for r in extra_rows
            if isinstance(r, dict)
        )
        expected = round(chapters_sum + extra_sum, 2)
        actual = round(_flt(grand_total.get(col_key)), 2)

        if abs(actual - expected) > RUB_TOLERANCE:
            issues.append(
                AuditIssue(
                    rule_code=rule_code,
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="ССРСС",
                    smeta_num=ssr_num,
                    position="Всего по ССРСС",
                    check_name=check_name,
                    description=(
                        f"В ССРСС ({ssr_num}) общий итог по {col_label} ({actual:.2f} тыс. руб.) "
                        f"не совпадает с суммой итогов по всем главам и лимитированным затратам "
                        f"({expected:.2f} тыс. руб.)."
                    ),
                    expected=f"{expected:.2f} тыс. руб.",
                    actual=f"{actual:.2f} тыс. руб.",
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(
    code="CALC-12-01",
    name="Проверка расчета значения итогов сметной стоимости монтажных работ (графа 5)",
    stage=STAGE,
    group=GROUP,
)
def calc_12_01_ssrss_grand_mounting(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_ssrss_grand_column(
        package,
        rule_code="CALC-12-01",
        check_name="Проверка расчета значения итогов сметной стоимости монтажных работ (графа 5)",
        col_key="mounting",
        col_label="графе 5 (монтажные работы)",
    )


@register_rule(
    code="CALC-12-02",
    name="Проверка расчета значения итогов сметной стоимости оборудования (графа 6)",
    stage=STAGE,
    group=GROUP,
)
def calc_12_02_ssrss_grand_equipment(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_ssrss_grand_column(
        package,
        rule_code="CALC-12-02",
        check_name="Проверка расчета значения итогов сметной стоимости оборудования (графа 6)",
        col_key="equipment",
        col_label="графе 6 (оборудование)",
    )


@register_rule(
    code="CALC-12-03",
    name="Проверка расчета значения итогов сметной стоимости по всем видам работ и затрат (графа 8)",
    stage=STAGE,
    group=GROUP,
)
def calc_12_03_ssrss_grand_total(package: dict, ctx: dict) -> List[AuditIssue]:
    issues = _check_ssrss_grand_column(
        package,
        rule_code="CALC-12-03",
        check_name="Проверка расчета значения итогов сметной стоимости по всем видам работ и затрат (графа 8)",
        col_key="total",
        col_label="графе 8 (всего по ССРСС)",
    )
    # Горизонтальный баланс итоговой строки ССРСС: гр. 4 + гр. 5 + гр. 6 + гр. 7 == гр. 8
    for ssr in package.get("ССРСС") or []:
        if not isinstance(ssr, dict):
            continue
        grand_total = (ssr.get("ssr") or {}).get("grand_total") or {}
        if not isinstance(grand_total, dict):
            continue

        b = _flt(grand_total.get("building"))
        m = _flt(grand_total.get("mounting"))
        e = _flt(grand_total.get("equipment"))
        o = _flt(grand_total.get("other"))
        tot = round(_flt(grand_total.get("total")), 2)
        exp = round(b + m + e + o, 2)

        if tot > 0 and abs(tot - exp) > RUB_TOLERANCE:
            fn = ssr.get("filename", "")
            ssr_num = ssr.get("full_num") or ssr.get("short_num") or fn
            issues.append(
                AuditIssue(
                    rule_code="CALC-12-03",
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="ССРСС",
                    smeta_num=ssr_num,
                    position="Всего по ССРСС",
                    check_name="Проверка расчета значения итогов сметной стоимости по всем видам работ и затрат (графа 8)",
                    description=(
                        f"В ССРСС ({ssr_num}) общий итог по графе 8 (Всего) ({tot:.2f} тыс. руб.) "
                        f"не равен сумме граф 4–7 ({exp:.2f} тыс. руб.)."
                    ),
                    expected=f"{exp:.2f} тыс. руб.",
                    actual=f"{tot:.2f} тыс. руб.",
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(
    code="CALC-12-04",
    name="Проверка расчета значения итогов сметной стоимости прочих работ (графа 7)",
    stage=STAGE,
    group=GROUP,
)
def calc_12_04_ssrss_grand_other(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_ssrss_grand_column(
        package,
        rule_code="CALC-12-04",
        check_name="Проверка расчета значения итогов сметной стоимости прочих работ (графа 7)",
        col_key="other",
        col_label="графе 7 (прочие затраты)",
    )


@register_rule(
    code="CALC-12-05",
    name="Проверка расчета значения итогов сметной стоимости строительных работ (графа 4)",
    stage=STAGE,
    group=GROUP,
)
def calc_12_05_ssrss_grand_building(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_ssrss_grand_column(
        package,
        rule_code="CALC-12-05",
        check_name="Проверка расчета значения итогов сметной стоимости строительных работ (графа 4)",
        col_key="building",
        col_label="графе 4 (строительные работы)",
    )
