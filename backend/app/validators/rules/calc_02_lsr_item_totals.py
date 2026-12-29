import re
from typing import List, Optional, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 2. Математический и индексный аудит расчетов"
GROUP = "Баланс стоимости отдельных строк ЛСР, доплат ОТМ и ненормируемых ресурсов"

RUB_TOLERANCE = 0.02
AUX_PERCENT_DEFAULT = 2.0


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
    nr = item.get("nr") if isinstance(item.get("nr"), dict) else {}
    sp = item.get("sp") if isinstance(item.get("sp"), dict) else {}

    nr_base = _flt(nr.get("value_base") if nr else item.get("nr_base"))
    nr_cur = _flt(nr.get("value_cur") if nr else item.get("nr_cur"))
    sp_base = _flt(sp.get("value_base") if sp else item.get("sp_base"))
    sp_cur = _flt(sp.get("value_cur") if sp else item.get("sp_cur"))
    return nr_base, sp_base, nr_cur, sp_cur


def _refined_resources_totals(item: dict) -> Tuple[float, float]:
    """Суммирует стоимость ресурсов вне нормы (<Item><Resources>) и перевозку учтённых ресурсов по XSD 3.01."""
    extra_b = 0.0
    extra_c = 0.0
    for sub in item.get("resources") or []:
        if not isinstance(sub, dict):
            continue
        if sub.get("is_refined_override") or sub.get("is_unaccounted"):
            extra_b += _flt(sub.get("total_base")) + _flt(sub.get("transport_base"))
            extra_c += _flt(sub.get("total_cur")) + _flt(sub.get("transport_cur"))
        else:
            extra_b += _flt(sub.get("transport_base"))
            extra_c += _flt(sub.get("transport_cur"))
    return round(extra_b, 2), round(extra_c, 2)


@register_rule(
    code="CALC-02-02",
    name="Расчет вспомогательных ненормируемых ресурсов по п. 75 Методики № 421/пр (2% / 3%)",
    stage=STAGE,
    group=GROUP,
)
def calc_02_02_auxiliary_unnormalized_resources(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()
            name_low = _norm_text(item.get("name"))
            item_qty = _flt(item.get("qty")) or 1.0

            ot_cur = round(_flt(item.get("ot_cur")), 2)
            ot_base = round(_flt(item.get("ot_base")), 2)
            ot_raw = ot_cur if ot_cur > 0 else ot_base

            # По п. 75 Методики № 421/пр 2% / 3% считаются от оплаты труда рабочих (ОТ)
            # без учёта поправочных коэффициентов к ОТ/ЗТ (кроме демонтажных/ремонтных 571/пр).
            dismantle_coef = 1.0
            for cr in item.get("coef_rows") or []:
                if not isinstance(cr, dict):
                    continue
                reason_low = f"{cr.get('reason') or ''} {cr.get('name') or ''}".lower()
                is_dismantle = (
                    "демонтаж" in reason_low
                    or "разборк" in reason_low
                    or ("571/пр" in reason_low and "3.3" in reason_low)
                )
                if not is_dismantle:
                    continue

                # Ищем строго коэффициент к оплате труда рабочих ("ОТ") или общий ("ВСЕГО")
                vals = cr.get("values") or []
                picked = None
                for v in vals:
                    target = str(v.get("target") or "").strip().upper()
                    c_val = _flt(v.get("value"))
                    if c_val > 0 and target == "ОТ":
                        picked = c_val
                        break
                if picked is None:
                    for v in vals:
                        target = str(v.get("target") or "").strip().upper()
                        c_val = _flt(v.get("value"))
                        if c_val > 0 and target in ("", "ВСЕГО", "ЗТ"):
                            picked = c_val
                            break

                if picked is not None and picked < 1.0:
                    dismantle_coef *= picked


            worker_base_sum = 0.0
            for sub_r in item.get("resources") or []:
                if str(sub_r.get("res_type") or "") == "Worker" and not sub_r.get("is_unaccounted"):
                    r_cons = _flt(sub_r.get("qty_per_unit") or sub_r.get("norm_qty"))
                    r_price = _flt(sub_r.get("price_cur_unit") or sub_r.get("price_base_unit"))
                    if r_cons > 0 and r_price > 0 and item_qty > 0:
                        worker_base_sum += r_cons * item_qty * r_price

            if worker_base_sum > 0:
                ot_total = round(worker_base_sum * dismantle_coef, 2)
            else:
                ot_total = ot_raw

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
                                check_name="Расчет вспомогательных ненормируемых ресурсов по п. 75 Методики № 421/пр (2% / 3%)",
                                description=(
                                    f"В позиции {pos} ({code}) ЛСР ({lsr_num}) стоимость вспомогательных "
                                    f"ненормируемых ресурсов ({r_code}) не соответствует {pct:g}% от {base_label} ({base_val:.2f} руб.)."
                                ),
                                expected=f"{expected_val:.2f} руб.",
                                actual=f"{act_val:.2f} руб.",
                                severity="Ошибка",
                            )
                        )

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
                                check_name="Расчет вспомогательных ненормируемых ресурсов по п. 75 Методики № 421/пр (2% / 3%)",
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
    name="Арифметика доплат к оплате труда машинистов (БИМ)",
    stage=STAGE,
    group=GROUP,
)
def calc_02_03_machinist_surcharges(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет доплаты к оплате труда машинистов (только БИМ 3.01) по двухшаговой формуле ГГЭ."""
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        if str(lsr.get("method") or "").upper() == "РИМ":
            continue

        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()
            otm_base = _flt(item.get("otm_base"))
            otm_cur = _flt(item.get("otm_cur"))

            # Восстанавливаем индекс ОТМ позиции (например, 57.9)
            idx_otm = round(otm_cur / otm_base, 4) if (otm_base > 0 and otm_cur > 0) else 1.0

            # Проверяем по вложенным ресурсам доплаты (где есть total_base, coeff и total_cur)
            surch_resources = [
                r for r in (item.get("resources") or [])
                if isinstance(r, dict)
                and r.get("is_refined_override")
                and str(r.get("res_type") or "") == "Machine"
                and ("доплата" in str(r.get("name") or "").lower() or "машинист" in str(r.get("name") or "").lower())
            ]

            for sr in surch_resources:
                sc_name = str(sr.get("name") or "Доплата к ОТМ").strip()
                sr_base = _flt(sr.get("total_base"))
                sr_cur = _flt(sr.get("total_cur"))
                sr_idx = _flt(sr.get("index")) or idx_otm
                sr_coef = _flt(sr.get("coeff_price") or sr.get("coeff_val"))

                # Шаг 1: сверка базисной доплаты (в поз. 3, 33, 51, 70 otm_base уже включает коэф. расхода, а sr_coef = (K-1)*K_расх)
                fc = item.get("final_coefs") or {}
                item_otm_coef = _flt(fc.get("ОТМ")) if isinstance(fc, dict) else 1.0
                if item_otm_coef <= 0:
                    item_otm_coef = 1.0
                base_otm_clean = round(otm_base / item_otm_coef, 2) if item_otm_coef > 1.0 else otm_base

                if base_otm_clean > 0 and sr_coef > 0 and sr_base > 0:
                    exp_base = round(base_otm_clean * sr_coef, 2)
                    if abs(sr_base - exp_base) > RUB_TOLERANCE:
                        issues.append(
                            AuditIssue(
                                rule_code="CALC-02-03",
                                stage=STAGE,
                                group=GROUP,
                                filename=fn,
                                doc_type="ЛСР",
                                smeta_num=lsr_num,
                                position=pos,
                                check_name="Арифметика доплат к оплате труда машинистов (БИМ)",
                                description=(
                                    f"В позиции {pos} ({code}) ЛСР ({lsr_num}) базисная сумма доплаты «{sc_name}» "
                                    f"({sr_base:.2f} руб.) не соответствует расчету от базисной ОТМ ({base_otm_clean:.2f} × {sr_coef:g})."
                                ),
                                expected=f"{exp_base:.2f} руб.",
                                actual=f"{sr_base:.2f} руб.",
                                severity="Ошибка",
                            )
                        )

                # Шаг 2: сверка текущей доплаты = round(PriceTotalBase * Index, 2)
                if sr_base > 0 and sr_idx > 0 and sr_cur > 0:
                    exp_cur = round(sr_base * sr_idx, 2)
                    if abs(sr_cur - exp_cur) > RUB_TOLERANCE:
                        issues.append(
                            AuditIssue(
                                rule_code="CALC-02-03",
                                stage=STAGE,
                                group=GROUP,
                                filename=fn,
                                doc_type="ЛСР",
                                smeta_num=lsr_num,
                                position=pos,
                                check_name="Арифметика доплат к оплате труда машинистов (БИМ)",
                                description=(
                                    f"В позиции {pos} ({code}) ЛСР ({lsr_num}) текущая сумма доплаты «{sc_name}» "
                                    f"({sr_cur:.2f} руб.) не соответствует произведению базисной доплаты ({sr_base:.2f} руб.) на индекс ({sr_idx:g})."
                                ),
                                expected=f"{exp_cur:.2f} руб.",
                                actual=f"{sr_cur:.2f} руб.",
                                severity="Ошибка",
                            )
                        )
    return issues



@register_rule(
    code="CALC-02-04",
    name="Итоговый баланс строки расценки в базисном уровне цен (ПЗ + НР + СП)",
    stage=STAGE,
    group=GROUP,
)
def calc_02_04_norm_position_total_base(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет итог позиции в базисном уровне цен (только БИМ 3.01): ПЗ_баз + НР_баз + СП_баз + Ресурсы_вне_нормы + Amendments."""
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
            extra_base, _ = _refined_resources_totals(item)
            amendments = _flt(item.get("amendments"))

            if direct_base <= 0 or total_base <= 0:
                continue

            expected_total = round(direct_base + nr_base + sp_base + extra_base + amendments, 2)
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
                        check_name="Итоговый баланс строки расценки в базисном уровне цен (ПЗ + НР + СП)",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) итоговая базисная стоимость ({total_base:.2f} руб.) "
                            f"не равна сумме ПЗ ({direct_base:.2f}), НР ({nr_base:.2f}), СП ({sp_base:.2f}) и ресурсов вне нормы ({extra_base:.2f})."
                        ),
                        expected=f"{expected_total:.2f} руб.",
                        actual=f"{total_base:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-02-05",
    name="Итоговый баланс строки расценки в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_02_05_norm_position_total_current(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет итог позиции в текущем уровне цен (БИМ 3.01 и РИМ 3.01): ПЗ_тек + НР_тек + СП_тек + Ресурсы_вне_нормы + Amendments."""
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        is_rim = str(lsr.get("method") or "").upper() == "РИМ"
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue

            em_b = _flt(item.get("em_base"))
            mat_b = _flt(item.get("mat_base"))
            em_c = _flt(item.get("em_cur"))
            mat_c = _flt(item.get("mat_cur"))

            # В БИМ с индексами в итогах ЭМ и МР индексируются на уровне итогов раздела,
            # поэтому в <Cost><Totals><Current> позиции присутствуют только ОТ, НР, СП и ресурсы вне нормы.
            if not is_rim and ((em_b > 0 and em_c == 0.0) or (mat_b > 0 and mat_c == 0.0)):
                continue

            total_cur = _flt(item.get("total_cur"))
            direct_cur = _flt(item.get("direct_cur"))
            if direct_cur == 0.0:
                ot_c = _flt(item.get("ot_cur"))
                otm_c = _flt(item.get("otm_cur"))
                if ot_c > 0 or otm_c > 0 or em_c > 0 or mat_c > 0:
                    direct_cur = round(ot_c + otm_c + em_c + mat_c, 2)

            _, _, nr_cur, sp_cur = _extract_nr_sp(item)
            _, extra_cur = _refined_resources_totals(item)
            amendments = _flt(item.get("amendments"))

            if direct_cur <= 0 or total_cur <= 0:
                continue

            expected_total = round(direct_cur + nr_cur + sp_cur + extra_cur + amendments, 2)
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
                        check_name="Итоговый баланс строки расценки в текущем уровне цен",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) итоговая текущая стоимость ({total_cur:.2f} руб.) "
                            f"не равна сумме ПЗ ({direct_cur:.2f}), НР ({nr_cur:.2f}), СП ({sp_cur:.2f}) и ресурсов вне нормы ({extra_cur:.2f})."
                        ),
                        expected=f"{expected_total:.2f} руб.",
                        actual=f"{total_cur:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-02-06",
    name="Арифметика самостоятельной ресурсной строки в текущих ценах",
    stage=STAGE,
    group=GROUP,
)
def calc_02_06_resource_current_cost(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет расчет стоимости ресурсной позиции в текущем уровне цен (БИМ и РИМ 3.01)."""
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
                        check_name="Арифметика самостоятельной ресурсной строки в текущих ценах",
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
    name="Арифметика ресурсной строки ФРСН в базисных ценах (БИМ)",
    stage=STAGE,
    group=GROUP,
)
def calc_02_07_frsn_resource_base_cost_by_price(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет стоимость ресурса ФРСН в базисном уровне цен (только БИМ 3.01)."""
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
                        check_name="Арифметика ресурсной строки ФРСН в базисных ценах (БИМ)",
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
    name="Контроль общего расхода ресурса (Объем × Норма расхода × Коэф.)",
    stage=STAGE,
    group=GROUP,
)
def calc_02_08_frsn_resource_base_cost_by_consumption(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет связку ConsumptionTotal = QuantityTotal * Consumption * CoefQty для ресурсов ФРСН (только БИМ 3.01)."""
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
            coeff_qty = _flt(item.get("coeff_qty")) or 1.0
            price_base = _flt(item.get("price_base_unit"))
            total_base = _flt(item.get("total_base"))

            if work_qty <= 0 or qty_per_unit <= 0 or qty_total <= 0:
                continue
            if abs(qty_per_unit - qty_total) <= 1e-6:
                continue

            expected_qty = round(work_qty * qty_per_unit * coeff_qty, 6)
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
                        check_name="Контроль общего расхода ресурса (Объем × Норма расхода × Коэф.)",
                        description=(
                            f"В ресурсной позиции {pos} ({code}) ЛСР ({lsr_num}) общий расход ресурса ({qty_total:g}) "
                            f"не равен произведению объема работ ({work_qty:g}), нормы расхода ({qty_per_unit:g}) и коэффициента ({coeff_qty:g})."
                        ),
                        expected=f"Расход: {expected_qty:g}"
                        + (f" (стоимость {round(expected_qty * price_base, 2):.2f} руб.)" if price_base > 0 else ""),
                        actual=f"Расход: {qty_total:g}"
                        + (f" (стоимость {total_base:.2f} руб.)" if total_base > 0 else ""),
                        severity="Ошибка",
                    )
                )
    return issues
