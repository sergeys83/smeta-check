import re
from typing import List, Optional, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 3. Проверка расчетов"
GROUP = "Проверка расчета итогового значения позиции ЛСР"

RUB_TOLERANCE = 0.02
AUX_PERCENT_DEFAULT = 2.0
CALCULATION_PREFIXES = ("КА_", "КА-", "КАЛЬК", "ИНД_", "ИНД-")


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _norm_text(s: Optional[str]) -> str:
    return re.sub(r"\s+", " ", str(s or "").lower().replace("\xa0", " ").replace("ё", "е")).strip()


def _extract_nr_sp(item: dict) -> Tuple[float, float, float, float]:
    """Возвращает (nr_base, sp_base, nr_cur, sp_cur) для позиции."""
    nr = item.get("nr") if isinstance(item.get("nr"), dict) else {}
    sp = item.get("sp") if isinstance(item.get("sp"), dict) else {}

    nr_base = _flt(nr.get("value_base") if nr else item.get("nr_base"))
    nr_cur = _flt(nr.get("value_cur") if nr else item.get("nr_cur"))
    sp_base = _flt(sp.get("value_base") if sp else item.get("sp_base"))
    sp_cur = _flt(sp.get("value_cur") if sp else item.get("sp_cur"))
    return nr_base, sp_base, nr_cur, sp_cur


@register_rule(
    code="CALC-02-01",
    name="Проверка признака позиции, принятой на основе калькуляции",
    stage=STAGE,
    group=GROUP,
)
def calc_02_01_calculation_position_flag(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Проверяет соответствие признака позиции, принятой на основе индивидуальной калькуляции
    (шифр КА_ / КАЛЬК / ИНД_ или явный тег калькуляции), и наличия файла/обоснования калькуляции.
    """
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()
            code_u = code.upper()
            name_low = _norm_text(item.get("name"))

            looks_like_calc = (
                code_u.startswith(CALCULATION_PREFIXES)
                or "калькуляц" in name_low
            )
            has_calc_flag = bool(item.get("is_calculation"))

            if looks_like_calc and not has_calc_flag and "is_calculation" in item:
                issues.append(
                    AuditIssue(
                        rule_code="CALC-02-01",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка признака позиции, принятой на основе калькуляции",
                        description=(
                            f"Позиция {pos} ({code}) в ЛСР ({lsr_num}) оформлена по шифру/наименованию "
                            f"индивидуальной калькуляции, но в структуре XML отсутствует признак калькуляции."
                        ),
                        expected="Установленный признак позиции на основе калькуляции",
                        actual="Признак калькуляции не установлен",
                        severity="Ошибка",
                    )
                )
            elif has_calc_flag and not code_u.startswith(CALCULATION_PREFIXES):
                issues.append(
                    AuditIssue(
                        rule_code="CALC-02-01",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка признака позиции, принятой на основе калькуляции",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) установлен признак калькуляции, "
                            f"но шифр позиции не соответствует формату калькуляции (КА_ / ИНД_)."
                        ),
                        expected="Шифр позиции с префиксом КА_ / ИНД_",
                        actual=code or "Шифр не указан",
                        severity="Замечание",
                    )
                )
    return issues


@register_rule(
    code="CALC-02-02",
    name="Проверка расчета величины вспомогательных ненормируемых ресурсов",
    stage=STAGE,
    group=GROUP,
)
def calc_02_02_auxiliary_unnormalized_resources(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Проверяет расчет стоимости вспомогательных ненормируемых материальных ресурсов
    по п. 75 Методики № 421/пр:
    - 421/пр_2020_п.75_пп.а -> 2% от оплаты труда рабочих (WorkersSalary / ОТ на весь объем);
    - 421/пр_2020_п.75_пп.б -> 3% от оплаты труда рабочих (WorkersSalary / ОТ на весь объем);
    - для прочих вспомогательных ресурсов — от указанной базы материалов.
    """
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()
            name_low = _norm_text(item.get("name"))
            item_qty = _flt(item.get("qty")) or 1.0

            # По п. 75 Методики № 421/пр база 2% / 3% — оплата труда рабочих по нормам ГЭСНм/ГЭСНмр
            # (без поправочных коэффициентов на условия производства работ)
            worker_base_sum = 0.0
            for sub_r in item.get("resources") or []:
                if str(sub_r.get("res_type") or "") == "Worker" and not sub_r.get("is_unaccounted"):
                    r_cons = _flt(sub_r.get("qty_per_unit") or sub_r.get("norm_qty"))
                    r_price = _flt(sub_r.get("price_cur_unit") or sub_r.get("price_base_unit"))
                    if r_cons > 0 and r_price > 0:
                        worker_base_sum += r_cons * item_qty * r_price

            if worker_base_sum > 0:
                ot_total = round(worker_base_sum, 2)
            else:
                ot_cur = round(_flt(item.get("ot_cur")), 2)
                ot_base = round(_flt(item.get("ot_base")), 2)
                ot_total = ot_cur if ot_cur > 0 else ot_base

            for res in item.get("resources") or []:
                r_name = _norm_text(res.get("name"))
                r_code = str(res.get("code") or "").strip()
                r_code_low = r_code.lower()

                is_p75_a = "п.75_пп.а" in r_code_low or "п.75.а" in r_code_low
                is_p75_b = "п.75_пп.б" in r_code_low or "п.75.б" in r_code_low
                is_aux = (
                    is_p75_a
                    or is_p75_b
                    or bool(res.get("is_auxiliary"))
                    or ("вспомогательн" in r_name and "ненормируем" in r_name)
                )
                if not is_aux:
                    continue

                act_val = _flt(res.get("total_cur") or res.get("total_base") or res.get("price_total"))
                if act_val <= 0:
                    continue

                if is_p75_a or is_p75_b:
                    pct = 2.0 if is_p75_a else 3.0
                    base_val = ot_total
                    base_label = "оплаты труда рабочих (ОТ)"
                else:
                    pct = _flt(res.get("aux_percent")) or AUX_PERCENT_DEFAULT
                    base_val = _flt(res.get("base_mat_total") or item.get("mat_cur") or item.get("mat_base"))
                    base_label = "базы материалов"

                if base_val > 0:
                    expected_val = round(base_val * (pct / 100.0), 2)
                    if abs(act_val - expected_val) > RUB_TOLERANCE:
                        issues.append(
                            AuditIssue(
                                rule_code="CALC-02-02",
                                stage=STAGE,
                                group=GROUP,
                                filename=fn,
                                doc_type="ЛСР",
                                smeta_num=lsr_num,
                                position=pos,
                                check_name="Проверка расчета величины вспомогательных ненормируемых ресурсов",
                                description=(
                                    f"В позиции {pos} ({code}) ЛСР ({lsr_num}) стоимость вспомогательных "
                                    f"ненормируемых ресурсов ({r_code}) не соответствует {pct:g}% от {base_label} ({base_val:.2f} руб.)."
                                ),
                                expected=f"{expected_val:.2f} руб.",
                                actual=f"{act_val:.2f} руб.",
                                severity="Ошибка",
                            )
                        )

            # Самостоятельная позиция вспомогательных ненормируемых ресурсов в ЛСР
            if not item.get("is_work", True) and "вспомогательн" in name_low and "ненормируем" in name_low:
                act_val = _flt(item.get("total_cur")) or _flt(item.get("total_base"))
                base_mat = _flt(item.get("base_mat_total"))
                pct = _flt(item.get("aux_percent")) or AUX_PERCENT_DEFAULT
                if base_mat > 0 and act_val > 0:
                    expected_val = round(base_mat * (pct / 100.0), 2)
                    if abs(act_val - expected_val) > RUB_TOLERANCE:
                        issues.append(
                            AuditIssue(
                                rule_code="CALC-02-02",
                                stage=STAGE,
                                group=GROUP,
                                filename=fn,
                                doc_type="ЛСР",
                                smeta_num=lsr_num,
                                position=pos,
                                check_name="Проверка расчета величины вспомогательных ненормируемых ресурсов",
                                description=(
                                    f"В позиции {pos} ({code}) ЛСР ({lsr_num}) величина вспомогательных "
                                    f"ненормируемых ресурсов не соответствует {pct:g}% от базы материалов ({base_mat:.2f} руб.)."
                                ),
                                expected=f"{expected_val:.2f} руб.",
                                actual=f"{act_val:.2f} руб.",
                                severity="Ошибка",
                            )
                        )
    return issues



@register_rule(
    code="CALC-02-03",
    name="Проверка расчета доплат к оплате труда машинистов",
    stage=STAGE,
    group=GROUP,
)
def calc_02_03_machinist_surcharges(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Проверяет расчет доплат/надбавок к оплате труда машинистов (поясные коэффициенты,
    работа в ночное время, вахтовый метод и т.п.) от затрат труда/ФОТ машинистов.
    """
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()
            surcharges = item.get("machinist_surcharges") or []

            for sc in surcharges:
                sc_name = str(sc.get("name") or "Доплата к ОТМ").strip()
                base_val = _flt(sc.get("base_amount") or item.get("otm_cur") or item.get("otm_base"))
                coeff = _flt(sc.get("coeff") or sc.get("rate"))
                act_val = _flt(sc.get("total"))

                if base_val > 0 and coeff > 0 and act_val > 0:
                    # Если коэффициент задан в процентах (> 5) или как множитель надбавки
                    expected = round(base_val * (coeff / 100.0), 2) if coeff > 5 else round(base_val * coeff, 2)
                    if abs(act_val - expected) > RUB_TOLERANCE:
                        issues.append(
                            AuditIssue(
                                rule_code="CALC-02-03",
                                stage=STAGE,
                                group=GROUP,
                                filename=fn,
                                doc_type="ЛСР",
                                smeta_num=lsr_num,
                                position=pos,
                                check_name="Проверка расчета доплат к оплате труда машинистов",
                                description=(
                                    f"В позиции {pos} ({code}) ЛСР ({lsr_num}) сумма доплаты «{sc_name}» "
                                    f"не соответствует расчету от ОТМ ({base_val:.2f} руб.)."
                                ),
                                expected=f"{expected:.2f} руб.",
                                actual=f"{act_val:.2f} руб.",
                                severity="Ошибка",
                            )
                        )
    return issues


@register_rule(
    code="CALC-02-04",
    name="Проверка расчета итогового значения сметной стоимости по позиции (расценка) в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_02_04_norm_position_total_base(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Первая из двух проверок итогового значения по позиции-расценке:
    проверяет итоговую сметную стоимость в базисном уровне цен:
    Итого_баз = ПЗ_баз + НР_баз + СП_баз.
    """
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        if str(lsr.get("method") or "").upper() == "РИМ":
            continue

        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn


        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue

            total_base = _flt(item.get("total_base"))
            direct_base = _flt(item.get("direct_base"))
            if direct_base == 0.0:
                ot_b = _flt(item.get("ot_base"))
                em_b = _flt(item.get("em_base"))
                mat_b = _flt(item.get("mat_base"))
                if ot_b > 0 or em_b > 0 or mat_b > 0:
                    direct_base = round(ot_b + em_b + mat_b, 2)

            nr_base, sp_base, _, _ = _extract_nr_sp(item)
            if direct_base <= 0 or total_base <= 0:
                continue

            expected_total = round(direct_base + nr_base + sp_base, 2)
            if abs(total_base - expected_total) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-02-04",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета итогового значения сметной стоимости по позиции (расценка)",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) итоговая базисная стоимость ({total_base:.2f} руб.) "
                            f"не равна сумме ПЗ ({direct_base:.2f}), НР ({nr_base:.2f}) и СП ({sp_base:.2f})."
                        ),
                        expected=f"{expected_total:.2f} руб.",
                        actual=f"{total_base:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-02-05",
    name="Проверка расчета итогового значения сметной стоимости по позиции (расценка) в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_02_05_norm_position_total_current(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Вторая из двух проверок итогового значения по позиции-расценке:
    проверяет итоговую сметную стоимость в текущем уровне цен:
    Итого_тек = ПЗ_тек + НР_тек + СП_тек.
    """
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        if str(lsr.get("method") or "").upper() == "РИМ":
            continue

        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue

            em_b = _flt(item.get("em_base"))
            mat_b = _flt(item.get("mat_base"))
            em_c = _flt(item.get("em_cur"))
            mat_c = _flt(item.get("mat_cur"))

            # В комбинированном БИМ машины и материалы индексируются в итогах раздела,
            # поэтому в <Cost><Totals><Current> позиции присутствуют только ОТ, НР и СП.
            if (em_b > 0 and em_c == 0.0) or (mat_b > 0 and mat_c == 0.0):
                continue

            total_cur = _flt(item.get("total_cur"))
            direct_cur = _flt(item.get("direct_cur"))
            if direct_cur == 0.0:
                ot_c = _flt(item.get("ot_cur"))
                if ot_c > 0 or em_c > 0 or mat_c > 0:
                    direct_cur = round(ot_c + em_c + mat_c, 2)

            _, _, nr_cur, sp_cur = _extract_nr_sp(item)
            if direct_cur <= 0 or total_cur <= 0:
                continue

            expected_total = round(direct_cur + nr_cur + sp_cur, 2)
            if abs(total_cur - expected_total) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-02-05",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета итогового значения сметной стоимости по позиции (расценка)",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) итоговая текущая стоимость ({total_cur:.2f} руб.) "
                            f"не равна сумме ПЗ ({direct_cur:.2f}), НР ({nr_cur:.2f}) и СП ({sp_cur:.2f})."
                        ),
                        expected=f"{expected_total:.2f} руб.",
                        actual=f"{total_cur:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues

@register_rule(
    code="CALC-02-06",
    name="Проверка расчета стоимости ресурса в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_02_06_resource_current_cost(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Проверяет расчет стоимости ресурсной позиции в текущем уровне цен (БИМ и РИМ 3.01):
    PriceTotalCur = ConsumptionTotal * PricePerUnitCur * Coefficients.Final(Стоимость).
    """
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if item.get("is_work", True):
                continue

            qty = _flt(item.get("qty"))
            price_cur = _flt(item.get("price_cur_unit"))
            total_cur = _flt(item.get("total_cur"))
            coeff = _flt(item.get("coeff_price") or item.get("coeff_val") or item.get("coeff_cur")) or 1.0

            if qty <= 0 or price_cur <= 0 or total_cur <= 0:
                continue

            expected_cur = round(qty * price_cur * coeff, 2)
            if abs(total_cur - expected_cur) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-02-06",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета стоимости ресурса в текущем уровне цен",
                        description=(
                            f"В ресурсной позиции {pos} ({code}) ЛСР ({lsr_num}) стоимость в текущем уровне цен "
                            f"({total_cur:.2f} руб.) не соответствует произведению расхода ({qty:g}), "
                            f"цены ({price_cur:.2f} руб.) и коэффициента ({coeff:g})."
                        ),
                        expected=f"{expected_cur:.2f} руб.",
                        actual=f"{total_cur:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-02-07",
    name="Проверка расчета стоимости ресурса ФРСН в базисном уровне цен (по цене и расходу)",
    stage=STAGE,
    group=GROUP,
)
def calc_02_07_frsn_resource_base_cost_by_price(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Проверяет стоимость ресурса ФРСН в базисном уровне цен (БИМ 3.01):
    PriceTotalBase = ConsumptionTotal * PricePerUnitBase * Coefficients.Final(Стоимость).
    """
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        if str(lsr.get("method") or "").upper() == "РИМ":
            continue

        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if item.get("is_work", True):
                continue

            code = str(item.get("code") or "").strip()
            if code.upper().startswith(("ТЦ_", "ТЦ-", "КА_", "ПРАЙС", "СЧЕТ", "КП")):
                continue

            qty = _flt(item.get("qty"))
            price_base = _flt(item.get("price_base_unit"))
            total_base = _flt(item.get("total_base"))
            coeff = _flt(item.get("coeff_price") or item.get("coeff_val") or item.get("coeff_base")) or 1.0

            if qty <= 0 or price_base <= 0 or total_base <= 0:
                continue

            expected_base = round(qty * price_base * coeff, 2)
            if abs(total_base - expected_base) > RUB_TOLERANCE:
                pos = str(item.get("num", ""))
                issues.append(
                    AuditIssue(
                        rule_code="CALC-02-07",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета стоимости ресурса ФРСН в базисном уровне цен",
                        description=(
                            f"В ресурсной позиции {pos} ({code}) ЛСР ({lsr_num}) базисная стоимость "
                            f"({total_base:.2f} руб.) не соответствует произведению расхода ({qty:g}), "
                            f"базисной цены ({price_base:.2f} руб.) и коэффициента ({coeff:g})."
                        ),
                        expected=f"{expected_base:.2f} руб.",
                        actual=f"{total_base:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues




@register_rule(
    code="CALC-02-08",
    name="Проверка расчета стоимости ресурса ФРСН в базисном уровне цен (по норме расхода и объему)",
    stage=STAGE,
    group=GROUP,
)
def calc_02_08_frsn_resource_base_cost_by_consumption(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Вторая из двух проверок стоимости ресурса ФРСН в базисном уровне цен:
    контролирует связку Расход_общий = Объем_работ * Расход_на_единицу и итоговую базисную стоимость.
    """
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        if str(lsr.get("method") or "").upper() == "РИМ":
            continue

        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if item.get("is_work", True):
                continue

            code = str(item.get("code") or "").strip()
            if code.upper().startswith(("ТЦ_", "ТЦ-", "КА_", "ПРАЙС", "СЧЕТ", "КП")):
                continue

            work_qty = _flt(item.get("work_qty"))
            qty_per_unit = _flt(item.get("qty_per_unit"))
            qty_total = _flt(item.get("qty"))
            price_base = _flt(item.get("price_base_unit"))
            total_base = _flt(item.get("total_base"))

            if work_qty <= 0 or qty_per_unit <= 0 or qty_total <= 0:
                continue

            expected_qty = round(work_qty * qty_per_unit, 6)
            if abs(qty_total - expected_qty) > max(1e-4, abs(expected_qty) * 1e-4):
                pos = str(item.get("num", ""))
                issues.append(
                    AuditIssue(
                        rule_code="CALC-02-08",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета стоимости ресурса ФРСН в базисном уровне цен",
                        description=(
                            f"В ресурсной позиции {pos} ({code}) ЛСР ({lsr_num}) общий расход ресурса ({qty_total:g}) "
                            f"не равен произведению объема работ ({work_qty:g}) и нормы расхода ({qty_per_unit:g})."
                        ),
                        expected=f"Расход: {expected_qty:g}"
                        + (f" (стоимость {round(expected_qty * price_base, 2):.2f} руб.)" if price_base > 0 else ""),
                        actual=f"Расход: {qty_total:g}"
                        + (f" (стоимость {total_base:.2f} руб.)" if total_base > 0 else ""),
                        severity="Ошибка",
                    )
                )
    return issues
