from typing import List
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 2. Математический и индексный аудит расчетов"
GROUP = "Внутренний баланс элементов внутри единичной расценки"

RUB_TOLERANCE = 0.02
QTY_TOLERANCE = 0.001


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _internal_resources(item: dict, res_type: str) -> List[dict]:
    """Возвращает ресурсы из закрытой части расценки (<Cost><ResourcesInternal>) заданного типа."""
    return [
        r for r in (item.get("resources") or [])
        if isinstance(r, dict)
        and not r.get("is_unaccounted")
        and not r.get("is_refined_override")
        and str(r.get("res_type") or "") == res_type
    ]


def _surcharges_sum(item: dict, level: str) -> float:
    key = "total_base" if level == "base" else "total_cur"
    total = 0.0
    for sc in item.get("machinist_surcharges") or []:
        if isinstance(sc, dict):
            total += _flt(sc.get(key) if level == "base" else (sc.get("total_cur") or sc.get("total")))
    return round(total, 2)


# ==============================================================================
# 1–2. Затраты труда рабочих и машинистов (БИМ 3.01 и РИМ 3.01)
# ==============================================================================
@register_rule(
    code="CALC-06-01",
    name="Несоответствие затрат труда машинистов",
    stage=STAGE,
    group=GROUP,
)
@register_rule(
    code="CALC-06-01",
    name="Несоответствие затрат труда машинистов",
    stage=STAGE,
    group=GROUP,
)
def calc_06_01_machinist_labor_costs(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue

            actual_ztm = _flt(item.get("ztm"))
            machines = _internal_resources(item, "Machine")
            mach_entries = [m.get("machinist") for m in machines if isinstance(m.get("machinist"), dict)]

            if mach_entries:
                expected_ztm = round(sum(_flt(mc.get("qty")) for mc in mach_entries), 4)
            else:
                unit_ztm = _flt(item.get("unit_ztm"))
                qty = _flt(item.get("qty"))
                if unit_ztm == 0.0 or qty == 0.0:
                    continue
                ztm_coef = _item_bim_coef(item, "ЗТМ")
                if ztm_coef == 1.0:
                    ztm_coef = _item_bim_coef(item, "ОТМ")
                expected_ztm = round(unit_ztm * qty * ztm_coef, 4)

            if (actual_ztm != 0.0 or expected_ztm != 0.0) and abs(actual_ztm - expected_ztm) > QTY_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-06-01",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Несоответствие затрат труда машинистов",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) итоговые затраты труда машинистов "
                            f"({actual_ztm:g} чел.-ч) не соответствуют расчету ({expected_ztm:g} чел.-ч)."
                        ),
                        expected=f"{expected_ztm:g} чел.-ч",
                        actual=f"{actual_ztm:g} чел.-ч",
                        severity="Ошибка",
                    )
                )
    return issues





# ==============================================================================
# 3–4. Прямые затраты (итоговая сметная стоимость по расценке) (баз. / тек.)
# ==============================================================================
@register_rule(
    code="CALC-06-03",
    name="Проверка расчета итоговой сметной стоимости по расценке в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_06_03_norm_direct_base(package: dict, ctx: dict) -> List[AuditIssue]:
    """Только БИМ 3.01: Direct = ОТ + ЭМ + Мат (ОТМ в БИМ уже включена в ЭМ)."""
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        if str(lsr.get("method") or "").upper() == "РИМ":
            continue
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue
            direct_b = _flt(item.get("direct_base"))
            ot_b = _flt(item.get("ot_base"))
            em_b = _flt(item.get("em_base"))
            mat_b = _flt(item.get("mat_base"))
            if direct_b == 0.0 and (ot_b + em_b + mat_b) == 0.0:
                continue

            expected_b = round(ot_b + em_b + mat_b, 2)
            if abs(direct_b - expected_b) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-06-03",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета итоговой сметной стоимости по расценке в базисном уровне цен",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) базисные прямые затраты расценки "
                            f"({direct_b:.2f} руб.) не равны сумме ОТ ({ot_b:.2f}), ЭМ ({em_b:.2f}) и Мат ({mat_b:.2f})."
                        ),
                        expected=f"{expected_b:.2f} руб.",
                        actual=f"{direct_b:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-06-04",
    name="Проверка расчета итоговой сметной стоимости по расценке в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_06_04_norm_direct_current(package: dict, ctx: dict) -> List[AuditIssue]:
    """РИМ 3.01: Direct = ОТ + ЭМ + ОТМ + Мат; БИМ 3.01: Direct = ОТ + ЭМ + Мат."""
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        is_rim = str(lsr.get("method") or "").upper() == "РИМ"
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue
            direct_c = _flt(item.get("direct_cur"))
            ot_c = _flt(item.get("ot_cur"))
            em_c = _flt(item.get("em_cur"))
            otm_c = _flt(item.get("otm_cur"))
            mat_c = _flt(item.get("mat_cur"))
            if direct_c == 0.0:
                continue

            if is_rim:
                expected_c = round(ot_c + em_c + otm_c + mat_c, 2)
                formula_desc = f"ОТ ({ot_c:.2f}), ЭМ ({em_c:.2f}), ОТМ ({otm_c:.2f}) и Мат ({mat_c:.2f})"
            else:
                expected_c = round(ot_c + em_c + mat_c, 2)
                formula_desc = f"ОТ ({ot_c:.2f}), ЭМ ({em_c:.2f}) и Мат ({mat_c:.2f})"

            if abs(direct_c - expected_c) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-06-04",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета итоговой сметной стоимости по расценке в текущем уровне цен",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) текущие прямые затраты расценки "
                            f"({direct_c:.2f} руб.) не равны сумме {formula_desc}."
                        ),
                        expected=f"{expected_c:.2f} руб.",
                        actual=f"{direct_c:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


# ==============================================================================
# 5–6. Оплата труда машинистов (баз. / тек.)
# ==============================================================================
@register_rule(
    code="CALC-06-05",
    name="Проверка расчета оплаты труда машинистов в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_06_05_norm_otm_base(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = list()
    for lsr in package.get("ЛСР", list()):
        if str(lsr.get("method") or "").upper() == "РИМ":
            continue
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", list()):
            if not item.get("is_work", True):
                continue
            otm_b = _flt(item.get("otm_base"))
            machines = _internal_resources(item, "Machine")
            mach_entries = [m.get("machinist") for m in machines if isinstance(m.get("machinist"), dict)]
            if not mach_entries or otm_b == 0.0:
                continue

            expected_b = round(sum(_flt(mc.get("total_base")) for mc in mach_entries), 2)
            tol_b = max(RUB_TOLERANCE, round(0.05 * len(mach_entries), 2))
            if expected_b > 0 and abs(otm_b - expected_b) > tol_b:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-06-05",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета оплаты труда машинистов в базисном уровне цен",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) базисная оплата труда машинистов "
                            f"({otm_b:.2f} руб.) не совпадает с суммой по машинистам расценки ({expected_b:.2f} руб.)."
                        ),
                        expected=f"{expected_b:.2f} руб.",
                        actual=f"{otm_b:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues



@register_rule(
    code="CALC-06-06",
    name="Проверка расчета оплаты труда машинистов в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_06_06_norm_otm_current(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = list()
    for lsr in package.get("ЛСР", list()):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", list()):
            if not item.get("is_work", True):
                continue
            otm_c = _flt(item.get("otm_cur"))
            machines = _internal_resources(item, "Machine")
            mach_entries = [m.get("machinist") for m in machines if isinstance(m.get("machinist"), dict)]
            if not mach_entries or otm_c == 0.0:
                continue

            expected_c = round(sum(_flt(mc.get("total_cur")) for mc in mach_entries), 2)
            if expected_c != 0.0 and abs(otm_c - expected_c) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-06-06",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета оплаты труда машинистов в текущем уровне цен",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) текущая оплата труда машинистов "
                            f"({otm_c:.2f} руб.) не совпадает с суммой по машинистам расценки ({expected_c:.2f} руб.)."
                        ),
                        expected=f"{expected_c:.2f} руб.",
                        actual=f"{otm_c:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


# ==============================================================================
# 7–8. Оплата труда рабочих (баз. / тек.)
# ==============================================================================
def _item_bim_coef(item: dict, target: str) -> float:
    fc = item.get("final_coefs") or {}
    if isinstance(fc, dict):
        for k, v in fc.items():
            if str(k).strip().upper() == target:
                val = _flt(v)
                if val > 0:
                    return val
    return 1.0


@register_rule(
    code="CALC-06-07",
    name="Проверка расчета оплаты труда рабочих в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_06_07_norm_ot_base(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        is_rim = str(lsr.get("method") or "").upper() == "РИМ"
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue
            ot_b = _flt(item.get("ot_base"))
            if ot_b == 0.0:
                continue

            if not is_rim:
                unit_ot = _flt(item.get("unit_ot"))
                qty = _flt(item.get("qty"))
                if unit_ot == 0.0 or qty == 0.0:
                    continue
                expected_b = round(qty * unit_ot * _item_bim_coef(item, "ОТ"), 2)
            else:
                workers = [
                    r for r in item.get("resources", [])
                    if not r.get("is_unaccounted") and r.get("res_type") == "Worker"
                ]
                if not workers:
                    continue
                expected_b = round(sum(_flt(w.get("total_base")) for w in workers), 2)

            if abs(ot_b - expected_b) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-06-07",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета оплаты труда рабочих в базисном уровне цен",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) базисная оплата труда рабочих "
                            f"({ot_b:.2f} руб.) не сходится с расчетной ({expected_b:.2f} руб.)."
                        ),
                        expected=f"{expected_b:.2f} руб.",
                        actual=f"{ot_b:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-06-08",
    name="Проверка расчета оплаты труда рабочих в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_06_08_norm_ot_current(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = list()
    for lsr in package.get("ЛСР", list()):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", list()):
            if not item.get("is_work", True):
                continue
            ot_c = _flt(item.get("ot_cur"))
            workers = _internal_resources(item, "Worker")
            if not workers or ot_c == 0.0:
                continue

            expected_c = round(sum(_flt(w.get("total_cur")) for w in workers), 2)
            if expected_c != 0.0 and abs(ot_c - expected_c) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-06-08",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета оплаты труда рабочих в текущем уровне цен",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) текущая оплата труда рабочих "
                            f"({ot_c:.2f} руб.) не совпадает с суммой по рабочим расценки ({expected_c:.2f} руб.)."
                        ),
                        expected=f"{expected_c:.2f} руб.",
                        actual=f"{ot_c:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


# ==============================================================================
# 9–10. Фонд оплаты труда (ФОТ = ОТ + ОТМ + доплаты ОТМ) (баз. / тек.)
# ==============================================================================

@register_rule(
    code="CALC-06-09",
    name="Проверка расчета оплаты труда рабочих и машинистов (ФОТ) в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_06_09_norm_fot_base(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = list()
    for lsr in package.get("ЛСР", list()):
        if str(lsr.get("method") or "").upper() == "РИМ":
            continue
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", list()):
            if not item.get("is_work", True):
                continue
            fot_b = _flt(item.get("fot_base"))
            if fot_b == 0.0:
                continue
            expected_b = round(
                _flt(item.get("ot_base")) + _flt(item.get("otm_base")) + _surcharges_sum(item, "base"),
                2,
            )
            if abs(fot_b - expected_b) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-06-09",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета оплаты труда рабочих и машинистов (ФОТ) в базисном уровне цен",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) базисный ФОТ ({fot_b:.2f} руб.) "
                            f"не соответствует сумме ОТ, ОТМ и доплат к ОТМ ({expected_b:.2f} руб.)."
                        ),
                        expected=f"{expected_b:.2f} руб.",
                        actual=f"{fot_b:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-06-10",
    name="Проверка расчета оплаты труда рабочих и машинистов (ФОТ) в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_06_10_norm_fot_current(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = list()
    for lsr in package.get("ЛСР", list()):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", list()):
            if not item.get("is_work", True):
                continue
            fot_c = _flt(item.get("fot_cur"))
            if fot_c == 0.0:
                continue
            expected_c = round(
                _flt(item.get("ot_cur")) + _flt(item.get("otm_cur")) + _surcharges_sum(item, "cur"),
                2,
            )
            if abs(fot_c - expected_c) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-06-10",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета оплаты труда рабочих и машинистов (ФОТ) в текущем уровне цен",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) текущий ФОТ ({fot_c:.2f} руб.) "
                            f"не соответствует сумме ОТ, ОТМ и доплат к ОТМ ({expected_c:.2f} руб.)."
                        ),
                        expected=f"{expected_c:.2f} руб.",
                        actual=f"{fot_c:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


# ==============================================================================
# 11–12. Стоимость учтённых материалов расценки (баз. / тек.)
# ==============================================================================

@register_rule(
    code="CALC-06-11",
    name="Проверка расчета стоимости материалов в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_06_11_norm_mat_base(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        is_rim = str(lsr.get("method") or "").upper() == "РИМ"
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue
            mat_b = _flt(item.get("mat_base"))
            if mat_b == 0.0:
                continue

            if not is_rim:
                unit_mat = _flt(item.get("unit_mat"))
                qty = _flt(item.get("qty"))
                if unit_mat == 0.0 or qty == 0.0:
                    continue
                expected_b = round(qty * unit_mat * _item_bim_coef(item, "МАТ"), 2)
            else:
                mats = [
                    r for r in item.get("resources", [])
                    if not r.get("is_unaccounted") and r.get("res_type") == "Material"
                ]
                if not mats:
                    continue
                expected_b = round(sum(_flt(m.get("total_base")) for m in mats), 2)

            if abs(mat_b - expected_b) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-06-11",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета стоимости материалов в базисном уровне цен",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) базисная стоимость материалов расценки "
                            f"({mat_b:.2f} руб.) не сходится с расчетной ({expected_b:.2f} руб.)."
                        ),
                        expected=f"{expected_b:.2f} руб.",
                        actual=f"{mat_b:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-06-12",
    name="Проверка расчета стоимости материалов в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_06_12_norm_mat_current(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = list()
    for lsr in package.get("ЛСР", list()):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", list()):
            if not item.get("is_work", True):
                continue
            mat_c = _flt(item.get("mat_cur"))
            mats = _internal_resources(item, "Material")
            if not mats or mat_c == 0.0:
                continue

            expected_c = round(sum(_flt(m.get("total_cur")) for m in mats), 2)
            if expected_c != 0.0 and abs(mat_c - expected_c) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-06-12",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета стоимости материалов в текущем уровне цен",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) текущая стоимость учтённых материалов "
                            f"({mat_c:.2f} руб.) не совпадает с суммой по материалам расценки ({expected_c:.2f} руб.)."
                        ),
                        expected=f"{expected_c:.2f} руб.",
                        actual=f"{mat_c:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


# ==============================================================================
# 13–14. Стоимость эксплуатации машин расценки (баз. / тек.)
# ==============================================================================

@register_rule(
    code="CALC-06-13",
    name="Проверка расчета стоимости эксплуатации машин в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_06_13_norm_em_base(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        is_rim = str(lsr.get("method") or "").upper() == "РИМ"
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue
            em_b = _flt(item.get("em_base"))
            if em_b == 0.0:
                continue

            if not is_rim:
                unit_em = _flt(item.get("unit_em"))
                unit_otm = _flt(item.get("unit_otm"))
                qty = _flt(item.get("qty"))
                if unit_em == 0.0 or qty == 0.0:
                    continue
                c_em = _item_bim_coef(item, "ЭМ")
                c_otm = _item_bim_coef(item, "ОТМ")
                expected_b = round(qty * ((unit_em - unit_otm) * c_em + unit_otm * c_otm), 2)
            else:
                machines = [
                    r for r in item.get("resources", [])
                    if not r.get("is_unaccounted") and r.get("res_type") == "Machine"
                ]
                if not machines:
                    continue
                expected_b = round(sum(_flt(m.get("total_base")) for m in machines), 2)

            if abs(em_b - expected_b) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-06-13",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета стоимости эксплуатации машин в базисном уровне цен",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) базисная стоимость эксплуатации машин "
                            f"({em_b:.2f} руб.) не сходится с расчетной ({expected_b:.2f} руб.)."
                        ),
                        expected=f"{expected_b:.2f} руб.",
                        actual=f"{em_b:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-06-14",
    name="Проверка расчета стоимости эксплуатации машин в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_06_14_norm_em_current(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = list()
    for lsr in package.get("ЛСР", list()):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", list()):
            if not item.get("is_work", True):
                continue
            em_c = _flt(item.get("em_cur"))
            machines = _internal_resources(item, "Machine")
            if not machines or em_c == 0.0:
                continue

            expected_c = round(sum(_flt(m.get("total_cur")) for m in machines), 2)
            if expected_c != 0.0 and abs(em_c - expected_c) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-06-14",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета стоимости эксплуатации машин в текущем уровне цен",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) текущая стоимость эксплуатации машин "
                            f"({em_c:.2f} руб.) не совпадает с суммой по машинам расценки ({expected_c:.2f} руб.)."
                        ),
                        expected=f"{expected_c:.2f} руб.",
                        actual=f"{em_c:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues
