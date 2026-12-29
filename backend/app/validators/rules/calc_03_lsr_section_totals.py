from typing import Dict, List, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 2. Математический и индексный аудит расчетов"
GROUP = "Сводный баланс показателей по разделам локальной сметы"

RUB_TOLERANCE = 0.05


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _is_tc(code) -> bool:
    u = str(code or "").strip().upper()
    return u.startswith(("ТЦ_", "ТЦ-", "КА_", "ПРАЙС", "СЧЕТ", "КП"))


def _is_tr(item: dict) -> bool:
    res_type = str(item.get("res_type") or "").strip()
    if res_type == "Transport":
        return True
    if res_type in ("Material", "Equipment", "Machine", "Other"):
        return False
    code_u = str(item.get("code") or "").strip().upper()
    pref_u = str(item.get("prefix") or "").strip().upper()
    work_type = str(item.get("work_type") or "").strip().lower()
    return (
        work_type == "перевозка"
        or pref_u in ("ФССЦПГ", "ТССЦПГ")
        or code_u.startswith(("ФССЦПГ", "ТССЦПГ"))
    )



def _is_eq(item: dict) -> bool:
    return (
        str(item.get("res_type") or "").strip() == "Equipment"
        or str(item.get("summary_type") or "").strip() == "Оборудование"
        or str(item.get("work_type") or "").strip() == "Оборудование"
    )


def _bucket(item: dict) -> str:
    if _is_eq(item):
        return "equipment"
    wt = str(item.get("work_type") or "").strip().lower()
    st = str(item.get("summary_type") or "").strip().lower()
    if "монтаж" in wt or st == "монтажные":
        return "mounting"
    if "пусконалад" in wt or "пнр" in wt or "проч" in wt or st in ("прочее", "прочие"):
        return "other"
    return "building"


def _iter_sections(lsr: dict):
    secs = lsr.get("sections")
    if isinstance(secs, list) and secs:
        for idx, sec in enumerate(secs, start=1):
            if not isinstance(sec, dict):
                continue
            s_num = str(sec.get("num") or idx)
            s_name = str(sec.get("name") or f"Раздел {s_num}").strip()
            s_totals = sec.get("totals") if isinstance(sec.get("totals"), dict) else sec
            s_items = sec.get("items") or []
            yield s_num, s_name, s_totals, s_items
        return

    grouped: Dict[str, Tuple[str, dict, List[dict]]] = {}
    for item in lsr.get("items") or []:
        if not isinstance(item, dict):
            continue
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

def _sum_section_items(
    items: List[dict],
    sec_totals: dict | None = None,
    method: str = "БИМ",
) -> Dict[str, float]:
    sec_totals = sec_totals if isinstance(sec_totals, dict) else {}
    is_rim = str(method or "").upper() == "РИМ"

    keys = (
        "mat_base", "mat_cur", "equip_base", "equip_cur",
        "tc_mat_base", "tc_mat_cur", "tc_equip_base", "tc_equip_cur",
        "mach_base", "mach_cur", "otm_surcharge_base", "otm_surcharge_cur",
        "nr_base", "nr_cur", "otm_base", "otm_cur",
        "ot_base", "ot_cur", "direct_base", "direct_cur",
        "sp_base", "sp_cur", "trans_base", "trans_cur",
        "standalone_trans_base", "standalone_trans_cur",
        "fot_base", "fot_cur", "total_base", "total_cur",
        "building_cur", "mounting_cur", "equipment_cur", "other_cur",
    )
    acc: Dict[str, float] = {k: 0.0 for k in keys}
    wb: Dict[str, Dict[str, float]] = {
        b: {
            "ot_cur": 0.0, "mach_base": 0.0, "mat_base": 0.0,
            "equip_base": 0.0, "nr_cur": 0.0, "sp_cur": 0.0,
            "other_cur": 0.0, "trans_cur": 0.0,
        }
        for b in ("building", "mounting", "equipment", "other")
    }
    has_em_c = False
    pure_mat_b = 0.0
    emb_tr_c = 0.0

    for item in items or []:
        if not isinstance(item, dict):
            continue

        is_work = bool(item.get("is_work", True))
        is_tc = _is_tc(item.get("code"))
        is_tr = _is_tr(item)
        is_eq = _is_eq(item)
        res_type = str(item.get("res_type") or "")
        bucket = _bucket(item)

        total_b = _flt(item.get("total_base"))
        total_c = _flt(item.get("total_cur"))

        nr_dict = item.get("nr") if isinstance(item.get("nr"), dict) else {}
        sp_dict = item.get("sp") if isinstance(item.get("sp"), dict) else {}

        nr_b = _flt(nr_dict.get("value_base") if nr_dict else item.get("nr_base"))
        nr_c = _flt(nr_dict.get("value_cur") if nr_dict else item.get("nr_cur"))
        sp_b = _flt(sp_dict.get("value_base") if sp_dict else item.get("sp_base"))
        sp_c = _flt(sp_dict.get("value_cur") if sp_dict else item.get("sp_cur"))

        ot_b = _flt(item.get("ot_base"))
        ot_c = _flt(item.get("ot_cur"))
        otm_b = _flt(item.get("otm_base"))
        otm_c = _flt(item.get("otm_cur"))

        acc["nr_base"] += nr_b
        acc["nr_cur"] += nr_c
        acc["sp_base"] += sp_b
        acc["sp_cur"] += sp_c
        acc["ot_base"] += ot_b
        acc["ot_cur"] += ot_c
        acc["otm_base"] += otm_b
        acc["otm_cur"] += otm_c
        acc["total_base"] += total_b
        acc["total_cur"] += total_c

        wb[bucket]["ot_cur"] += ot_c
        wb[bucket]["nr_cur"] += nr_c
        wb[bucket]["sp_cur"] += sp_c

        for sc in item.get("machinist_surcharges") or []:
            if isinstance(sc, dict):
                acc["otm_surcharge_base"] += _flt(sc.get("total_base"))
                acc["otm_surcharge_cur"] += _flt(sc.get("total_cur") or sc.get("total"))

        if is_work:
            mat_b = _flt(item.get("mat_base"))
            mat_c = _flt(item.get("mat_cur"))
            em_b = _flt(item.get("em_base"))
            em_c = _flt(item.get("em_cur"))
            has_em_c = has_em_c or (em_c > 0)

            dir_b = _flt(item.get("direct_base")) or (ot_b + em_b + mat_b)
            dir_c = _flt(item.get("direct_cur")) or (ot_c + em_c + mat_c)

            for sub_res in item.get("resources") or []:
                if not isinstance(sub_res, dict):
                    continue
                if not is_rim and str(sub_res.get("res_type") or "") == "Machine":
                    continue

                sub_tr_b = _flt(sub_res.get("transport_base"))
                sub_tr_c = _flt(sub_res.get("transport_cur"))

                if sub_res.get("is_refined_override"):
                    sub_tot_b = _flt(sub_res.get("total_base"))
                    sub_tot_c = _flt(sub_res.get("total_cur"))
                    sub_mat_b = sub_tot_b + sub_tr_b
                    sub_mat_c = sub_tot_c + sub_tr_c

                    mat_b += sub_mat_b
                    mat_c += sub_mat_c
                    dir_b += sub_mat_b
                    dir_c += sub_mat_c
                    emb_tr_c += sub_tr_c
                    acc["trans_base"] += sub_tr_b
                    acc["trans_cur"] += sub_tr_c

                    if _is_tc(sub_res.get("code")):
                        acc["tc_mat_base"] += sub_tot_b
                        acc["tc_mat_cur"] += sub_tot_c
                elif sub_tr_b != 0.0 or sub_tr_c != 0.0:
                    if is_rim:
                        mat_b += sub_tr_b
                        dir_b += sub_tr_b
                    mat_c += sub_tr_c
                    dir_c += sub_tr_c
                    emb_tr_c += sub_tr_c
                    acc["trans_base"] += sub_tr_b
                    acc["trans_cur"] += sub_tr_c

            pure_mat_b += mat_b
            acc["mat_base"] += mat_b
            acc["mat_cur"] += mat_c
            acc["mach_base"] += em_b
            acc["mach_cur"] += em_c
            acc["direct_base"] += dir_b
            acc["direct_cur"] += dir_c

            wb[bucket]["mach_base"] += em_b
            wb[bucket]["mat_base"] += mat_b
        else:
            tr_b = _flt(item.get("transport_base"))
            tr_c = _flt(item.get("transport_cur"))
            if tr_b or tr_c:
                emb_tr_c += tr_c
                acc["trans_base"] += tr_b
                acc["trans_cur"] += tr_c
                acc["total_base"] += tr_b
                acc["total_cur"] += tr_c
                wb[bucket]["trans_cur"] += tr_c

            is_standalone_tr = is_tr and (
                is_rim or str(item.get("work_type") or "").strip().lower() == "перевозка"
            )
            if is_standalone_tr:
                acc["standalone_trans_base"] += total_b
                acc["standalone_trans_cur"] += total_c
                acc["trans_base"] += total_b
                acc["trans_cur"] += total_c
                acc["direct_base"] += total_b
                acc["direct_cur"] += total_c
                wb[bucket]["trans_cur"] += total_c
            elif is_tr and not is_rim:
                # Доставка материалов в составе строительных работ (например, автобетоносмеситель)
                acc["mat_base"] += total_b
                acc["mat_cur"] += total_c
                acc["direct_base"] += total_b
                acc["direct_cur"] += total_c
                emb_tr_c += total_c
            elif is_eq:
                ...

                acc["equip_base"] += total_b
                acc["equip_cur"] += total_c
                wb[bucket]["equip_base"] += total_b
                if is_tc:
                    acc["tc_equip_base"] += total_b
                    acc["tc_equip_cur"] += total_c
            elif res_type == "Machine":
                has_em_c = has_em_c or (total_c > 0)
                acc["mach_base"] += total_b
                acc["mach_cur"] += total_c
                acc["direct_base"] += total_b
                acc["direct_cur"] += total_c
                wb[bucket]["mach_base"] += total_b
            elif bucket == "other":
                acc["direct_base"] += total_b
                acc["direct_cur"] += total_c
                wb[bucket]["other_cur"] += total_c
            else:
                pure_mat_b += total_b
                acc["mat_base"] += total_b + tr_b
                acc["mat_cur"] += total_c + tr_c
                acc["direct_base"] += total_b + tr_b
                acc["direct_cur"] += total_c + tr_c
                wb[bucket]["mat_base"] += total_b
                if is_tc:
                    acc["tc_mat_base"] += total_b
                    acc["tc_mat_cur"] += total_c

        if is_rim:
            acc[f"{bucket}_cur"] += total_c + _flt(item.get("transport_cur"))

    if not is_rim:
        mach_idx = _flt(sec_totals.get("mach_index"))
        mat_idx = _flt(sec_totals.get("mat_index"))
        equip_idx = _flt(sec_totals.get("equip_index"))

        if not has_em_c and acc["mach_base"] > 0 and mach_idx > 0:
            acc["mach_cur"] = round(acc["mach_base"] * mach_idx + acc["otm_surcharge_cur"], 2)
        else:
            acc["mach_cur"] = round(acc["mach_cur"] + acc["otm_surcharge_cur"], 2)
        acc["mach_base"] = round(acc["mach_base"] + acc["otm_surcharge_base"], 2)

        if pure_mat_b > 0 and mat_idx > 0:
            acc["mat_cur"] = round(pure_mat_b * mat_idx + emb_tr_c, 2)
        if acc["equip_base"] > 0 and equip_idx > 0:
            acc["equip_cur"] = round(acc["equip_base"] * equip_idx, 2)

        if (not has_em_c and mach_idx > 0) or (pure_mat_b > 0 and mat_idx > 0) or (acc["equip_base"] > 0 and equip_idx > 0):
            acc["direct_cur"] = round(
                acc["ot_cur"] + acc["mach_cur"] + acc["mat_cur"],
                2,
            )
            acc["total_cur"] = round(
                acc["direct_cur"] + acc["nr_cur"] + acc["sp_cur"] + acc["equip_cur"] + acc["standalone_trans_cur"],
                2,
            )

        for b_name in ("building", "mounting", "other"):
            d = wb[b_name]
            m_part = round(d["mach_base"] * mach_idx, 2) if (not has_em_c and mach_idx > 0) else 0.0
            surch_part = acc["otm_surcharge_cur"] if b_name == "building" else 0.0
            mat_part = round(d["mat_base"] * mat_idx, 2) if (d["mat_base"] > 0 and mat_idx > 0) else 0.0
            emb_part = emb_tr_c if b_name == "building" else 0.0
            acc[f"{b_name}_cur"] = round(
                d["ot_cur"] + m_part + surch_part + mat_part + emb_part + d["nr_cur"] + d["sp_cur"] + d["other_cur"] + d["trans_cur"],
                2,
            )


        if acc["equip_cur"] > 0:
            acc["equipment_cur"] = acc["equip_cur"]
        else:
            eq_b = wb["equipment"]
            acc["equipment_cur"] = round(
                (eq_b["equip_base"] * equip_idx if equip_idx > 0 else 0.0) + eq_b["trans_cur"],
                2,
            )

    acc["fot_base"] = acc["ot_base"] + acc["otm_base"] + acc["otm_surcharge_base"]
    acc["fot_cur"] = acc["ot_cur"] + acc["otm_cur"] + acc["otm_surcharge_cur"]

    return {k: round(v, 2) for k, v in acc.items()}


def _check_sec(
    package: dict,
    rule_code: str,
    check_name: str,
    total_keys: Tuple[str, ...],
    calc_key: str,
) -> List[AuditIssue]:
    issues: List[AuditIssue] = list()

    for lsr in package.get("ЛСР") or list():
        if not isinstance(lsr, dict):
            continue

        method = str(lsr.get("method") or "БИМ").upper()
        if method == "РИМ" and calc_key.endswith("_base"):
            continue

        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for sec_num, sec_name, sec_totals, sec_items in _iter_sections(lsr):
            if not sec_items or not isinstance(sec_totals, dict):
                continue

            found_key = next((k for k in total_keys if sec_totals.get(k) is not None), None)
            if found_key is None:
                continue

            actual_val = _flt(sec_totals[found_key])
            calc_map = _sum_section_items(sec_items, sec_totals, method=method)
            expected_val = calc_map[calc_key]

            if rule_code in ("CALC-03-23", "CALC-03-24"):
                if method == "РИМ":
                    if actual_val == 0.0:
                        continue
                    expected_val = calc_map.get(
                        "standalone_trans_base" if rule_code == "CALC-03-23" else "standalone_trans_cur",
                        0.0,
                    )
                else:
                    missing_tr = calc_map.get(
                        "standalone_trans_base" if rule_code == "CALC-03-23" else "standalone_trans_cur",
                        0.0,
                    )
                    if actual_val == 0.0 and missing_tr > 0:
                        issues.append(
                            AuditIssue(
                                rule_code=rule_code,
                                stage=STAGE,
                                group=GROUP,
                                filename=lsr_fn,
                                doc_type="ЛСР",
                                smeta_num=lsr_num,
                                position=f"Раздел {sec_num}",
                                check_name=check_name,
                                description=(
                                    f"Не указана стоимость перевозки в итогах по разделу "
                                    f"({sec_num} {sec_name[:60]})."
                                ),
                                expected=f"{missing_tr:.2f} руб.",
                                actual="-",
                                severity="Замечание",
                            )
                        )
                        continue
                    expected_val = missing_tr
            if (
                rule_code == "CALC-03-20"
                and method != "РИМ"
                and calc_map.get("standalone_trans_cur", 0.0) > 0
                and abs(actual_val - (expected_val + calc_map["standalone_trans_cur"])) <= RUB_TOLERANCE
            ):
                continue

            if (actual_val == 0.0 and expected_val == 0.0) or (calc_key.startswith("tc_") and actual_val == 0.0):
                continue

            if (
                rule_code == "CALC-03-01"
                and method != "РИМ"
                and calc_map.get("standalone_trans_base", 0.0) > 0
                and abs(actual_val - (expected_val + calc_map["standalone_trans_base"])) <= RUB_TOLERANCE
            ):
                continue

            if (
                rule_code == "CALC-03-02"
                and method != "РИМ"
                and calc_map.get("standalone_trans_cur", 0.0) > 0
                and abs(actual_val - (expected_val + calc_map["standalone_trans_cur"])) <= RUB_TOLERANCE
            ):
                continue

            if (
                rule_code == "CALC-03-26"
                and method == "РИМ"
                and abs(actual_val - round(calc_map["direct_cur"] + calc_map["nr_cur"] + calc_map["sp_cur"], 2)) <= RUB_TOLERANCE
            ):
                continue

            if abs(actual_val - expected_val) > RUB_TOLERANCE:
                issues.append(
                    AuditIssue(
                        rule_code=rule_code,
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=f"Раздел {sec_num}",
                        check_name=check_name,
                        description=(
                            f"В разделе {sec_num} («{sec_name[:60]}») ЛСР ({lsr_num}) показатель "
                            f"«{check_name}» ({actual_val:.2f} руб.) не совпадает с суммой по позициям раздела "
                            f"({expected_val:.2f} руб.)."
                        ),
                        expected=f"{expected_val:.2f} руб.",
                        actual=f"{actual_val:.2f} руб.",
                        severity="Ошибка",
                    )
                )

    return issues


@register_rule(
    code="CALC-03-01",
    name="Проверка итоговой стоимости материалов по разделу в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_01_sec_mat_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-01",
        check_name="Проверка итоговой стоимости материалов по разделу в базисном уровне цен",
        total_keys=("mat_base", "materials_base"),
        calc_key="mat_base",
    )

@register_rule(
    code="CALC-03-02",
    name="Проверка итоговой стоимости материалов по разделу в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_02_sec_mat_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-02",
        check_name="Проверка итоговой стоимости материалов по разделу в текущем уровне цен",
        total_keys=("mat_cur", "materials_cur", "materials"),
        calc_key="mat_cur",
    )

@register_rule(
    code="CALC-03-03",
    name="Проверка итоговой стоимости оборудования по разделу в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_03_sec_equip_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-03",
        check_name="Проверка итоговой стоимости оборудования по разделу в базисном уровне цен",
        total_keys=("equip_base", "equipment_base"),
        calc_key="equip_base",
    )

@register_rule(
    code="CALC-03-04",
    name="Проверка итоговой стоимости оборудования по разделу в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_04_sec_equip_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-04",
        check_name="Проверка итоговой стоимости оборудования по разделу в текущем уровне цен",
        total_keys=("equip_cur", "equipment_cur", "equipment"),
        calc_key="equip_cur",
    )

@register_rule(
    code="CALC-03-05",
    name="Проверка итоговой стоимости ресурсов ТЦ (материалы) по разделу в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_05_sec_tc_mat_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-05",
        check_name="Проверка итоговой стоимости ресурсов ТЦ (материалы) по разделу в базисном уровне цен",
        total_keys=("tc_mat_base", "ka_mat_base"),
        calc_key="tc_mat_base",
    )

@register_rule(
    code="CALC-03-06",
    name="Проверка итоговой стоимости ресурсов ТЦ (материалы) по разделу в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_06_sec_tc_mat_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-06",
        check_name="Проверка итоговой стоимости ресурсов ТЦ (материалы) по разделу в текущем уровне цен",
        total_keys=("tc_mat_cur", "ka_mat_cur"),
        calc_key="tc_mat_cur",
    )

@register_rule(
    code="CALC-03-07",
    name="Проверка итоговой стоимости ресурсов ТЦ (оборудование) по разделу в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_07_sec_tc_equip_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-07",
        check_name="Проверка итоговой стоимости ресурсов ТЦ (оборудование) по разделу в базисном уровне цен",
        total_keys=("tc_equip_base", "ka_equip_base"),
        calc_key="tc_equip_base",
    )

@register_rule(
    code="CALC-03-08",
    name="Проверка итоговой стоимости ресурсов ТЦ (оборудование) по разделу в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_08_sec_tc_equip_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-08",
        check_name="Проверка итоговой стоимости ресурсов ТЦ (оборудование) по разделу в текущем уровне цен",
        total_keys=("tc_equip_cur", "ka_equip_cur"),
        calc_key="tc_equip_cur",
    )

@register_rule(
    code="CALC-03-09",
    name="Проверка итоговой стоимости эксплуатации машин по разделу в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_09_sec_mach_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-09",
        check_name="Проверка итоговой стоимости эксплуатации машин по разделу в базисном уровне цен",
        total_keys=("mach_base", "machines_base"),
        calc_key="mach_base",
    )

@register_rule(
    code="CALC-03-10",
    name="Проверка итоговой стоимости эксплуатации машин по разделу в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_10_sec_mach_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-10",
        check_name="Проверка итоговой стоимости эксплуатации машин по разделу в текущем уровне цен",
        total_keys=("mach_cur", "machines_cur", "machines"),
        calc_key="mach_cur",
    )

@register_rule(
    code="CALC-03-11",
    name="Проверка итоговых значений величины доплаты к оплате труда машинистов по разделу в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_11_sec_otm_surcharge_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-11",
        check_name="Проверка итоговых значений величины доплаты к оплате труда машинистов по разделу в базисном уровне цен",
        total_keys=("otm_surcharge_base", "salary_mach_add_base"),
        calc_key="otm_surcharge_base",
    )

@register_rule(
    code="CALC-03-12",
    name="Проверка итоговых значений величины доплаты к оплате труда машинистов по разделу в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_12_sec_otm_surcharge_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-12",
        check_name="Проверка итоговых значений величины доплаты к оплате труда машинистов по разделу в текущем уровне цен",
        total_keys=("otm_surcharge_cur", "salary_mach_add_cur"),
        calc_key="otm_surcharge_cur",
    )


@register_rule(
    code="CALC-03-13",
    name="Проверка итоговых значений величины накладных расходов по разделу в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_13_sec_nr_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-13",
        check_name="Проверка итоговых значений величины накладных расходов по разделу в базисном уровне цен",
        total_keys=("nr_base", "overheads_base"),
        calc_key="nr_base",
    )


@register_rule(
    code="CALC-03-14",
    name="Проверка итоговых значений величины накладных расходов по разделу в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_14_sec_nr_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-14",
        check_name="Проверка итоговых значений величины накладных расходов по разделу в текущем уровне цен",
        total_keys=("nr_cur", "overheads_cur", "overheads"),
        calc_key="nr_cur",
    )


@register_rule(
    code="CALC-03-15",
    name="Проверка итоговых значений величины оплаты труда машинистов по разделу в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_15_sec_otm_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-15",
        check_name="Проверка итоговых значений величины оплаты труда машинистов по разделу в базисном уровне цен",
        total_keys=("otm_base", "salary_mach_base"),
        calc_key="otm_base",
    )


@register_rule(
    code="CALC-03-16",
    name="Проверка итоговых значений величины оплаты труда машинистов по разделу в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_16_sec_otm_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-16",
        check_name="Проверка итоговых значений величины оплаты труда машинистов по разделу в текущем уровне цен",
        total_keys=("otm_cur", "salary_mach_cur", "salary_mach"),
        calc_key="otm_cur",
    )


@register_rule(
    code="CALC-03-17",
    name="Проверка итоговых значений величины оплаты труда рабочих по разделу в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_17_sec_ot_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-17",
        check_name="Проверка итоговых значений величины оплаты труда рабочих по разделу в базисном уровне цен",
        total_keys=("ot_base", "salary_base"),
        calc_key="ot_base",
    )


@register_rule(
    code="CALC-03-18",
    name="Проверка итоговых значений величины оплаты труда рабочих по разделу в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_18_sec_ot_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-18",
        check_name="Проверка итоговых значений величины оплаты труда рабочих по разделу в текущем уровне цен",
        total_keys=("ot_cur", "salary_cur", "salary"),
        calc_key="ot_cur",
    )


@register_rule(
    code="CALC-03-19",
    name="Проверка итоговых значений величины прямых затрат по разделу в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_19_sec_direct_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-19",
        check_name="Проверка итоговых значений величины прямых затрат по разделу в базисном уровне цен",
        total_keys=("direct_base",),
        calc_key="direct_base",
    )


@register_rule(
    code="CALC-03-20",
    name="Проверка итоговых значений величины прямых затрат по разделу в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_20_sec_direct_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-20",
        check_name="Проверка итоговых значений величины прямых затрат по разделу в текущем уровне цен",
        total_keys=("direct_cur", "direct"),
        calc_key="direct_cur",
    )


@register_rule(
    code="CALC-03-21",
    name="Проверка итоговых значений величины сметной прибыли по разделу в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_21_sec_sp_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-21",
        check_name="Проверка итоговых значений величины сметной прибыли по разделу в базисном уровне цен",
        total_keys=("sp_base", "profits_base"),
        calc_key="sp_base",
    )


@register_rule(
    code="CALC-03-22",
    name="Проверка итоговых значений величины сметной прибыли по разделу в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_22_sec_sp_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-22",
        check_name="Проверка итоговых значений величины сметной прибыли по разделу в текущем уровне цен",
        total_keys=("sp_cur", "profits_cur", "profits"),
        calc_key="sp_cur",
    )


@register_rule(
    code="CALC-03-23",
    name="Проверка итоговых значений стоимости перевозки по разделу в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_23_sec_trans_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-23",
        check_name="Проверка итоговых значений стоимости перевозки по разделу в базисном уровне цен",
        total_keys=("trans_base", "transport_base"),
        calc_key="trans_base",
    )


@register_rule(
    code="CALC-03-24",
    name="Проверка итоговых значений стоимости перевозки по разделу в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_24_sec_trans_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-24",
        check_name="Проверка итоговых значений стоимости перевозки по разделу в текущем уровне цен",
        total_keys=("trans_cur", "transport_cur", "transport"),
        calc_key="trans_cur",
    )


@register_rule(
    code="CALC-03-25",
    name="Проверка итоговых значений фонда оплаты труда по разделу в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_25_sec_fot_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-25",
        check_name="Проверка итоговых значений фонда оплаты труда по разделу в базисном уровне цен",
        total_keys=("fot_base",),
        calc_key="fot_base",
    )


@register_rule(
    code="CALC-03-26",
    name="Проверка итоговых значений фонда оплаты труда по разделу в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_26_sec_fot_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-26",
        check_name="Проверка итоговых значений фонда оплаты труда по разделу в текущем уровне цен",
        total_keys=("fot_cur", "fot"),
        calc_key="fot_cur",
    )


@register_rule(
    code="CALC-03-27",
    name="Проверка общих итогов по разделу в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_27_sec_total_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-27",
        check_name="Проверка общих итогов по разделу в базисном уровне цен",
        total_keys=("total_base",),
        calc_key="total_base",
    )


@register_rule(
    code="CALC-03-28",
    name="Проверка общих итогов по разделу в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_03_28_sec_total_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_sec(
        package,
        rule_code="CALC-03-28",
        check_name="Проверка общих итогов по разделу в текущем уровне цен",
        total_keys=("total_cur", "total"),
        calc_key="total_cur",
    )


@register_rule(
    code="CALC-03-29",
    name="Проверка общих итогов по разделу по виду работ",
    stage=STAGE,
    group=GROUP,
)
def calc_03_29_sec_total_by_work_type(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = list()

    for lsr in package.get("ЛСР") or list():
        if not isinstance(lsr, dict):
            continue

        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        method = str(lsr.get("method") or "БИМ").upper()

        for sec_num, sec_name, sec_totals, sec_items in _iter_sections(lsr):
            if not sec_items or not isinstance(sec_totals, dict):
                continue

            calc_map = _sum_section_items(sec_items, sec_totals, method=method)
            work_buckets = (
                ("building_cur", ("building_cur", "building"), "строительные работы"),
                ("mounting_cur", ("mounting_cur", "mounting"), "монтажные работы"),
                ("equipment_cur", ("equipment_cur", "equipment"), "оборудование"),
                ("other_cur", ("other_cur", "other"), "прочие затраты"),
            )

            for calc_key, keys, label in work_buckets:
                found_key = next((k for k in keys if sec_totals.get(k) is not None), None)
                if found_key is None:
                    continue

                actual_val = _flt(sec_totals[found_key])
                expected_val = calc_map[calc_key]

                if (actual_val != 0.0 or expected_val != 0.0) and abs(actual_val - expected_val) > RUB_TOLERANCE:
                    issues.append(
                        AuditIssue(
                            rule_code="CALC-03-29",
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=f"Раздел {sec_num}",
                            check_name="Проверка общих итогов по разделу по виду работ",
                            description=(
                                f"В разделе {sec_num} («{sec_name[:60]}») ЛСР ({lsr_num}) итог по виду работ "
                                f"«{label}» ({actual_val:.2f} руб.) не совпадает с суммой по позициям "
                                f"({expected_val:.2f} руб.)."
                            ),
                            expected=f"{expected_val:.2f} руб.",
                            actual=f"{actual_val:.2f} руб.",
                            severity="Ошибка",
                        )
                    )

    return issues