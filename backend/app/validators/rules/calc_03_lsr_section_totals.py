from typing import Dict, List, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 3. Проверка расчетов"
GROUP = "Проверка расчетов итогов по разделу ЛСР"

RUB_TOLERANCE = 0.05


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


def _iter_sections_with_items(lsr: dict):
    """
    Возвращает кортежи (sec_num, sec_name, sec_totals_dict, sec_items_list).
    Поддерживает явный список lsr['sections'] или группировку позиций по section_num / section_name.
    """
    sections = lsr.get("sections")
    if isinstance(sections, list) and sections:
        for idx, sec in enumerate(sections, start=1):
            s_num = str(sec.get("num") or idx)
            s_name = str(sec.get("name") or f"Раздел {s_num}").strip()
            s_totals = sec.get("totals") if isinstance(sec.get("totals"), dict) else sec
            s_items = sec.get("items") or []
            yield s_num, s_name, s_totals, s_items
        return

    grouped: Dict[str, Tuple[str, dict, List[dict]]] = {}
    for item in lsr.get("items", []):
        s_num = str(item.get("section_num") or "").strip()
        s_name = str(item.get("section_name") or "").strip()
        if not s_num and not s_name:
            continue
        key = s_num or s_name
        if key not in grouped:
            sec_tot = item.get("section_totals") if isinstance(item.get("section_totals"), dict) else {}
            grouped[key] = (s_name or f"Раздел {s_num}", sec_tot, [])
        grouped[key][2].append(item)

    for s_num, (s_name, s_totals, s_items) in grouped.items():
        if s_totals:
            yield s_num, s_name, s_totals, s_items


def _sum_section_items(items: List[dict], sec_totals: dict | None = None, method: str = "БИМ") -> Dict[str, float]:
    sec_totals = sec_totals or {}
    is_rim = str(method or "").upper() == "РИМ"
    acc = {k: 0.0 for k in (
        "mat_base", "mat_cur", "equip_base", "equip_cur", "tc_mat_base", "tc_mat_cur",
        "tc_equip_base", "tc_equip_cur", "mach_base", "mach_cur", "otm_surcharge_base",
        "otm_surcharge_cur", "nr_base", "nr_cur", "otm_base", "otm_cur", "ot_base",
        "ot_cur", "direct_base", "direct_cur", "sp_base", "sp_cur", "trans_base",
        "trans_cur", "standalone_trans_base", "standalone_trans_cur", "fot_base",
        "fot_cur", "total_base", "total_cur", "building_cur", "mounting_cur",
        "equipment_cur", "other_cur"
    )}
    has_row_em_cur = has_row_mat_cur = False
    pure_mat_base = embedded_trans_cur = 0.0

    for it in items:
        is_work = bool(it.get("is_work", True))
        code = str(it.get("code") or "").strip()
        is_tc, is_trans, is_equip = _is_tc_code(code), _is_transport_item(it), _is_equipment_item(it)
        res_type = str(it.get("res_type") or "").strip()
        t_base, t_cur = _flt(it.get("total_base")), _flt(it.get("total_cur"))

        nr_d = it.get("nr") if isinstance(it.get("nr"), dict) else {}
        sp_d = it.get("sp") if isinstance(it.get("sp"), dict) else {}
        nr_b, nr_c = _flt(nr_d.get("value_base") if nr_d else it.get("nr_base")), _flt(nr_d.get("value_cur") if nr_d else it.get("nr_cur"))
        sp_b, sp_c = _flt(sp_d.get("value_base") if sp_d else it.get("sp_base")), _flt(sp_d.get("value_cur") if sp_d else it.get("sp_cur"))
        ot_b, ot_c = _flt(it.get("ot_base")), _flt(it.get("ot_cur"))
        otm_b, otm_c = _flt(it.get("otm_base")), _flt(it.get("otm_cur"))

        for k, v in (("nr_base", nr_b), ("nr_cur", nr_c), ("sp_base", sp_b), ("sp_cur", sp_c),
                     ("ot_base", ot_b), ("ot_cur", ot_c), ("otm_base", otm_b), ("otm_cur", otm_c),
                     ("total_base", t_base), ("total_cur", t_cur)):
            acc[k] += v

        for sc in it.get("machinist_surcharges") or []:
            acc["otm_surcharge_base"] += _flt(sc.get("total_base"))
            acc["otm_surcharge_cur"] += _flt(sc.get("total_cur") or sc.get("total"))

        if is_work:
            mat_b, mat_c = _flt(it.get("mat_base")), _flt(it.get("mat_cur"))
            em_b, em_c = _flt(it.get("em_base")), _flt(it.get("em_cur"))
            has_row_em_cur = has_row_em_cur or (em_c > 0)
            has_row_mat_cur = has_row_mat_cur or (mat_c > 0)
            dir_b = _flt(it.get("direct_base")) or (ot_b + em_b + mat_b)
            dir_c = _flt(it.get("direct_cur")) or (ot_c + em_c + mat_c)

            for sub_r in it.get("resources") or []:
                if not sub_r.get("is_refined_override"):
                    continue
                sub_tr_b, sub_tr_c = _flt(sub_r.get("transport_base")), _flt(sub_r.get("transport_cur"))
                sub_mat_b = _flt(sub_r.get("total_base")) + sub_tr_b
                sub_mat_c = _flt(sub_r.get("total_cur")) + sub_tr_c
                mat_b += sub_mat_b; mat_c += sub_mat_c; dir_b += sub_mat_b; dir_c += sub_mat_c
                embedded_trans_cur += sub_tr_c
                acc["trans_base"] += sub_tr_b; acc["trans_cur"] += sub_tr_c
                if _is_tc_code(str(sub_r.get("code") or "")):
                    acc["tc_mat_base"] += _flt(sub_r.get("total_base"))
                    acc["tc_mat_cur"] += _flt(sub_r.get("total_cur"))

            pure_mat_base += mat_b
            acc["mat_base"] += mat_b; acc["mat_cur"] += mat_c
            acc["mach_base"] += em_b; acc["mach_cur"] += em_c
            acc["direct_base"] += dir_b; acc["direct_cur"] += dir_c
        else:
            tr_b, tr_c = _flt(it.get("transport_base")), _flt(it.get("transport_cur"))
            if tr_b != 0.0 or tr_c != 0.0:
                embedded_trans_cur += tr_c
                acc["trans_base"] += tr_b; acc["trans_cur"] += tr_c
                acc["total_base"] += tr_b; acc["total_cur"] += tr_c

            if is_trans:
                acc["standalone_trans_base"] += t_base; acc["standalone_trans_cur"] += t_cur
                acc["trans_base"] += t_base; acc["trans_cur"] += t_cur
                acc["direct_base"] += t_base; acc["direct_cur"] += t_cur
                if is_rim:
                    acc["mat_cur"] += t_cur
            elif is_equip:
                acc["equip_base"] += t_base; acc["equip_cur"] += t_cur
                if is_tc:
                    acc["tc_equip_base"] += t_base; acc["tc_equip_cur"] += t_cur
            elif res_type == "Machine":
                has_row_em_cur = has_row_em_cur or (t_cur > 0)
                acc["mach_base"] += t_base; acc["mach_cur"] += t_cur
                acc["direct_base"] += t_base; acc["direct_cur"] += t_cur
            else:
                has_row_mat_cur = has_row_mat_cur or (t_cur > 0)
                pure_mat_base += t_base
                acc["mat_base"] += t_base + tr_b; acc["mat_cur"] += t_cur + tr_c
                acc["direct_base"] += t_base + tr_b; acc["direct_cur"] += t_cur + tr_c
                if is_tc:
                    acc["tc_mat_base"] += t_base; acc["tc_mat_cur"] += t_cur

        wt, st = str(it.get("work_type") or "").strip().lower(), str(it.get("summary_type") or "").strip().lower()
        row_cur_sum = t_cur + _flt(it.get("transport_cur"))
        if is_equip or st == "оборудование" or "оборудован" in wt:
            acc["equipment_cur"] += row_cur_sum
        elif "монтаж" in wt or st == "монтажные":
            acc["mounting_cur"] += row_cur_sum
        elif "пусконалад" in wt or "пнр" in wt or "проч" in wt or st in ("прочее", "прочие"):
            acc["other_cur"] += row_cur_sum
        else:
            acc["building_cur"] += row_cur_sum

    if not is_rim:
        mach_idx, mat_idx = _flt(sec_totals.get("mach_index")), _flt(sec_totals.get("mat_index"))
        if not has_row_em_cur and acc["mach_base"] > 0 and mach_idx > 0:
            acc["mach_cur"] = round(acc["mach_base"] * mach_idx, 2)
        if not has_row_mat_cur and pure_mat_base > 0 and mat_idx > 0:
            acc["mat_cur"] = round(round(pure_mat_base * mat_idx, 2) + embedded_trans_cur, 2)
        if (not has_row_em_cur and mach_idx > 0) or (not has_row_mat_cur and mat_idx > 0):
            acc["direct_cur"] = round(acc["ot_cur"] + acc["mach_cur"] + acc["mat_cur"] + acc["standalone_trans_cur"], 2)
            acc["total_cur"] = round(acc["direct_cur"] + acc["nr_cur"] + acc["sp_cur"] + acc["equip_cur"], 2)
            if acc["mounting_cur"] == 0.0 and acc["other_cur"] == 0.0 and acc["equipment_cur"] == 0.0:
                acc["building_cur"] = acc["total_cur"]

    acc["fot_base"] = acc["ot_base"] + acc["otm_base"] + acc["otm_surcharge_base"]
    acc["fot_cur"] = acc["ot_cur"] + acc["otm_cur"] + acc["otm_surcharge_cur"]
    return {k: round(v, 2) for k, v in acc.items()}



def _check_section_metric(
    package: dict,
    rule_code: str,
    check_name: str,
    total_keys: Tuple[str, ...],
    calc_key: str,
) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        method = str(lsr.get("method") or "БИМ").upper()
        if method == "РИМ" and calc_key.endswith("_base"):
            continue

        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for s_num, s_name, s_totals, s_items in _iter_sections_with_items(lsr):
            if not s_items or not isinstance(s_totals, dict):
                continue

            found_key = next((k for k in total_keys if k in s_totals and s_totals[k] is not None), None)
            if found_key is None:
                continue

            actual_val = _flt(s_totals[found_key])
            calc_map = _sum_section_items(s_items, s_totals, method=method)
            expected_val = calc_map[calc_key]

            if rule_code in ("CALC-03-23", "CALC-03-24") and method != "РИМ":
                st_key = "standalone_trans_base" if rule_code == "CALC-03-23" else "standalone_trans_cur"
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
                            position=f"Раздел {s_num}",
                            check_name=check_name,
                            description=f"Не указана стоимость перевозки в итогах по разделу ({s_num} {s_name[:60]}).",
                            expected=f"{missing_tr:.2f} руб.",
                            actual="-",
                            severity="Замечание",
                        )
                    )
                continue

            if actual_val == 0.0 and expected_val == 0.0:
                continue


            # В ГГЭ на уровне раздела в текущих ценах расхождение из-за строки перевозки не блокируется
            if rule_code == "CALC-03-02" and method != "РИМ" and calc_map.get("standalone_trans_cur", 0.0) > 0:
                if abs(actual_val - (expected_val + calc_map["standalone_trans_cur"])) <= RUB_TOLERANCE:
                    continue
            if calc_key.startswith("tc_") and actual_val == 0.0:
                continue

            if rule_code == "CALC-03-26" and method == "РИМ":
                smr_cur = round(calc_map["direct_cur"] + calc_map["nr_cur"] + calc_map["sp_cur"], 2)
                if abs(actual_val - smr_cur) <= RUB_TOLERANCE:
                    continue

            if abs(actual_val - expected_val) > RUB_TOLERANCE:
                if rule_code in ("CALC-03-23", "CALC-03-24") and method != "РИМ":
                    st_key = "standalone_trans_base" if rule_code == "CALC-03-23" else "standalone_trans_cur"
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
                                position=f"Раздел {s_num}",
                                check_name=check_name,
                                description=f"Не указана стоимость перевозки в итогах по разделу ({s_num} {s_name[:60]}).",
                                expected=f"{missing_tr:.2f} руб.",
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
                        position=f"Раздел {s_num}",
                        check_name=check_name,
                        description=(
                            f"В разделе {s_num} («{s_name[:60]}») ЛСР ({lsr_num}) показатель "
                            f"«{check_name}» ({actual_val:.2f} руб.) не совпадает с суммой по позициям раздела ({expected_val:.2f} руб.)."
                        ),
                        expected=f"{expected_val:.2f} руб.",
                        actual=f"{actual_val:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(code="CALC-03-01", name="Проверка итоговой стоимости материалов по разделу в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_03_01_sec_mat_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-01", "Проверка итоговой стоимости материалов по разделу в базисном уровне цен", ("mat_base", "materials_base"), "mat_base")


@register_rule(code="CALC-03-02", name="Проверка итоговой стоимости материалов по разделу в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_03_02_sec_mat_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-02", "Проверка итоговой стоимости материалов по разделу в текущем уровне цен", ("mat_cur", "materials_cur", "materials"), "mat_cur")


@register_rule(code="CALC-03-03", name="Проверка итоговой стоимости оборудования по разделу в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_03_03_sec_equip_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-03", "Проверка итоговой стоимости оборудования по разделу в базисном уровне цен", ("equip_base", "equipment_base"), "equip_base")


@register_rule(code="CALC-03-04", name="Проверка итоговой стоимости оборудования по разделу в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_03_04_sec_equip_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-04", "Проверка итоговой стоимости оборудования по разделу в текущем уровне цен", ("equip_cur", "equipment_cur", "equipment"), "equip_cur")


@register_rule(code="CALC-03-05", name="Проверка итоговой стоимости ресурсов ТЦ (материалы) по разделу в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_03_05_sec_tc_mat_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-05", "Проверка итоговой стоимости ресурсов ТЦ (материалы) по разделу в базисном уровне цен", ("tc_mat_base", "ka_mat_base"), "tc_mat_base")


@register_rule(code="CALC-03-06", name="Проверка итоговой стоимости ресурсов ТЦ (материалы) по разделу в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_03_06_sec_tc_mat_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-06", "Проверка итоговой стоимости ресурсов ТЦ (материалы) по разделу в текущем уровне цен", ("tc_mat_cur", "ka_mat_cur"), "tc_mat_cur")


@register_rule(code="CALC-03-07", name="Проверка итоговой стоимости ресурсов ТЦ (оборудование) по разделу в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_03_07_sec_tc_equip_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-07", "Проверка итоговой стоимости ресурсов ТЦ (оборудование) по разделу в базисном уровне цен", ("tc_equip_base", "ka_equip_base"), "tc_equip_base")


@register_rule(code="CALC-03-08", name="Проверка итоговой стоимости ресурсов ТЦ (оборудование) по разделу в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_03_08_sec_tc_equip_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-08", "Проверка итоговой стоимости ресурсов ТЦ (оборудование) по разделу в текущем уровне цен", ("tc_equip_cur", "ka_equip_cur"), "tc_equip_cur")


@register_rule(code="CALC-03-09", name="Проверка итоговой стоимости эксплуатации машин по разделу в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_03_09_sec_mach_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-09", "Проверка итоговой стоимости эксплуатации машин по разделу в базисном уровне цен", ("mach_base", "machines_base"), "mach_base")


@register_rule(code="CALC-03-10", name="Проверка итоговой стоимости эксплуатации машин по разделу в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_03_10_sec_mach_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-10", "Проверка итоговой стоимости эксплуатации машин по разделу в текущем уровне цен", ("mach_cur", "machines_cur", "machines"), "mach_cur")


@register_rule(code="CALC-03-11", name="Проверка итоговых значений величины доплаты к оплате труда машинистов по разделу в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_03_11_sec_otm_surcharge_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-11", "Проверка итоговых значений величины доплаты к оплате труда машинистов по разделу в базисном уровне цен", ("otm_surcharge_base", "salary_mach_add_base"), "otm_surcharge_base")


@register_rule(code="CALC-03-12", name="Проверка итоговых значений величины доплаты к оплате труда машинистов по разделу в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_03_12_sec_otm_surcharge_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-12", "Проверка итоговых значений величины доплаты к оплате труда машинистов по разделу в текущем уровне цен", ("otm_surcharge_cur", "salary_mach_add_cur"), "otm_surcharge_cur")


@register_rule(code="CALC-03-13", name="Проверка итоговых значений величины накладных расходов по разделу в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_03_13_sec_nr_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-13", "Проверка итоговых значений величины накладных расходов по разделу в базисном уровне цен", ("nr_base", "overheads_base"), "nr_base")


@register_rule(code="CALC-03-14", name="Проверка итоговых значений величины накладных расходов по разделу в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_03_14_sec_nr_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-14", "Проверка итоговых значений величины накладных расходов по разделу в текущем уровне цен", ("nr_cur", "overheads_cur", "overheads"), "nr_cur")


@register_rule(code="CALC-03-15", name="Проверка итоговых значений величины оплаты труда машинистов по разделу в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_03_15_sec_otm_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-15", "Проверка итоговых значений величины оплаты труда машинистов по разделу в базисном уровне цен", ("otm_base", "salary_mach_base"), "otm_base")


@register_rule(code="CALC-03-16", name="Проверка итоговых значений величины оплаты труда машинистов по разделу в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_03_16_sec_otm_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-16", "Проверка итоговых значений величины оплаты труда машинистов по разделу в текущем уровне цен", ("otm_cur", "salary_mach_cur", "salary_mach"), "otm_cur")


@register_rule(code="CALC-03-17", name="Проверка итоговых значений величины оплаты труда рабочих по разделу в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_03_17_sec_ot_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-17", "Проверка итоговых значений величины оплаты труда рабочих по разделу в базисном уровне цен", ("ot_base", "salary_base"), "ot_base")


@register_rule(code="CALC-03-18", name="Проверка итоговых значений величины оплаты труда рабочих по разделу в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_03_18_sec_ot_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-18", "Проверка итоговых значений величины оплаты труда рабочих по разделу в текущем уровне цен", ("ot_cur", "salary_cur", "salary"), "ot_cur")


@register_rule(code="CALC-03-19", name="Проверка итоговых значений величины прямых затрат по разделу в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_03_19_sec_direct_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-19", "Проверка итоговых значений величины прямых затрат по разделу в базисном уровне цен", ("direct_base",), "direct_base")


@register_rule(code="CALC-03-20", name="Проверка итоговых значений величины прямых затрат по разделу в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_03_20_sec_direct_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-20", "Проверка итоговых значений величины прямых затрат по разделу в текущем уровне цен", ("direct_cur", "direct"), "direct_cur")


@register_rule(code="CALC-03-21", name="Проверка итоговых значений величины сметной прибыли по разделу в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_03_21_sec_sp_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-21", "Проверка итоговых значений величины сметной прибыли по разделу в базисном уровне цен", ("sp_base", "profits_base"), "sp_base")


@register_rule(code="CALC-03-22", name="Проверка итоговых значений величины сметной прибыли по разделу в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_03_22_sec_sp_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-22", "Проверка итоговых значений величины сметной прибыли по разделу в текущем уровне цен", ("sp_cur", "profits_cur", "profits"), "sp_cur")


@register_rule(code="CALC-03-23", name="Проверка итоговых значений стоимости перевозки по разделу в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_03_23_sec_trans_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-23", "Проверка итоговых значений стоимости перевозки по разделу в базисном уровне цен", ("trans_base", "transport_base"), "trans_base")


@register_rule(code="CALC-03-24", name="Проверка итоговых значений стоимости перевозки по разделу в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_03_24_sec_trans_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-24", "Проверка итоговых значений стоимости перевозки по разделу в текущем уровне цен", ("trans_cur", "transport_cur", "transport"), "trans_cur")


@register_rule(code="CALC-03-25", name="Проверка итоговых значений фонда оплаты труда по разделу в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_03_25_sec_fot_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-25", "Проверка итоговых значений фонда оплаты труда по разделу в базисном уровне цен", ("fot_base",), "fot_base")


@register_rule(code="CALC-03-26", name="Проверка итоговых значений фонда оплаты труда по разделу в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_03_26_sec_fot_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-26", "Проверка итоговых значений фонда оплаты труда по разделу в текущем уровне цен", ("fot_cur", "fot"), "fot_cur")


@register_rule(code="CALC-03-27", name="Проверка общих итогов по разделу в базисном уровне цен", stage=STAGE, group=GROUP)
def calc_03_27_sec_total_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-27", "Проверка общих итогов по разделу в базисном уровне цен", ("total_base",), "total_base")


@register_rule(code="CALC-03-28", name="Проверка общих итогов по разделу в текущем уровне цен", stage=STAGE, group=GROUP)
def calc_03_28_sec_total_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_section_metric(package, "CALC-03-28", "Проверка общих итогов по разделу в текущем уровне цен", ("total_cur", "total"), "total_cur")


@register_rule(
    code="CALC-03-29",
    name="Проверка общих итогов по разделу по виду работ",
    stage=STAGE,
    group=GROUP,
)
def calc_03_29_sec_total_by_work_type(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Проверяет разбивку итогов раздела по видам работ (строительные, монтажные, оборудование, прочие)
    и равенство их суммы общему итогу раздела.
    """
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for s_num, s_name, s_totals, s_items in _iter_sections_with_items(lsr):
            if not s_items or not isinstance(s_totals, dict):
                continue

            wt_fields = (
                ("building_cur", ("building_cur", "building"), "строительные работы"),
                ("mounting_cur", ("mounting_cur", "mounting"), "монтажные работы"),
                ("equipment_cur", ("equipment_cur", "equipment"), "оборудование"),
                ("other_cur", ("other_cur", "other"), "прочие затраты"),
            )
            calc_map = _sum_section_items(s_items, s_totals, method=str(lsr.get("method") or "БИМ"))


            for calc_k, keys, label in wt_fields:
                fk = next((k for k in keys if k in s_totals and s_totals[k] is not None), None)
                if fk is None:
                    continue
                act_v = _flt(s_totals[fk])
                exp_v = calc_map[calc_k]
                if act_v == 0.0 and exp_v == 0.0:
                    continue
                if abs(act_v - exp_v) > RUB_TOLERANCE:
                    issues.append(
                        AuditIssue(
                            rule_code="CALC-03-29",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=f"Раздел {s_num}",
                            check_name="Проверка общих итогов по разделу по виду работ",
                            description=(
                                f"В разделе {s_num} («{s_name[:60]}») ЛСР ({lsr_num}) итог по виду работ "
                                f"«{label}» ({act_v:.2f} руб.) не совпадает с суммой по позициям ({exp_v:.2f} руб.)."
                            ),
                            expected=f"{exp_v:.2f} руб.",
                            actual=f"{act_v:.2f} руб.",
                            severity="Ошибка",
                        )
                    )
    return issues
