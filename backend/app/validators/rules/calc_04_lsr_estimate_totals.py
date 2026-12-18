import re
from typing import Dict, List, Tuple
from app.validators.engine import register_rule, AuditIssue
from app.validators.rules.calc_03_lsr_section_totals import _sum_section_items


STAGE = "Этап 3. Проверка расчетов"
GROUP = "Проверка расчетов итогов по смете"

RUB_TOLERANCE = 0.05
QTY_TOLERANCE = 0.01

IDLE_PNR_RE = re.compile(r"вхолост", re.IGNORECASE)
LOAD_PNR_RE = re.compile(r"под\s+нагрузк", re.IGNORECASE)


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _is_tc_code(code: str) -> bool:
    u = code.strip().upper()
    return u.startswith(("ТЦ_", "ТЦ-", "КА_", "ПРАЙС", "СЧЕТ", "КП"))


def _is_transport_item(item: dict) -> bool:
    code_u = str(item.get("code") or "").strip().upper()
    pref_u = str(item.get("prefix") or "").strip().upper()
    res_type = str(item.get("res_type") or "").strip()
    work_type = str(item.get("work_type") or "").strip().lower()
    return (
        res_type == "Transport"
        or work_type == "перевозка"
        or pref_u in ("ФССЦПГ", "ТССЦПГ")
        or code_u.startswith(("ФССЦПГ", "ТССЦПГ", "ПЕРЕВОЗ"))
    )


def _is_equipment_item(item: dict) -> bool:
    return (
        str(item.get("res_type") or "").strip() == "Equipment"
        or str(item.get("summary_type") or "").strip() == "Оборудование"
        or str(item.get("work_type") or "").strip() == "Оборудование"
    )


def _is_pnr_item(item: dict) -> bool:
    code_u = str(item.get("code") or "").strip().upper()
    wt = str(item.get("work_type") or "").strip().lower()
    return code_u.startswith(("ГЭСНП", "ФЕРП")) or "пусконалад" in wt or "пнр" in wt


def _sum_estimate_items(items: List[dict]) -> Dict[str, float]:
    """Суммирует показатели всех позиций сметы в базисном и текущем уровнях цен."""
    acc = {
        "idle_cur": 0.0,
        "load_cur": 0.0,
        "no_trans_base": 0.0,
        "no_trans_cur": 0.0,
        "mat_base": 0.0,
        "mat_cur": 0.0,
        "equip_base": 0.0,
        "equip_cur": 0.0,
        "other_base": 0.0,
        "other_cur": 0.0,
        "tc_mat_base": 0.0,
        "tc_mat_cur": 0.0,
        "tc_equip_base": 0.0,
        "tc_equip_cur": 0.0,
        "mach_base": 0.0,
        "mach_cur": 0.0,
        "otm_surcharge_base": 0.0,
        "otm_surcharge_cur": 0.0,
        "ztm": 0.0,
        "zt": 0.0,
        "nr_base": 0.0,
        "nr_cur": 0.0,
        "otm_base": 0.0,
        "otm_cur": 0.0,
        "ot_base": 0.0,
        "ot_cur": 0.0,
        "direct_base": 0.0,
        "direct_cur": 0.0,
        "sp_base": 0.0,
        "sp_cur": 0.0,
        "trans_base": 0.0,
        "trans_cur": 0.0,
        "fot_base": 0.0,
        "fot_cur": 0.0,
        "total_base": 0.0,
        "total_cur": 0.0,
    }

    for it in items:
        is_work = bool(it.get("is_work", True))
        code = str(it.get("code") or "").strip()
        name = str(it.get("name") or "").strip()
        sec_name = str(it.get("section_name") or "").strip()
        wt = str(it.get("work_type") or "").strip().lower()
        st = str(it.get("summary_type") or "").strip().lower()

        is_tc = _is_tc_code(code)
        is_trans = _is_transport_item(it)
        is_equip = _is_equipment_item(it)
        is_pnr = _is_pnr_item(it)
        res_type = str(it.get("res_type") or "").strip()

        t_base = _flt(it.get("total_base"))
        t_cur = _flt(it.get("total_cur"))

        nr_dict = it.get("nr") if isinstance(it.get("nr"), dict) else {}
        sp_dict = it.get("sp") if isinstance(it.get("sp"), dict) else {}
        nr_b = _flt(nr_dict.get("value_base") if nr_dict else it.get("nr_base"))
        nr_c = _flt(nr_dict.get("value_cur") if nr_dict else it.get("nr_cur"))
        sp_b = _flt(sp_dict.get("value_base") if sp_dict else it.get("sp_base"))
        sp_c = _flt(sp_dict.get("value_cur") if sp_dict else it.get("sp_cur"))

        ot_b = _flt(it.get("ot_base"))
        ot_c = _flt(it.get("ot_cur"))
        otm_b = _flt(it.get("otm_base"))
        otm_c = _flt(it.get("otm_cur"))

        acc["nr_base"] += nr_b
        acc["nr_cur"] += nr_c
        acc["sp_base"] += sp_b
        acc["sp_cur"] += sp_c
        acc["ot_base"] += ot_b
        acc["ot_cur"] += ot_c
        acc["otm_base"] += otm_b
        acc["otm_cur"] += otm_c
        acc["total_base"] += t_base
        acc["total_cur"] += t_cur
        acc["zt"] += _flt(it.get("zt_total") or it.get("zt"))
        acc["ztm"] += _flt(it.get("ztm_total") or it.get("ztm"))

        # ПНР вхолостую / под нагрузкой
        if is_pnr:
            full_text = f"{name} {sec_name}"
            if bool(it.get("is_idle")) or IDLE_PNR_RE.search(full_text):
                acc["idle_cur"] += t_cur
            elif bool(it.get("is_load")) or LOAD_PNR_RE.search(full_text):
                acc["load_cur"] += t_cur

        # Прочие затраты (ПНР, прочие работы, перевозка)
        # Прочие затраты (без самостоятельной перевозки)
        if not is_equip and not is_trans and (is_pnr or "проч" in wt or st in ("прочее", "прочие")):
            acc["other_base"] += t_base
            acc["other_cur"] += t_cur


        for sc in it.get("machinist_surcharges") or []:
            acc["otm_surcharge_base"] += _flt(sc.get("total_base"))
            acc["otm_surcharge_cur"] += _flt(sc.get("total_cur") or sc.get("total"))

        if is_work:
            mat_b = _flt(it.get("mat_base"))
            mat_c = _flt(it.get("mat_cur"))
            em_b = _flt(it.get("em_base"))
            em_c = _flt(it.get("em_cur"))
            dir_b = _flt(it.get("direct_base")) or (ot_b + em_b + mat_b)
            dir_c = _flt(it.get("direct_cur")) or (ot_c + em_c + mat_c)

            for sub_r in it.get("resources") or []:
                if not sub_r.get("is_refined_override"):
                    continue
                sub_mat_b = _flt(sub_r.get("total_base")) + _flt(sub_r.get("transport_base"))
                sub_mat_c = _flt(sub_r.get("total_cur")) + _flt(sub_r.get("transport_cur"))
                mat_b += sub_mat_b
                mat_c += sub_mat_c
                dir_b += sub_mat_b
                dir_c += sub_mat_c
                if _is_tc_code(str(sub_r.get("code") or "")):
                    acc["tc_mat_base"] += sub_mat_b
                    acc["tc_mat_cur"] += sub_mat_c


            acc["mat_base"] += mat_b
            acc["mat_cur"] += mat_c
            acc["mach_base"] += em_b
            acc["mach_cur"] += em_c
            acc["direct_base"] += dir_b
            acc["direct_cur"] += dir_c

        else:
            if is_trans:
                acc["trans_base"] += t_base
                acc["trans_cur"] += t_cur
                acc["direct_base"] += t_base
                acc["direct_cur"] += t_cur
            elif is_equip:
                acc["equip_base"] += t_base
                acc["equip_cur"] += t_cur
                if is_tc:
                    acc["tc_equip_base"] += t_base
                    acc["tc_equip_cur"] += t_cur
            elif res_type == "Machine":
                acc["mach_base"] += t_base
                acc["mach_cur"] += t_cur
                acc["direct_base"] += t_base
                acc["direct_cur"] += t_cur
            else:
                acc["mat_base"] += t_base
                acc["mat_cur"] += t_cur
                acc["direct_base"] += t_base
                acc["direct_cur"] += t_cur
                if is_tc:
                    acc["tc_mat_base"] += t_base
                    acc["tc_mat_cur"] += t_cur

    acc["no_trans_base"] = acc["total_base"] - acc["trans_base"]
    acc["no_trans_cur"] = acc["total_cur"] - acc["trans_cur"]
    acc["fot_base"] = acc["ot_base"] + acc["otm_base"] + acc["otm_surcharge_base"]
    acc["fot_cur"] = acc["ot_cur"] + acc["otm_cur"] + acc["otm_surcharge_cur"]
    return {k: round(v, 2) for k, v in acc.items()}


def _sum_lsr_with_sections(lsr: dict) -> Dict[str, float]:
    method = str(lsr.get("method") or "БИМ").upper()
    sections = lsr.get("sections")
    if isinstance(sections, list) and sections:
        total_acc: Dict[str, float] = {}
        for sec in sections:
            s_totals = sec.get("totals") if isinstance(sec.get("totals"), dict) else sec
            s_items = sec.get("items") or []
            if not s_items:
                continue
            s_map = _sum_section_items(s_items, s_totals, method=method)
            for k, v in s_map.items():
                total_acc[k] = round(total_acc.get(k, 0.0) + v, 2)
        if total_acc:
            flat_map = _sum_estimate_items(lsr.get("items") or [])
            for k, v in flat_map.items():
                total_acc.setdefault(k, v)
            total_acc["no_trans_base"] = round(total_acc.get("total_base", 0.0) - total_acc.get("trans_base", 0.0), 2)
            total_acc["no_trans_cur"] = round(total_acc.get("total_cur", 0.0) - total_acc.get("trans_cur", 0.0), 2)
            return total_acc
    return _sum_estimate_items(lsr.get("items") or [])


def _check_estimate_metric(
    package: dict,
    rule_code: str,
    check_name: str,
    cost_keys: Tuple[str, ...],
    calc_key: str,
    unit_label: str = "руб.",
    tol: float = RUB_TOLERANCE,
) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        items = lsr.get("items") or []
        if not items:
            continue

        method = str(lsr.get("method") or "БИМ").upper()
        if method == "РИМ" and calc_key.endswith("_base"):
            continue

        costs = lsr.get("costs") if isinstance(lsr.get("costs"), dict) else {}
        merged_totals = {**costs, **{k: v for k, v in lsr.items() if isinstance(v, (int, float))}}
        found_key = next((k for k in cost_keys if k in merged_totals and merged_totals[k] is not None), None)
        if found_key is None:
            continue

        actual_val = _flt(merged_totals[found_key])
        if calc_key.startswith("tc_") and actual_val == 0.0:
            continue
        
        calc_map = _sum_lsr_with_sections(lsr)
        expected_val = calc_map[calc_key]

        if rule_code in ("CALC-04-31", "CALC-04-32") and method != "РИМ":
            st_key = "standalone_trans_base" if rule_code == "CALC-04-31" else "standalone_trans_cur"
            missing_tr = calc_map.get(st_key, 0.0)
            if missing_tr > 0:
                fn = lsr.get("filename", "")
                lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn
                issues.append(
                    AuditIssue(
                        rule_code=rule_code,
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position="Итоги по смете",
                        check_name=check_name,
                        description=f"Не указана итоговая стоимость перевозки по смете ({lsr_num}).",
                        expected=f"{missing_tr:.2f} {unit_label}",
                        actual="-",
                        severity="Замечание",
                    )
                )
            continue

        if (actual_val == 0.0 and expected_val == 0.0) or (rule_code in ("CALC-04-03", "CALC-04-04") and actual_val == 0.0):
            continue


        if abs(actual_val - expected_val) > tol:
            fn = lsr.get("filename", "")
            lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

            if rule_code in ("CALC-04-31", "CALC-04-32") and method != "РИМ":
                st_key = "standalone_trans_base" if rule_code == "CALC-04-31" else "standalone_trans_cur"
                missing_tr = calc_map.get(st_key, 0.0)
                if missing_tr > 0:
                    issues.append(
                        AuditIssue(
                            rule_code=rule_code,
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position="Итоги по смете",
                            check_name=check_name,
                            description=f"Не указана итоговая стоимость перевозки по смете ({lsr_num}).",
                            expected=f"{missing_tr:.2f} {unit_label}",
                            actual="-",
                            severity="Замечание",
                        )
                    )
                continue

            issues.append(
                AuditIssue(
                    rule_code=rule_code,
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position="Итоги по смете",
                    check_name=check_name,
                    description=(
                        f"В ЛСР ({lsr_num}) итоговый показатель «{check_name}» "
                        f"({actual_val:.2f} {unit_label}) не совпадает с суммой по позициям сметы ({expected_val:.2f} {unit_label})."
                    ),
                    expected=f"{expected_val:.2f} {unit_label}",
                    actual=f"{actual_val:.2f} {unit_label}",
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(code="CALC-04-01", name="Некорректный расчет пусконаладочных работ вхолостую", stage=STAGE, group=GROUP)
def calc_04_01_idle_pnr(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-01", "Некорректный расчет пусконаладочных работ вхолостую", ("idle_total_rub", "idle_cur"), "idle_cur")


@register_rule(code="CALC-04-02", name="Некорректный расчет пусконаладочных работ под нагрузкой", stage=STAGE, group=GROUP)
def calc_04_02_load_pnr(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-02", "Некорректный расчет пусконаладочных работ под нагрузкой", ("load_total_rub", "load_cur"), "load_cur")


@register_rule(code="CALC-04-03", name="Проверка итогового значения стоимости без учета перевозки по смете в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_04_03_total_without_transport_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-03", "Проверка итогового значения стоимости без учета перевозки по смете в базисном уровне цен", ("total_without_transport_base_rub", "no_trans_base"), "no_trans_base")


@register_rule(code="CALC-04-04", name="Проверка итогового значения стоимости без учета перевозки по смете в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_04_04_total_without_transport_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-04", "Проверка итогового значения стоимости без учета перевозки по смете в текущем уровне цен", ("total_without_transport_rub", "no_trans_cur"), "no_trans_cur")


@register_rule(code="CALC-04-05", name="Проверка итоговой стоимости материалов по смете в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_04_05_est_mat_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-05", "Проверка итоговой стоимости материалов по смете в базисном уровне цен", ("mat_base_rub", "materials_base_rub"), "mat_base")


@register_rule(code="CALC-04-06", name="Проверка итоговой стоимости материалов по смете в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_04_06_est_mat_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-06", "Проверка итоговой стоимости материалов по смете в текущем уровне цен", ("mat_rub", "materials_rub"), "mat_cur")


@register_rule(code="CALC-04-07", name="Проверка итоговой стоимости оборудования по смете в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_04_07_est_equip_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-07", "Проверка итоговой стоимости оборудования по смете в базисном уровне цен", ("equipment_base_rub",), "equip_base")


@register_rule(code="CALC-04-08", name="Проверка итоговой стоимости оборудования по смете в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_04_08_est_equip_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-08", "Проверка итоговой стоимости оборудования по смете в текущем уровне цен", ("equipment_rub",), "equip_cur")


@register_rule(code="CALC-04-09", name="Проверка итоговой стоимости прочих затрат по смете в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_04_09_est_other_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-09", "Проверка итоговой стоимости прочих затрат по смете в базисном уровне цен", ("other_base_rub",), "other_base")


@register_rule(code="CALC-04-10", name="Проверка итоговой стоимости прочих затрат по смете в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_04_10_est_other_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-10", "Проверка итоговой стоимости прочих затрат по смете в текущем уровне цен", ("other_rub",), "other_cur")


@register_rule(code="CALC-04-11", name="Проверка итоговой стоимости ресурсов ТЦ (материалы) по смете в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_04_11_est_tc_mat_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-11", "Проверка итоговой стоимости ресурсов ТЦ (материалы) по смете в базисном уровне цен", ("tc_mat_base_rub",), "tc_mat_base")


@register_rule(code="CALC-04-12", name="Проверка итоговой стоимости ресурсов ТЦ (материалы) по смете в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_04_12_est_tc_mat_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-12", "Проверка итоговой стоимости ресурсов ТЦ (материалы) по смете в текущем уровне цен", ("tc_mat_rub",), "tc_mat_cur")


@register_rule(code="CALC-04-13", name="Проверка итоговой стоимости ресурсов ТЦ (оборудование) по смете в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_04_13_est_tc_equip_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-13", "Проверка итоговой стоимости ресурсов ТЦ (оборудование) по смете в базисном уровне цен", ("tc_equip_base_rub",), "tc_equip_base")


@register_rule(code="CALC-04-14", name="Проверка итоговой стоимости ресурсов ТЦ (оборудование) по смете в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_04_14_est_tc_equip_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-14", "Проверка итоговой стоимости ресурсов ТЦ (оборудование) по смете в текущем уровне цен", ("tc_equip_rub",), "tc_equip_cur")


@register_rule(code="CALC-04-15", name="Проверка итоговой стоимости эксплуатации машин по смете в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_04_15_est_mach_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-15", "Проверка итоговой стоимости эксплуатации машин по смете в базисном уровне цен", ("mach_base_rub", "machines_base_rub"), "mach_base")


@register_rule(code="CALC-04-16", name="Проверка итоговой стоимости эксплуатации машин по смете в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_04_16_est_mach_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-16", "Проверка итоговой стоимости эксплуатации машин по смете в текущем уровне цен", ("mach_rub", "machines_rub"), "mach_cur")


@register_rule(code="CALC-04-17", name="Проверка итоговых значений величины доплаты к оплате труда машинистов по смете в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_04_17_est_otm_surcharge_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-17", "Проверка итоговых значений величины доплаты к оплате труда машинистов по смете в базисном уровне цен", ("otm_surcharge_base_rub",), "otm_surcharge_base")


@register_rule(code="CALC-04-18", name="Проверка итоговых значений величины доплаты к оплате труда машинистов по смете в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_04_18_est_otm_surcharge_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-18", "Проверка итоговых значений величины доплаты к оплате труда машинистов по смете в текущем уровне цен", ("otm_surcharge_rub",), "otm_surcharge_cur")


@register_rule(code="CALC-04-19", name="Проверка итоговых значений величины затрат труда машинистов по смете", stage=STAGE, group=GROUP)
def calc_04_19_est_ztm(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-19", "Проверка итоговых значений величины затрат труда машинистов по смете", ("ztm_total", "ztm"), "ztm", unit_label="чел.-ч", tol=QTY_TOLERANCE)


@register_rule(code="CALC-04-20", name="Проверка итоговых значений величины затрат труда рабочих по смете", stage=STAGE, group=GROUP)
def calc_04_20_est_zt(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-20", "Проверка итоговых значений величины затрат труда рабочих по смете", ("zt_total", "zt"), "zt", unit_label="чел.-ч", tol=QTY_TOLERANCE)


@register_rule(code="CALC-04-21", name="Проверка итоговых значений величины накладных расходов по смете в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_04_21_est_nr_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-21", "Проверка итоговых значений величины накладных расходов по смете в базисном уровне цен", ("nr_base_rub", "overheads_base_rub"), "nr_base")


@register_rule(code="CALC-04-22", name="Проверка итоговых значений величины накладных расходов по смете в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_04_22_est_nr_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-22", "Проверка итоговых значений величины накладных расходов по смете в текущем уровне цен", ("nr_rub", "overheads_rub"), "nr_cur")


@register_rule(code="CALC-04-23", name="Проверка итоговых значений величины оплаты труда машинистов по смете в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_04_23_est_otm_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-23", "Проверка итоговых значений величины оплаты труда машинистов по смете в базисном уровне цен", ("otm_base_rub", "salary_mach_base_rub"), "otm_base")


@register_rule(code="CALC-04-24", name="Проверка итоговых значений величины оплаты труда машинистов по смете в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_04_24_est_otm_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-24", "Проверка итоговых значений величины оплаты труда машинистов по смете в текущем уровне цен", ("otm_rub", "salary_mach_rub"), "otm_cur")


@register_rule(code="CALC-04-25", name="Проверка итоговых значений величины оплаты труда рабочих по смете в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_04_25_est_ot_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-25", "Проверка итоговых значений величины оплаты труда рабочих по смете в базисном уровне цен", ("ot_base_rub", "salary_base_rub"), "ot_base")


@register_rule(code="CALC-04-26", name="Проверка итоговых значений величины оплаты труда рабочих по смете в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_04_26_est_ot_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-26", "Проверка итоговых значений величины оплаты труда рабочих по смете в текущем уровне цен", ("ot_rub", "salary_rub"), "ot_cur")


@register_rule(code="CALC-04-27", name="Проверка итоговых значений величины прямых затрат по смете в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_04_27_est_direct_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-27", "Проверка итоговых значений величины прямых затрат по смете в базисном уровне цен", ("direct_base_rub",), "direct_base")


@register_rule(code="CALC-04-28", name="Проверка итоговых значений величины прямых затрат по смете в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_04_28_est_direct_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-28", "Проверка итоговых значений величины прямых затрат по смете в текущем уровне цен", ("direct_rub",), "direct_cur")


@register_rule(code="CALC-04-29", name="Проверка итоговых значений величины сметной прибыли по смете в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_04_29_est_sp_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-29", "Проверка итоговых значений величины сметной прибыли по смете в базисном уровне цен", ("sp_base_rub", "profits_base_rub"), "sp_base")


@register_rule(code="CALC-04-30", name="Проверка итоговых значений величины сметной прибыли по смете в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_04_30_est_sp_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-30", "Проверка итоговых значений величины сметной прибыли по смете в текущем уровне цен", ("sp_rub", "profits_rub"), "sp_cur")


@register_rule(code="CALC-04-31", name="Проверка итоговых значений стоимости перевозки по смете в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_04_31_est_trans_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-31", "Проверка итоговых значений стоимости перевозки по смете в базисном уровне цен", ("trans_base_rub", "transport_base_rub"), "trans_base")


@register_rule(code="CALC-04-32", name="Проверка итоговых значений стоимости перевозки по смете в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_04_32_est_trans_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-32", "Проверка итоговых значений стоимости перевозки по смете в текущем уровне цен", ("trans_cur_rub", "transport_rub"), "trans_cur")


@register_rule(code="CALC-04-33", name="Проверка итоговых значений фонда оплаты труда по смете в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_04_33_est_fot_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-33", "Проверка итоговых значений фонда оплаты труда по смете в базисном уровне цен", ("fot_base_rub",), "fot_base")


@register_rule(code="CALC-04-34", name="Проверка итоговых значений фонда оплаты труда по смете в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_04_34_est_fot_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-34", "Проверка итоговых значений фонда оплаты труда по смете в текущем уровне цен", ("fot_rub",), "fot_cur")


@register_rule(code="CALC-04-35", name="Проверка общих итогов по смете в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_04_35_est_total_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-35", "Проверка общих итогов по смете в базисном уровне цен", ("total_base_rub",), "total_base")


@register_rule(code="CALC-04-36", name="Проверка общих итогов по смете в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_04_36_est_total_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_estimate_metric(package, "CALC-04-36", "Проверка общих итогов по смете в текущем уровне цен", ("total_rub",), "total_cur")
