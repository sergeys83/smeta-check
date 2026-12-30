import re
from typing import Dict, List, Tuple
from app.validators.engine import register_rule, AuditIssue
from app.validators.rules.calc_03_lsr_section_totals import (
    _flt,
    _is_tc,
    _is_tr,
    _is_eq,
)

STAGE = "Этап 2. Математический и индексный аудит расчетов"
GROUP = "Сводный баланс итоговых показателей по локальной смете в целом"

RUB_TOLERANCE = 0.05
QTY_TOLERANCE = 0.01

_IDLE_RE = re.compile(r"вхолост", re.IGNORECASE)
_LOAD_RE = re.compile(r"под\s+нагрузк", re.IGNORECASE)


def _is_pnr(item: dict) -> bool:
    code = str(item.get("code") or "").strip().upper()
    work_type = str(item.get("work_type") or "").lower()
    return code.startswith(("ГЭСНП", "ФЕРП")) or "пусконалад" in work_type or "пнр" in work_type


def _resolve_indices(lsr: dict) -> Tuple[float, float, float]:
    costs = lsr.get("costs") if isinstance(lsr.get("costs"), dict) else {}
    mach_idx = _flt(costs.get("mach_index") or lsr.get("mach_index"))
    mat_idx = _flt(costs.get("mat_index") or lsr.get("mat_index"))
    equip_idx = _flt(costs.get("equip_index") or lsr.get("equip_index"))

    for section in lsr.get("sections") or []:
        if not isinstance(section, dict):
            continue
        sec_totals = section.get("totals") if isinstance(section.get("totals"), dict) else section
        if mach_idx == 0.0:
            mach_idx = _flt(sec_totals.get("mach_index"))
        if mat_idx == 0.0:
            mat_idx = _flt(sec_totals.get("mat_index"))
        if equip_idx == 0.0:
            equip_idx = _flt(sec_totals.get("equip_index"))

    return mach_idx, mat_idx, equip_idx

def _sum_lsr_with_sections(lsr: dict) -> Dict[str, float]:
    is_rim = str(lsr.get("method") or "БИМ").upper() == "РИМ"
    keys = (
        "idle_cur", "load_cur", "no_trans_base", "no_trans_cur",
        "mat_base", "mat_cur", "equip_base", "equip_cur",
        "other_base", "other_cur", "tc_mat_base", "tc_mat_cur",
        "tc_equip_base", "tc_equip_cur", "mach_base", "mach_cur",
        "otm_surcharge_base", "otm_surcharge_cur", "ztm", "zt",
        "nr_base", "nr_cur", "otm_base", "otm_cur",
        "ot_base", "ot_cur", "direct_base", "direct_cur",
        "sp_base", "sp_cur", "trans_base", "trans_cur",
        "standalone_trans_base", "standalone_trans_cur",
        "fot_base", "fot_cur", "total_base", "total_cur",
    )
    acc: Dict[str, float] = {k: 0.0 for k in keys}
    has_em_c = False
    pure_mat_b = 0.0
    emb_tr_c = 0.0

    for item in lsr.get("items") or []:
        if not isinstance(item, dict):
            continue

        is_work = bool(item.get("is_work", True))
        is_tc = _is_tc(item.get("code"))
        is_tr = _is_tr(item)
        is_eq = _is_eq(item)
        is_pnr = _is_pnr(item)
        res_type = str(item.get("res_type") or "")
        work_type = str(item.get("work_type") or "").lower()
        summary_type = str(item.get("summary_type") or "").lower()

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
        acc["zt"] += _flt(item.get("zt_total") or item.get("zt"))
        acc["ztm"] += _flt(item.get("ztm_total") or item.get("ztm"))

        if is_pnr:
            idle_pct = _flt(item.get("idle_percent"))
            load_pct = _flt(item.get("load_percent"))
            if idle_pct > 0 or load_pct > 0:
                acc["idle_cur"] += round(total_c * (idle_pct / 100.0), 2)
                acc["load_cur"] += round(total_c * (load_pct / 100.0), 2)
            else:
                full_title = f"{item.get('name') or ''} {item.get('section_name') or ''}"
                if item.get("is_idle") or _IDLE_RE.search(full_title):
                    acc["idle_cur"] += total_c
                elif item.get("is_load") or _LOAD_RE.search(full_title):
                    acc["load_cur"] += total_c

        if not is_eq and not is_tr and (is_pnr or "проч" in work_type or summary_type in ("прочее", "прочие")):
            acc["other_base"] += total_b
            acc["other_cur"] += total_c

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

        else:
            tr_b = _flt(item.get("transport_base"))
            tr_c = _flt(item.get("transport_cur"))
            if tr_b or tr_c:
                emb_tr_c += tr_c
                acc["trans_base"] += tr_b
                acc["trans_cur"] += tr_c
                acc["total_base"] += tr_b
                acc["total_cur"] += tr_c

            if is_tr:
                acc["standalone_trans_base"] += total_b
                acc["standalone_trans_cur"] += total_c
                acc["trans_base"] += total_b
                acc["trans_cur"] += total_c
                acc["direct_base"] += total_b
                acc["direct_cur"] += total_c
            elif is_eq:
                acc["equip_base"] += total_b
                acc["equip_cur"] += total_c
                if is_tc:
                    acc["tc_equip_base"] += total_b
                    acc["tc_equip_cur"] += total_c
            elif res_type == "Machine":
                has_em_c = has_em_c or (total_c > 0)
                acc["mach_base"] += total_b
                acc["mach_cur"] += total_c
                acc["direct_base"] += total_b
                acc["direct_cur"] += total_c
            else:
                pure_mat_b += total_b
                acc["mat_base"] += total_b + tr_b
                acc["mat_cur"] += total_c + tr_c
                acc["direct_base"] += total_b + tr_b
                acc["direct_cur"] += total_c + tr_c
                if is_tc:
                    acc["tc_mat_base"] += total_b
                    acc["tc_mat_cur"] += total_c

    if not is_rim:
        mach_idx, mat_idx, equip_idx = _resolve_indices(lsr)
        if not has_em_c and acc["mach_base"] > 0 and mach_idx > 0:
            acc["mach_cur"] = round(acc["mach_base"] * mach_idx, 2)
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

    acc["no_trans_base"] = acc["total_base"] - acc["trans_base"]
    acc["no_trans_cur"] = acc["total_cur"] - acc["trans_cur"]
    acc["fot_base"] = acc["ot_base"] + acc["otm_base"] + acc["otm_surcharge_base"]
    acc["fot_cur"] = acc["ot_cur"] + acc["otm_cur"] + acc["otm_surcharge_cur"]

    return {k: round(v, 2) for k, v in acc.items()}



def _check_est(
    package: dict,
    rule_code: str,
    check_name: str,
    cost_keys: Tuple[str, ...],
    calc_key: str,
    unit: str = "руб.",
    tol: float = RUB_TOLERANCE,
) -> List[AuditIssue]:
    issues: List[AuditIssue] = list()

    for lsr in package.get("ЛСР") or list():
        if not isinstance(lsr, dict) or not lsr.get("items"):
            continue

        method = str(lsr.get("method") or "БИМ").upper()
        if method == "РИМ" and calc_key.endswith("_base"):
            continue

        costs_dict = lsr.get("costs") if isinstance(lsr.get("costs"), dict) else {}
        merged = {
            **costs_dict,
            **{k: v for k, v in lsr.items() if isinstance(v, (int, float))},
        }
        found_key = next((k for k in cost_keys if merged.get(k) is not None), None)
        if found_key is None:
            continue

        actual_val = _flt(merged[found_key])
        calc_map = _sum_lsr_with_sections(lsr)
        expected_val = calc_map[calc_key]

        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        
        if (
            rule_code == "CALC-04-28"
            and method != "РИМ"
            and calc_map.get("standalone_trans_cur", 0.0) > 0
            and abs(actual_val - (expected_val + calc_map["standalone_trans_cur"])) <= tol
        ):
            continue

        if rule_code in ("CALC-04-31", "CALC-04-32"):
            if method == "РИМ":
                if actual_val == 0.0:
                    continue
                expected_val = calc_map.get(
                    "standalone_trans_base" if rule_code == "CALC-04-31" else "standalone_trans_cur",
                    0.0,
                )
            else:
                missing_tr = calc_map.get(
                    "standalone_trans_base" if rule_code == "CALC-04-31" else "standalone_trans_cur",
                    0.0,
                )
                if missing_tr > 0:
                    issues.append(
                        AuditIssue(
                            rule_code=rule_code,
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position="Итоги по смете",
                            check_name=check_name,
                            description=f"Не указана итоговая стоимость перевозки по смете ({lsr_num}).",
                            expected=f"{missing_tr:.2f} {unit}",
                            actual="-",
                            severity="Замечание",
                        )
                    )
                continue

        if (
            (actual_val == 0.0 and expected_val == 0.0)
            or (calc_key.startswith("tc_") and actual_val == 0.0)
            or (rule_code in ("CALC-04-01", "CALC-04-02", "CALC-04-03", "CALC-04-04") and actual_val == 0.0)
        ):
            continue


        if (
            rule_code == "CALC-04-05"
            and method != "РИМ"
            and calc_map.get("standalone_trans_base", 0.0) > 0
            and abs(actual_val - (expected_val + calc_map["standalone_trans_base"])) <= tol
        ):
            continue

        if (
            rule_code == "CALC-04-06"
            and method != "РИМ"
            and calc_map.get("standalone_trans_cur", 0.0) > 0
            and abs(actual_val - (expected_val + calc_map["standalone_trans_cur"])) <= tol
        ):
            continue

        if (
            rule_code == "CALC-04-34"
            and method == "РИМ"
            and abs(actual_val - round(calc_map["direct_cur"] + calc_map["nr_cur"] + calc_map["sp_cur"], 2)) <= tol
        ):
            continue

        if abs(actual_val - expected_val) > tol:
            issues.append(
                AuditIssue(
                    rule_code=rule_code,
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position="Итоги по смете",
                    check_name=check_name,
                    description=(
                        f"В ЛСР ({lsr_num}) итоговый показатель «{check_name}» "
                        f"({actual_val:.2f} {unit}) не совпадает с суммой по позициям сметы "
                        f"({expected_val:.2f} {unit})."
                    ),
                    expected=f"{expected_val:.2f} {unit}",
                    actual=f"{actual_val:.2f} {unit}",
                    severity="Ошибка",
                )
            )

    return issues



@register_rule(
    code="CALC-04-01",
    name="Некорректный расчет пусконаладочных работ вхолостую",
    stage=STAGE,
    group=GROUP,
)
def calc_04_01_idle_pnr(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-01",
        check_name="Некорректный расчет пусконаладочных работ вхолостую",
        cost_keys=("idle_total_rub", "idle_cur"),
        calc_key="idle_cur",
    )


@register_rule(
    code="CALC-04-02",
    name="Некорректный расчет пусконаладочных работ под нагрузкой",
    stage=STAGE,
    group=GROUP,
)
def calc_04_02_load_pnr(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-02",
        check_name="Некорректный расчет пусконаладочных работ под нагрузкой",
        cost_keys=("load_total_rub", "load_cur"),
        calc_key="load_cur",
    )


@register_rule(
    code="CALC-04-03",
    name="Проверка итогового значения стоимости без учета перевозки по смете в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_03_no_trans_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-03",
        check_name="Проверка итогового значения стоимости без учета перевозки по смете в базисном уровне цен",
        cost_keys=("total_without_transport_base_rub", "no_trans_base"),
        calc_key="no_trans_base",
    )


@register_rule(
    code="CALC-04-04",
    name="Проверка итогового значения стоимости без учета перевозки по смете в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_04_no_trans_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-04",
        check_name="Проверка итогового значения стоимости без учета перевозки по смете в текущем уровне цен",
        cost_keys=("total_without_transport_rub", "no_trans_cur"),
        calc_key="no_trans_cur",
    )


@register_rule(
    code="CALC-04-05",
    name="Проверка итоговой стоимости материалов по смете в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_05_mat_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-05",
        check_name="Проверка итоговой стоимости материалов по смете в базисном уровне цен",
        cost_keys=("mat_base_rub", "materials_base_rub"),
        calc_key="mat_base",
    )


@register_rule(
    code="CALC-04-06",
    name="Проверка итоговой стоимости материалов по смете в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_06_mat_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-06",
        check_name="Проверка итоговой стоимости материалов по смете в текущем уровне цен",
        cost_keys=("mat_rub", "materials_rub"),
        calc_key="mat_cur",
    )


@register_rule(
    code="CALC-04-07",
    name="Проверка итоговой стоимости оборудования по смете в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_07_equip_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-07",
        check_name="Проверка итоговой стоимости оборудования по смете в базисном уровне цен",
        cost_keys=("equipment_base_rub",),
        calc_key="equip_base",
    )


@register_rule(
    code="CALC-04-08",
    name="Проверка итоговой стоимости оборудования по смете в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_08_equip_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-08",
        check_name="Проверка итоговой стоимости оборудования по смете в текущем уровне цен",
        cost_keys=("equipment_rub",),
        calc_key="equip_cur",
    )


@register_rule(
    code="CALC-04-09",
    name="Проверка итоговой стоимости прочих затрат по смете в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_09_other_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-09",
        check_name="Проверка итоговой стоимости прочих затрат по смете в базисном уровне цен",
        cost_keys=("other_base_rub",),
        calc_key="other_base",
    )


@register_rule(
    code="CALC-04-10",
    name="Проверка итоговой стоимости прочих затрат по смете в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_10_other_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-10",
        check_name="Проверка итоговой стоимости прочих затрат по смете в текущем уровне цен",
        cost_keys=("other_rub",),
        calc_key="other_cur",
    )


@register_rule(
    code="CALC-04-11",
    name="Проверка итоговой стоимости ресурсов ТЦ (материалы) по смете в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_11_tc_mat_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-11",
        check_name="Проверка итоговой стоимости ресурсов ТЦ (материалы) по смете в базисном уровне цен",
        cost_keys=("tc_mat_base_rub",),
        calc_key="tc_mat_base",
    )


@register_rule(
    code="CALC-04-12",
    name="Проверка итоговой стоимости ресурсов ТЦ (материалы) по смете в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_12_tc_mat_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-12",
        check_name="Проверка итоговой стоимости ресурсов ТЦ (материалы) по смете в текущем уровне цен",
        cost_keys=("tc_mat_rub",),
        calc_key="tc_mat_cur",
    )


@register_rule(
    code="CALC-04-13",
    name="Проверка итоговой стоимости ресурсов ТЦ (оборудование) по смете в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_13_tc_equip_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-13",
        check_name="Проверка итоговой стоимости ресурсов ТЦ (оборудование) по смете в базисном уровне цен",
        cost_keys=("tc_equip_base_rub",),
        calc_key="tc_equip_base",
    )

@register_rule(
    code="CALC-04-14",
    name="Проверка итоговой стоимости ресурсов ТЦ (оборудование) по смете в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_14_tc_equip_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-14",
        check_name="Проверка итоговой стоимости ресурсов ТЦ (оборудование) по смете в текущем уровне цен",
        cost_keys=("tc_equip_rub",),
        calc_key="tc_equip_cur",
    )


@register_rule(
    code="CALC-04-15",
    name="Проверка итоговой стоимости эксплуатации машин по смете в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_15_mach_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-15",
        check_name="Проверка итоговой стоимости эксплуатации машин по смете в базисном уровне цен",
        cost_keys=("mach_base_rub", "machines_base_rub"),
        calc_key="mach_base",
    )


@register_rule(
    code="CALC-04-16",
    name="Проверка итоговой стоимости эксплуатации машин по смете в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_16_mach_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-16",
        check_name="Проверка итоговой стоимости эксплуатации машин по смете в текущем уровне цен",
        cost_keys=("mach_rub", "machines_rub"),
        calc_key="mach_cur",
    )


@register_rule(
    code="CALC-04-17",
    name="Проверка итоговых значений величины доплаты к оплате труда машинистов по смете в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_17_otm_surcharge_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-17",
        check_name="Проверка итоговых значений величины доплаты к оплате труда машинистов по смете в базисном уровне цен",
        cost_keys=("otm_surcharge_base_rub",),
        calc_key="otm_surcharge_base",
    )


@register_rule(
    code="CALC-04-18",
    name="Проверка итоговых значений величины доплаты к оплате труда машинистов по смете в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_18_otm_surcharge_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-18",
        check_name="Проверка итоговых значений величины доплаты к оплате труда машинистов по смете в текущем уровне цен",
        cost_keys=("otm_surcharge_rub",),
        calc_key="otm_surcharge_cur",
    )


@register_rule(
    code="CALC-04-19",
    name="Проверка итоговых значений величины затрат труда машинистов по смете",
    stage=STAGE,
    group=GROUP,
)
def calc_04_19_ztm(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-19",
        check_name="Проверка итоговых значений величины затрат труда машинистов по смете",
        cost_keys=("ztm_total", "ztm"),
        calc_key="ztm",
        unit="чел.-ч",
        tol=QTY_TOLERANCE,
    )


@register_rule(
    code="CALC-04-20",
    name="Проверка итоговых значений величины затрат труда рабочих по смете",
    stage=STAGE,
    group=GROUP,
)
def calc_04_20_zt(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-20",
        check_name="Проверка итоговых значений величины затрат труда рабочих по смете",
        cost_keys=("zt_total", "zt"),
        calc_key="zt",
        unit="чел.-ч",
        tol=QTY_TOLERANCE,
    )


@register_rule(
    code="CALC-04-21",
    name="Проверка итоговых значений величины накладных расходов по смете в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_21_nr_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-21",
        check_name="Проверка итоговых значений величины накладных расходов по смете в базисном уровне цен",
        cost_keys=("nr_base_rub", "overheads_base_rub"),
        calc_key="nr_base",
    )


@register_rule(
    code="CALC-04-22",
    name="Проверка итоговых значений величины накладных расходов по смете в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_22_nr_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-22",
        check_name="Проверка итоговых значений величины накладных расходов по смете в текущем уровне цен",
        cost_keys=("nr_rub", "overheads_rub"),
        calc_key="nr_cur",
    )


@register_rule(
    code="CALC-04-23",
    name="Проверка итоговых значений величины оплаты труда машинистов по смете в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_23_otm_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-23",
        check_name="Проверка итоговых значений величины оплаты труда машинистов по смете в базисном уровне цен",
        cost_keys=("otm_base_rub", "salary_mach_base_rub"),
        calc_key="otm_base",
    )


@register_rule(
    code="CALC-04-24",
    name="Проверка итоговых значений величины оплаты труда машинистов по смете в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_24_otm_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-24",
        check_name="Проверка итоговых значений величины оплаты труда машинистов по смете в текущем уровне цен",
        cost_keys=("otm_rub", "salary_mach_rub"),
        calc_key="otm_cur",
    )


@register_rule(
    code="CALC-04-25",
    name="Проверка итоговых значений величины оплаты труда рабочих по смете в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_25_ot_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-25",
        check_name="Проверка итоговых значений величины оплаты труда рабочих по смете в базисном уровне цен",
        cost_keys=("ot_base_rub", "salary_base_rub"),
        calc_key="ot_base",
    )


@register_rule(
    code="CALC-04-26",
    name="Проверка итоговых значений величины оплаты труда рабочих по смете в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_26_ot_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-26",
        check_name="Проверка итоговых значений величины оплаты труда рабочих по смете в текущем уровне цен",
        cost_keys=("ot_rub", "salary_rub"),
        calc_key="ot_cur",
    )


@register_rule(
    code="CALC-04-27",
    name="Проверка итоговых значений величины прямых затрат по смете в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_27_direct_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-27",
        check_name="Проверка итоговых значений величины прямых затрат по смете в базисном уровне цен",
        cost_keys=("direct_base_rub",),
        calc_key="direct_base",
    )


@register_rule(
    code="CALC-04-28",
    name="Проверка итоговых значений величины прямых затрат по смете в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_28_direct_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-28",
        check_name="Проверка итоговых значений величины прямых затрат по смете в текущем уровне цен",
        cost_keys=("direct_rub",),
        calc_key="direct_cur",
    )


@register_rule(
    code="CALC-04-29",
    name="Проверка итоговых значений величины сметной прибыли по смете в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_29_sp_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-29",
        check_name="Проверка итоговых значений величины сметной прибыли по смете в базисном уровне цен",
        cost_keys=("sp_base_rub", "profits_base_rub"),
        calc_key="sp_base",
    )


@register_rule(
    code="CALC-04-30",
    name="Проверка итоговых значений величины сметной прибыли по смете в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_30_sp_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-30",
        check_name="Проверка итоговых значений величины сметной прибыли по смете в текущем уровне цен",
        cost_keys=("sp_rub", "profits_rub"),
        calc_key="sp_cur",
    )


@register_rule(
    code="CALC-04-31",
    name="Проверка итоговых значений стоимости перевозки по смете в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_31_trans_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-31",
        check_name="Проверка итоговых значений стоимости перевозки по смете в базисном уровне цен",
        cost_keys=("trans_base_rub", "transport_base_rub"),
        calc_key="trans_base",
    )


@register_rule(
    code="CALC-04-32",
    name="Проверка итоговых значений стоимости перевозки по смете в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_32_trans_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-32",
        check_name="Проверка итоговых значений стоимости перевозки по смете в текущем уровне цен",
        cost_keys=("trans_cur_rub", "transport_rub"),
        calc_key="trans_cur",
    )

@register_rule(
    code="CALC-04-33",
    name="Проверка итоговых значений фонда оплаты труда по смете в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_33_fot_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-33",
        check_name="Проверка итоговых значений фонда оплаты труда по смете в базисном уровне цен",
        cost_keys=("fot_base_rub",),
        calc_key="fot_base",
    )


@register_rule(
    code="CALC-04-34",
    name="Проверка итоговых значений фонда оплаты труда по смете в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_34_fot_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-34",
        check_name="Проверка итоговых значений фонда оплаты труда по смете в текущем уровне цен",
        cost_keys=("fot_rub",),
        calc_key="fot_cur",
    )


@register_rule(
    code="CALC-04-35",
    name="Проверка общих итогов по смете в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_35_total_base(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-35",
        check_name="Проверка общих итогов по смете в базисном уровне цен",
        cost_keys=("total_base_rub",),
        calc_key="total_base",
    )


@register_rule(
    code="CALC-04-36",
    name="Проверка общих итогов по смете в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_04_36_total_cur(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_est(
        package,
        rule_code="CALC-04-36",
        check_name="Проверка общих итогов по смете в текущем уровне цен",
        cost_keys=("total_rub",),
        calc_key="total_cur",
    )
