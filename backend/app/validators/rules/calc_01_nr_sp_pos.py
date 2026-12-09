from typing import List, Optional, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 3. Проверка расчетов"
GROUP = "Проверка расчета НР и СП по позиции ЛСР"

RUB_TOLERANCE = 0.02


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _extract_nr_sp(item: dict) -> Tuple[Optional[dict], Optional[dict]]:
    nr = item.get("nr") if isinstance(item.get("nr"), dict) else None
    sp = item.get("sp") if isinstance(item.get("sp"), dict) else None

    if nr is None and any(k in item for k in ("nr_rate", "nr_base", "nr_cur")):
        nr = {
            "rate": item.get("nr_rate"),
            "value_base": item.get("nr_base"),
            "value_cur": item.get("nr_cur"),
        }

    if sp is None and any(k in item for k in ("sp_rate", "sp_base", "sp_cur")):
        sp = {
            "rate": item.get("sp_rate"),
            "value_base": item.get("sp_base"),
            "value_cur": item.get("sp_cur"),
        }

    return nr, sp


def _calc_expected_amount(fot: float, rate_percent: float) -> float:
    return round(fot * (rate_percent / 100.0), 2)


@register_rule(
    code="CALC-01-01",
    name="Проверка расчета величины накладных расходов в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_01_01_nr_base_amount(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Проверяет расчет накладных расходов в базисном уровне цен:
    НР_баз = (ОТ_баз + ОТМ_баз) * (Норматив_НР_% / 100).
    """
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue

            nr, _ = _extract_nr_sp(item)
            if not nr:
                continue

            rate = _flt(nr.get("rate"))
            actual_base = _flt(nr.get("value_base"))
            fot_base = _flt(item.get("ot_base")) + _flt(item.get("otm_base"))

            if rate <= 0 or (fot_base == 0.0 and actual_base == 0.0):
                continue

            expected_base = _calc_expected_amount(fot_base, rate)
            if abs(actual_base - expected_base) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-01-01",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета величины накладных расходов в базисном уровне цен",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) величина накладных расходов "
                            f"в базисном уровне цен ({actual_base:.2f} руб.) не соответствует произведению "
                            f"ФОТ ({fot_base:.2f} руб.) и норматива НР ({rate:g}%)."
                        ),
                        expected=f"{expected_base:.2f} руб.",
                        actual=f"{actual_base:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-01-02",
    name="Проверка расчета величины накладных расходов в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_01_02_nr_current_amount(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Проверяет расчет накладных расходов в текущем уровне цен:
    НР_тек = (ОТ_тек + ОТМ_тек) * (Норматив_НР_% / 100).
    """
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue

            nr, _ = _extract_nr_sp(item)
            if not nr:
                continue

            rate = _flt(nr.get("rate"))
            actual_cur = _flt(nr.get("value_cur"))
            fot_cur = _flt(item.get("ot_cur")) + _flt(item.get("otm_cur"))

            if rate <= 0 or (fot_cur == 0.0 and actual_cur == 0.0):
                continue

            expected_cur = _calc_expected_amount(fot_cur, rate)
            if abs(actual_cur - expected_cur) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-01-02",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета величины накладных расходов в текущем уровне цен",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) величина накладных расходов "
                            f"в текущем уровне цен ({actual_cur:.2f} руб.) не соответствует произведению "
                            f"текущего ФОТ ({fot_cur:.2f} руб.) и норматива НР ({rate:g}%)."
                        ),
                        expected=f"{expected_cur:.2f} руб.",
                        actual=f"{actual_cur:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-01-03",
    name="Проверка расчета величины накладных расходов и сметной прибыли от ОТМ",
    stage=STAGE,
    group=GROUP,
)
def calc_01_03_nr_sp_from_otm(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Проверяет учет оплаты труда машинистов (ОТМ) в базе начисления НР и СП
    согласно Методикам Минстроя № 812/пр и № 774/пр (ФОТ = ОТ + ОТМ).
    """
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue

            nr, sp = _extract_nr_sp(item)
            ot_base = _flt(item.get("ot_base"))
            otm_base = _flt(item.get("otm_base"))
            ot_cur = _flt(item.get("ot_cur"))
            otm_cur = _flt(item.get("otm_cur"))

            # Проверка актуальна только для позиций, где есть ненулевая оплата труда машинистов
            if otm_base <= 0 and otm_cur <= 0:
                continue

            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()

            # 1. Проверка НР от ОТМ (в текущем, либо при отсутствии — в базисном уровне цен)
            if nr:
                nr_rate = _flt(nr.get("rate"))
                if nr_rate > 0:
                    if otm_cur > 0 and _flt(nr.get("value_cur")) > 0:
                        act_nr = _flt(nr.get("value_cur"))
                        exp_nr_full = _calc_expected_amount(ot_cur + otm_cur, nr_rate)
                        exp_nr_no_otm = _calc_expected_amount(ot_cur, nr_rate)
                        if abs(act_nr - exp_nr_no_otm) <= RUB_TOLERANCE and abs(act_nr - exp_nr_full) > RUB_TOLERANCE:
                            issues.append(
                                AuditIssue(
                                    rule_code="CALC-01-03",
                                    stage=STAGE,
                                    group=GROUP,
                                    filename=fn,
                                    doc_type="ЛСР",
                                    smeta_num=lsr_num,
                                    position=pos,
                                    check_name="Проверка расчета величины накладных расходов и сметной прибыли от ОТМ",
                                    description=(
                                        f"В позиции {pos} ({code}) ЛСР ({lsr_num}) накладные расходы рассчитаны "
                                        f"только от оплаты труда рабочих ({ot_cur:.2f} руб.) без учета ОТМ ({otm_cur:.2f} руб.)."
                                    ),
                                    expected=f"НР с учетом ОТМ: {exp_nr_full:.2f} руб.",
                                    actual=f"НР без ОТМ: {act_nr:.2f} руб.",
                                    severity="Ошибка",
                                )
                            )
                    elif otm_base > 0 and _flt(nr.get("value_base")) > 0:
                        act_nr = _flt(nr.get("value_base"))
                        exp_nr_full = _calc_expected_amount(ot_base + otm_base, nr_rate)
                        exp_nr_no_otm = _calc_expected_amount(ot_base, nr_rate)
                        if abs(act_nr - exp_nr_no_otm) <= RUB_TOLERANCE and abs(act_nr - exp_nr_full) > RUB_TOLERANCE:
                            issues.append(
                                AuditIssue(
                                    rule_code="CALC-01-03",
                                    stage=STAGE,
                                    group=GROUP,
                                    filename=fn,
                                    doc_type="ЛСР",
                                    smeta_num=lsr_num,
                                    position=pos,
                                    check_name="Проверка расчета величины накладных расходов и сметной прибыли от ОТМ",
                                    description=(
                                        f"В позиции {pos} ({code}) ЛСР ({lsr_num}) базисные накладные расходы "
                                        f"рассчитаны без учета ОТМ ({otm_base:.2f} руб.)."
                                    ),
                                    expected=f"НР с учетом ОТМ: {exp_nr_full:.2f} руб.",
                                    actual=f"НР без ОТМ: {act_nr:.2f} руб.",
                                    severity="Ошибка",
                                )
                            )

            # 2. Проверка СП от ОТМ
            if sp:
                sp_rate = _flt(sp.get("rate"))
                if sp_rate > 0:
                    if otm_cur > 0 and _flt(sp.get("value_cur")) > 0:
                        act_sp = _flt(sp.get("value_cur"))
                        exp_sp_full = _calc_expected_amount(ot_cur + otm_cur, sp_rate)
                        exp_sp_no_otm = _calc_expected_amount(ot_cur, sp_rate)
                        if abs(act_sp - exp_sp_no_otm) <= RUB_TOLERANCE and abs(act_sp - exp_sp_full) > RUB_TOLERANCE:
                            issues.append(
                                AuditIssue(
                                    rule_code="CALC-01-03",
                                    stage=STAGE,
                                    group=GROUP,
                                    filename=fn,
                                    doc_type="ЛСР",
                                    smeta_num=lsr_num,
                                    position=pos,
                                    check_name="Проверка расчета величины накладных расходов и сметной прибыли от ОТМ",
                                    description=(
                                        f"В позиции {pos} ({code}) ЛСР ({lsr_num}) сметная прибыль рассчитана "
                                        f"только от оплаты труда рабочих ({ot_cur:.2f} руб.) без учета ОТМ ({otm_cur:.2f} руб.)."
                                    ),
                                    expected=f"СП с учетом ОТМ: {exp_sp_full:.2f} руб.",
                                    actual=f"СП без ОТМ: {act_sp:.2f} руб.",
                                    severity="Ошибка",
                                )
                            )
                    elif otm_base > 0 and _flt(sp.get("value_base")) > 0:
                        act_sp = _flt(sp.get("value_base"))
                        exp_sp_full = _calc_expected_amount(ot_base + otm_base, sp_rate)
                        exp_sp_no_otm = _calc_expected_amount(ot_base, sp_rate)
                        if abs(act_sp - exp_sp_no_otm) <= RUB_TOLERANCE and abs(act_sp - exp_sp_full) > RUB_TOLERANCE:
                            issues.append(
                                AuditIssue(
                                    rule_code="CALC-01-03",
                                    stage=STAGE,
                                    group=GROUP,
                                    filename=fn,
                                    doc_type="ЛСР",
                                    smeta_num=lsr_num,
                                    position=pos,
                                    check_name="Проверка расчета величины накладных расходов и сметной прибыли от ОТМ",
                                    description=(
                                        f"В позиции {pos} ({code}) ЛСР ({lsr_num}) базисная сметная прибыль "
                                        f"рассчитана без учета ОТМ ({otm_base:.2f} руб.)."
                                    ),
                                    expected=f"СП с учетом ОТМ: {exp_sp_full:.2f} руб.",
                                    actual=f"СП без ОТМ: {act_sp:.2f} руб.",
                                    severity="Ошибка",
                                )
                            )
    return issues


@register_rule(
    code="CALC-01-04",
    name="Проверка расчета величины сметной прибыли в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_01_04_sp_base_amount(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Проверяет расчет сметной прибыли в базисном уровне цен:
    СП_баз = (ОТ_баз + ОТМ_баз) * (Норматив_СП_% / 100).
    """
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue

            _, sp = _extract_nr_sp(item)
            if not sp:
                continue

            rate = _flt(sp.get("rate"))
            actual_base = _flt(sp.get("value_base"))
            fot_base = _flt(item.get("ot_base")) + _flt(item.get("otm_base"))

            if rate <= 0 or (fot_base == 0.0 and actual_base == 0.0):
                continue

            expected_base = _calc_expected_amount(fot_base, rate)
            if abs(actual_base - expected_base) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-01-04",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета величины сметной прибыли в базисном уровне цен",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) величина сметной прибыли "
                            f"в базисном уровне цен ({actual_base:.2f} руб.) не соответствует произведению "
                            f"ФОТ ({fot_base:.2f} руб.) и норматива СП ({rate:g}%)."
                        ),
                        expected=f"{expected_base:.2f} руб.",
                        actual=f"{actual_base:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-01-05",
    name="Проверка расчета величины сметной прибыли в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_01_05_sp_current_amount(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Проверяет расчет сметной прибыли в текущем уровне цен:
    СП_тек = (ОТ_тек + ОТМ_тек) * (Норматив_СП_% / 100).
    """
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue

            _, sp = _extract_nr_sp(item)
            if not sp:
                continue

            rate = _flt(sp.get("rate"))
            actual_cur = _flt(sp.get("value_cur"))
            fot_cur = _flt(item.get("ot_cur")) + _flt(item.get("otm_cur"))

            if rate <= 0 or (fot_cur == 0.0 and actual_cur == 0.0):
                continue

            expected_cur = _calc_expected_amount(fot_cur, rate)
            if abs(actual_cur - expected_cur) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-01-05",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета величины сметной прибыли в текущем уровне цен",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) величина сметной прибыли "
                            f"в текущем уровне цен ({actual_cur:.2f} руб.) не соответствует произведению "
                            f"текущего ФОТ ({fot_cur:.2f} руб.) и норматива СП ({rate:g}%)."
                        ),
                        expected=f"{expected_cur:.2f} руб.",
                        actual=f"{actual_cur:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues
