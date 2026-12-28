from typing import Dict, List
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 2. Математический и индексный аудит расчетов"
GROUP = "Баланс подытогов и лимитированных затрат (ВЗиС, ЗУ) объектной сметы"

RUB_TOLERANCE = 0.02


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _row_elements_sum(row: dict) -> float:
    return round(
        _flt(row.get("building"))
        + _flt(row.get("mounting"))
        + _flt(row.get("equipment"))
        + _flt(row.get("other")),
        2,
    )


# ==============================================================================
# CALC-08-01: Проверка графы 8 (Всего) в итоге с учетом ВЗиС (SubSummary2)
# ==============================================================================
@register_rule(
    code="CALC-08-01",
    name="Проверка расчета значения сметной стоимости по графе 8 (Всего) в итогах с учетом ВЗиС",
    stage=STAGE,
    group=GROUP,
)
def calc_08_01_osr_subsummary2_vzis(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for osr in package.get("ОСР") or []:
        if not isinstance(osr, dict):
            continue
        sub = osr.get("osr_subtotals") or {}
        s1 = sub.get("sub_summary_1")
        s2 = sub.get("sub_summary_2")
        tb_rows = sub.get("temp_buildings") or []

        if not isinstance(s1, dict) or not isinstance(s2, dict):
            continue

        fn = osr.get("filename", "")
        osr_num = osr.get("full_num") or osr.get("short_num") or fn

        tb_total = sum(_flt(r.get("total")) for r in tb_rows if isinstance(r, dict))
        expected = round(_flt(s1.get("total")) + tb_total, 2)
        actual = round(_flt(s2.get("total")), 2)

        if abs(actual - expected) > RUB_TOLERANCE:
            issues.append(
                AuditIssue(
                    rule_code="CALC-08-01",
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="ОСР",
                    smeta_num=osr_num,
                    position="Итого с учетом ВЗиС",
                    check_name="Проверка расчета значения сметной стоимости по графе 8 (Всего) в итогах с учетом ВЗиС",
                    description=(
                        f"В ОСР ({osr_num}) значение по графе 8 (Всего) в подытоге с учетом ВЗиС "
                        f"({actual:.2f} тыс. руб.) не равно сумме итога по ЛСР ({_flt(s1.get('total')):.2f}) "
                        f"и затрат на ВЗиС ({tb_total:.2f})."
                    ),
                    expected=f"{expected:.2f} тыс. руб.",
                    actual=f"{actual:.2f} тыс. руб.",
                    severity="Ошибка",
                )
            )
    return issues


# ==============================================================================
# CALC-08-02: Проверка графы 8 (Всего) в итоге с учетом ВЗиС и зимнего удорожания (SubSummary3)
# ==============================================================================
@register_rule(
    code="CALC-08-02",
    name="Проверка расчета значения сметной стоимости по графе 8 (Всего) в итогах с учетом зимнего удорожания",
    stage=STAGE,
    group=GROUP,
)
def calc_08_02_osr_subsummary3_winter(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for osr in package.get("ОСР") or []:
        if not isinstance(osr, dict):
            continue
        sub = osr.get("osr_subtotals") or {}
        s1 = sub.get("sub_summary_1")
        s2 = sub.get("sub_summary_2")
        s3 = sub.get("sub_summary_3")
        add_rows = sub.get("additions") or []

        if not isinstance(s3, dict):
            continue

        base_block = s2 if isinstance(s2, dict) else s1
        if not isinstance(base_block, dict):
            continue

        fn = osr.get("filename", "")
        osr_num = osr.get("full_num") or osr.get("short_num") or fn

        add_total = sum(_flt(r.get("total")) for r in add_rows if isinstance(r, dict))
        expected = round(_flt(base_block.get("total")) + add_total, 2)
        actual = round(_flt(s3.get("total")), 2)

        if abs(actual - expected) > RUB_TOLERANCE:
            issues.append(
                AuditIssue(
                    rule_code="CALC-08-02",
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="ОСР",
                    smeta_num=osr_num,
                    position="Итого с учетом зимнего удорожания",
                    check_name="Проверка расчета значения сметной стоимости по графе 8 (Всего) в итогах с учетом зимнего удорожания",
                    description=(
                        f"В ОСР ({osr_num}) значение по графе 8 (Всего) в подытоге с учетом зимнего удорожания "
                        f"({actual:.2f} тыс. руб.) не равно сумме предыдущего подытога ({_flt(base_block.get('total')):.2f}) "
                        f"и зимнего удорожания ({add_total:.2f})."
                    ),
                    expected=f"{expected:.2f} тыс. руб.",
                    actual=f"{actual:.2f} тыс. руб.",
                    severity="Ошибка",
                )
            )
    return issues


# ==============================================================================
# CALC-08-03: Проверка графы 8 (Всего) в каждой строке ОСР (гр. 4 + гр. 5 + гр. 6 + гр. 7 = гр. 8)
# ==============================================================================
@register_rule(
    code="CALC-08-03",
    name="Проверка расчета значения сметной стоимости по графе 8 (Всего) в строке",
    stage=STAGE,
    group=GROUP,
)
def calc_08_03_osr_row_horizontal_total(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for osr in package.get("ОСР") or []:
        if not isinstance(osr, dict):
            continue

        fn = osr.get("filename", "")
        osr_num = osr.get("full_num") or osr.get("short_num") or fn
        sub = osr.get("osr_subtotals") or {}

        rows_to_check: List[tuple[str, str, dict]] = []

        # 1. Позиции ЛСР в ОСР
        for it in osr.get("items") or []:
            if isinstance(it, dict):
                pos = str(it.get("num") or "")
                name = str(it.get("reason") or it.get("name") or f"Позиция {pos}").strip()
                rows_to_check.append((pos, name, it))

        # 2. Строки дополнительных затрат (ВЗиС, ЗУ, Прочие)
        for key, label in (
            ("temp_buildings", "ВЗиС"),
            ("additions", "Зимнее удорожание"),
            ("extra", "Прочие доп. затраты"),
        ):
            for idx, r in enumerate(sub.get(key) or [], start=1):
                if isinstance(r, dict):
                    r_name = str(r.get("name") or f"{label} №{idx}").strip()
                    rows_to_check.append((f"{label} ({idx})", r_name, r))

        # 3. Строки подытогов (SubSummary1..4)
        for key, label in (
            ("sub_summary_1", "Итого по ЛСР"),
            ("sub_summary_2", "Итого с учетом ВЗиС"),
            ("sub_summary_3", "Итого с учетом ВЗиС и ЗУ"),
            ("sub_summary_4", "Итого с учетом прочих затрат"),
        ):
            blk = sub.get(key)
            if isinstance(blk, dict):
                rows_to_check.append((label, label, blk))

        for pos, label, row in rows_to_check:
            actual = round(_flt(row.get("total")), 2)
            expected = _row_elements_sum(row)
            if abs(actual - expected) > RUB_TOLERANCE:
                issues.append(
                    AuditIssue(
                        rule_code="CALC-08-03",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ОСР",
                        smeta_num=osr_num,
                        position=pos,
                        check_name="Проверка расчета значения сметной стоимости по графе 8 (Всего) в строке",
                        description=(
                            f"В ОСР ({osr_num}) в строке «{label}» значение по графе 8 (Всего) ({actual:.2f} тыс. руб.) "
                            f"не равно сумме граф 4–7 ({_flt(row.get('building')):.2f} + {_flt(row.get('mounting')):.2f} + "
                            f"{_flt(row.get('equipment')):.2f} + {_flt(row.get('other')):.2f} = {expected:.2f} тыс. руб.)."
                        ),
                        expected=f"{expected:.2f} тыс. руб.",
                        actual=f"{actual:.2f} тыс. руб.",
                        severity="Ошибка",
                    )
                )
    return issues


# ==============================================================================
# CALC-08-04: Проверка графы 8 (Всего) в целом по ЛСР в составе ОСР (SubSummary1)
# ==============================================================================
@register_rule(
    code="CALC-08-04",
    name="Проверка расчета значения сметной стоимости по графе 8 (Всего) в целом по ЛСР",
    stage=STAGE,
    group=GROUP,
)
def calc_08_04_osr_subsummary1_lsr_total(package: dict, ctx: dict) -> List[AuditIssue]:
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

        expected = round(sum(_flt(it.get("total")) for it in items if isinstance(it, dict)), 2)
        actual = round(_flt(s1.get("total")), 2)

        if abs(actual - expected) > RUB_TOLERANCE:
            issues.append(
                AuditIssue(
                    rule_code="CALC-08-04",
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="ОСР",
                    smeta_num=osr_num,
                    position="Итого по ЛСР",
                    check_name="Проверка расчета значения сметной стоимости по графе 8 (Всего) в целом по ЛСР",
                    description=(
                        f"В ОСР ({osr_num}) подытог по графе 8 (Всего) в целом по локальным сметным расчетам "
                        f"({actual:.2f} тыс. руб.) не совпадает с суммой строк ЛСР ({expected:.2f} тыс. руб.)."
                    ),
                    expected=f"{expected:.2f} тыс. руб.",
                    actual=f"{actual:.2f} тыс. руб.",
                    severity="Ошибка",
                )
            )
    return issues


# ==============================================================================
# CALC-08-05: Проверка графы 8 (Всего) в итоге с учетом прочих доп. затрат (SubSummary4)
# ==============================================================================
@register_rule(
    code="CALC-08-05",
    name="Проверка расчета значения сметной стоимости по графе 8 (Всего) в итогах с учетом прочих затрат",
    stage=STAGE,
    group=GROUP,
)
def calc_08_05_osr_subsummary4_extra(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for osr in package.get("ОСР") or []:
        if not isinstance(osr, dict):
            continue
        sub = osr.get("osr_subtotals") or {}
        s4 = sub.get("sub_summary_4")
        extra_rows = sub.get("extra") or []
        if not isinstance(s4, dict):
            continue

        prev_block = next(
            (sub.get(k) for k in ("sub_summary_3", "sub_summary_2", "sub_summary_1") if isinstance(sub.get(k), dict)),
            None,
        )
        if not isinstance(prev_block, dict):
            continue

        fn = osr.get("filename", "")
        osr_num = osr.get("full_num") or osr.get("short_num") or fn

        extra_total = sum(_flt(r.get("total")) for r in extra_rows if isinstance(r, dict))
        expected = round(_flt(prev_block.get("total")) + extra_total, 2)
        actual = round(_flt(s4.get("total")), 2)

        if abs(actual - expected) > RUB_TOLERANCE:
            issues.append(
                AuditIssue(
                    rule_code="CALC-08-05",
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="ОСР",
                    smeta_num=osr_num,
                    position="Итого с учетом прочих затрат",
                    check_name="Проверка расчета значения сметной стоимости по графе 8 (Всего) в итогах с учетом прочих затрат",
                    description=(
                        f"В ОСР ({osr_num}) значение по графе 8 (Всего) в подытоге с учетом прочих затрат "
                        f"({actual:.2f} тыс. руб.) не равно сумме предыдущего подытога ({_flt(prev_block.get('total')):.2f}) "
                        f"и прочих затрат ({extra_total:.2f})."
                    ),
                    expected=f"{expected:.2f} тыс. руб.",
                    actual=f"{actual:.2f} тыс. руб.",
                    severity="Ошибка",
                )
            )
    return issues
