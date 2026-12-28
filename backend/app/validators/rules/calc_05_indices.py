from typing import List, Tuple
from app.validators.engine import register_rule, AuditIssue
from app.services.indices_service import (
    _norm_code,
    _extract_ksr_group,
    find_split_resource,
    find_split_gosr,
    find_split_transport,
    has_split_for_region,
    find_bim_indices,
)

STAGE = "Этап 2. Математический и индексный аудит расчетов"
GROUP = "Верификация индексов пересчета (БИМ) и цен сплит-форм ФГИС ЦС (РИМ)"

INDEX_TOLERANCE = 0.01
PRICE_TOLERANCE = 0.02

TRANSPORT_PREFIXES = ("ФССЦПГ", "ТССЦПГ", "ПЕРЕВОЗ")


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _get_lsr_region_and_period(lsr: dict, ctx: dict) -> Tuple[str, str]:
    reg = str(lsr.get("region_code") or ctx.get("region_code") or "").strip()
    per = str(ctx.get("index_period") or lsr.get("current_price_level") or "").strip()
    return reg, per


def _extract_item_indices(item: dict) -> dict:
    res = {}
    if isinstance(item.get("indices_map"), dict):
        res.update(item["indices_map"])

    for idx_obj in item.get("indices") or []:
        if not isinstance(idx_obj, dict):
            continue
        kind = str(idx_obj.get("type") or idx_obj.get("target") or idx_obj.get("name") or "").lower()
        val = _flt(idx_obj.get("value"))
        if val <= 0:
            continue
        if "оплат" in kind or kind in ("ot", "salary", "зп"):
            res.setdefault("ot", val)
        elif "машин" in kind or kind in ("em", "machines", "эмм"):
            res.setdefault("em", val)
        elif "материал" in kind or kind in ("mat", "materials"):
            res.setdefault("mat", val)
        elif "оборудован" in kind or kind in ("equip", "equipment"):
            res.setdefault("equip", val)
        elif "перевоз" in kind or kind in ("trans", "transport"):
            res.setdefault("trans", val)
        elif "смр" in kind or kind in ("smr", "total"):
            res.setdefault("smr", val)
    return res


@register_rule(
    code="CALC-05-01",
    name="Построчный пересчет элементов ПЗ (ОТ, ЭМ, Мат) по индексам в БИМ",
    stage=STAGE,
    group=GROUP,
)
def calc_05_01_direct_cost_element_indices(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        if str(lsr.get("method") or "").upper() != "БИМ":
            continue
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue

            idx_map = _extract_item_indices(item)
            ot_b, ot_c = _flt(item.get("ot_base")), _flt(item.get("ot_cur"))
            em_b, em_c = _flt(item.get("em_base")), _flt(item.get("em_cur"))
            mat_b, mat_c = _flt(item.get("mat_base")), _flt(item.get("mat_cur"))

            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()

            checks = (
                ("ot", ot_b, ot_c, "оплаты труда (ОТ)"),
                ("em", em_b, em_c, "эксплуатации машин (ЭМ)"),
                ("mat", mat_b, mat_c, "материалов (Мат)"),
            )
            for key, base_v, cur_v, label in checks:
                idx_v = _flt(idx_map.get(key))
                if idx_v > 0 and base_v > 0 and cur_v > 0:
                    exp_cur = round(base_v * idx_v, 2)
                    if abs(cur_v - exp_cur) > PRICE_TOLERANCE:
                        issues.append(
                            AuditIssue(
                                rule_code="CALC-05-01",
                                stage=STAGE,
                                group=GROUP,
                                filename=fn,
                                doc_type="ЛСР",
                                smeta_num=lsr_num,
                                position=pos,
                                check_name="Построчный пересчет элементов ПЗ (ОТ, ЭМ, Мат) по индексам в БИМ",
                                description=(
                                    f"В позиции {pos} ({code}) ЛСР ({lsr_num}) текущая стоимость {label} "
                                    f"({cur_v:.2f} руб.) не соответствует произведению базисной стоимости "
                                    f"({base_v:.2f} руб.) и индекса ({idx_v:.4f})."
                                ),
                                expected=f"{exp_cur:.2f} руб.",
                                actual=f"{cur_v:.2f} руб.",
                                severity="Ошибка",
                            )
                        )
    return issues


@register_rule(
    code="CALC-05-02",
    name="Наличие вида объекта строительства в заголовке БИМ-сметы",
    stage=STAGE,
    group=GROUP,
)
def calc_05_02_indices_by_object_type(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        if str(lsr.get("method") or "").upper() != "БИМ":
            continue
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn
        obj_type = str(lsr.get("object_type") or "").strip()

        if not obj_type:
            issues.append(
                AuditIssue(
                    rule_code="CALC-05-02",
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position="Заголовок ЛСР",
                    check_name="Наличие вида объекта строительства в заголовке БИМ-сметы",
                    description=(
                        f"В ЛСР ({lsr_num}), составленной базисно-индексным методом (БИМ), "
                        f"не определен вид объекта строительства для однозначного выбора индексов Минстроя."
                    ),
                    expected="Указание вида объекта строительства (жилые, общественные, прочие и т.д.)",
                    actual="Вид объекта строительства не заполнен",
                    severity="Замечание",
                )
            )
    return issues


def _check_bim_index_value(
    package: dict,
    ctx: dict,
    rule_code: str,
    check_name: str,
    idx_key: str,
    label: str,
) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        if str(lsr.get("method") or "").upper() != "БИМ":
            continue
        reg, per = _get_lsr_region_and_period(lsr, ctx)
        obj_type = str(lsr.get("object_type") or "").strip()
        ref = find_bim_indices(reg, per, obj_type)
        if not ref or _flt(ref.get(idx_key)) <= 0:
            continue

        expected_idx = _flt(ref.get(idx_key))
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            idx_map = _extract_item_indices(item)
            actual_idx = _flt(idx_map.get(idx_key))
            if actual_idx <= 0:
                continue
            if abs(actual_idx - expected_idx) > INDEX_TOLERANCE:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code=rule_code,
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name=check_name,
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) применённый индекс {label} "
                            f"({actual_idx:.2f}) отличается от индекса Минстроя РФ для региона {reg} ({expected_idx:.2f})."
                        ),
                        expected=f"{expected_idx:.2f}",
                        actual=f"{actual_idx:.2f}",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(code="CALC-05-03", name="Проверка значений индексов изменения оплаты труда", stage=STAGE, group=GROUP)
def calc_05_03_index_ot(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_bim_index_value(package, ctx, "CALC-05-03", "Проверка значений индексов изменения оплаты труда", "ot", "изменения оплаты труда")


@register_rule(code="CALC-05-04", name="Проверка значений индексов изменения стоимости материалов", stage=STAGE, group=GROUP)
def calc_05_04_index_mat(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_bim_index_value(package, ctx, "CALC-05-04", "Проверка значений индексов изменения стоимости материалов", "mat", "изменения стоимости материалов")


@register_rule(code="CALC-05-05", name="Проверка значений индексов изменения стоимости оборудования", stage=STAGE, group=GROUP)
def calc_05_05_index_equip(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_bim_index_value(package, ctx, "CALC-05-05", "Проверка значений индексов изменения стоимости оборудования", "equip", "изменения стоимости оборудования")


@register_rule(code="CALC-05-06", name="Проверка значений индексов изменения стоимости СМР", stage=STAGE, group=GROUP)
def calc_05_06_index_smr(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_bim_index_value(package, ctx, "CALC-05-06", "Проверка значений индексов изменения стоимости СМР", "smr", "изменения стоимости СМР")


@register_rule(code="CALC-05-07", name="Проверка значений индексов изменения стоимости эксплуатации машин", stage=STAGE, group=GROUP)
def calc_05_07_index_em(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_bim_index_value(package, ctx, "CALC-05-07", "Проверка значений индексов изменения стоимости эксплуатации машин", "em", "изменения стоимости эксплуатации машин")


@register_rule(
    code="CALC-05-08",
    name="Сверка прямой текущей цены ресурса со сплит-формой ФГИС ЦС (РИМ)",
    stage=STAGE,
    group=GROUP,
)
def calc_05_08_rim_resource_current_price(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        if str(lsr.get("method") or "").upper() != "РИМ":
            continue
        reg, per = _get_lsr_region_and_period(lsr, ctx)
        if not has_split_for_region(reg, per):
            continue

        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if item.get("is_work", True):
                continue
            raw_code = str(item.get("code") or "").strip()
            if not raw_code or raw_code.upper().startswith(("ТЦ_", "КА_", "ПРАЙС", "СЧЕТ", "КП")):
                continue

            ref_res = find_split_resource(raw_code, reg, per)
            if not ref_res or _flt(ref_res.get("price_cur")) <= 0:
                continue

            exp_price = _flt(ref_res["price_cur"])
            act_price = _flt(item.get("price_cur_unit"))
            if act_price <= 0:
                continue

            if abs(act_price - exp_price) > PRICE_TOLERANCE:
                pos = str(item.get("num", ""))
                issues.append(
                    AuditIssue(
                        rule_code="CALC-05-08",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Сверка прямой текущей цены ресурса со сплит-формой ФГИС ЦС (РИМ)",
                        description=(
                            f"В позиции {pos} ({raw_code}) ЛСР ({lsr_num}) текущая сметная цена ресурса "
                            f"({act_price:.2f} руб.) отличается от цены из сплит-формы ФГИС ЦС ({exp_price:.2f} руб.)."
                        ),
                        expected=f"{exp_price:.2f} руб.",
                        actual=f"{act_price:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-05-09",
    name="Сверка индексов по группам однородных ресурсов (ГОСР) со сплит-формой ФГИС ЦС",
    stage=STAGE,
    group=GROUP,
)
def calc_05_09_gosr_indices_for_period(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        if str(lsr.get("method") or "").upper() != "РИМ":
            continue
        reg, per = _get_lsr_region_and_period(lsr, ctx)
        if not has_split_for_region(reg, per):
            continue

        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if item.get("is_work", True):
                continue
            raw_code = str(item.get("code") or "").strip()
            g_code = str(item.get("gosr_code") or _extract_ksr_group(raw_code)).strip()
            act_idx = _flt(item.get("gosr_index") or item.get("index_val"))

            if not g_code or act_idx <= 0:
                continue

            ref_gosr = find_split_gosr(g_code, reg, per)
            if not ref_gosr:
                continue

            exp_idx = _flt(ref_gosr.get("index_val"))
            if exp_idx > 0 and abs(act_idx - exp_idx) > INDEX_TOLERANCE:
                pos = str(item.get("num", ""))
                issues.append(
                    AuditIssue(
                        rule_code="CALC-05-09",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Сверка индексов по группам однородных ресурсов (ГОСР) со сплит-формой ФГИС ЦС",
                        description=(
                            f"В позиции {pos} ({raw_code}) ЛСР ({lsr_num}) индекс по группе ГОСР {g_code} "
                            f"({act_idx:.2f}) не соответствует индексу сплит-формы ФГИС ЦС ({exp_idx:.2f}) за период {per}."
                        ),
                        expected=f"{exp_idx:.2f}",
                        actual=f"{act_idx:.2f}",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-05-10",
    name="Сверка индекса на перевозку грузов со сборником Минстроя / ФГИС ЦС",
    stage=STAGE,
    group=GROUP,
)
def calc_05_10_transport_index(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        reg, per = _get_lsr_region_and_period(lsr, ctx)
        method = str(lsr.get("method") or "").upper()
        ref_bim = find_bim_indices(reg, per, str(lsr.get("object_type") or "")) if method == "БИМ" else None

        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            raw_code = str(item.get("code") or "").strip()
            is_trans = (
                str(item.get("res_type") or "") == "Transport"
                or str(item.get("work_type") or "").lower() == "перевозка"
                or raw_code.upper().startswith(TRANSPORT_PREFIXES)
            )
            if not is_trans:
                continue

            idx_map = _extract_item_indices(item)
            act_idx = _flt(idx_map.get("trans") or item.get("index_val"))
            if act_idx <= 0:
                continue

            exp_idx = 0.0
            if ref_bim and _flt(ref_bim.get("trans")) > 0:
                exp_idx = _flt(ref_bim["trans"])
            elif method == "РИМ":
                tr_info = find_split_transport(raw_code, reg, per)
                if tr_info:
                    exp_idx = _flt(tr_info.get("index_val"))

            if exp_idx > 0 and abs(act_idx - exp_idx) > INDEX_TOLERANCE:
                pos = str(item.get("num", ""))
                issues.append(
                    AuditIssue(
                        rule_code="CALC-05-10",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Сверка индекса на перевозку грузов со сборником Минстроя / ФГИС ЦС",
                        description=(
                            f"В позиции перевозки {pos} ({raw_code}) ЛСР ({lsr_num}) применённый индекс "
                            f"({act_idx:.2f}) отличается от эталонного индекса перевозки ({exp_idx:.2f})."
                        ),
                        expected=f"{exp_idx:.2f}",
                        actual=f"{act_idx:.2f}",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-05-11",
    name="Пересчет цены ресурса по индексу пересчета",
    stage=STAGE,
    group=GROUP,
)
def calc_05_11_resource_index_general(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if item.get("is_work", True):
                continue
            p_base = _flt(item.get("price_base_unit"))
            p_cur = _flt(item.get("price_cur_unit"))
            act_idx = _flt(item.get("index_val") or item.get("gosr_index"))

            if p_base > 0 and p_cur > 0 and act_idx > 0:
                calc_cur = round(p_base * act_idx, 2)
                if abs(p_cur - calc_cur) > PRICE_TOLERANCE:
                    pos = str(item.get("num", ""))
                    code = str(item.get("code") or "").strip()
                    issues.append(
                        AuditIssue(
                            rule_code="CALC-05-11",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Пересчет цены ресурса по индексу пересчета",
                            description=(
                                f"В ресурсной позиции {pos} ({code}) ЛСР ({lsr_num}) текущая цена ({p_cur:.2f} руб.) "
                                f"не соответствует пересчету базисной цены ({p_base:.2f} руб.) по индексу ({act_idx:.4f})."
                            ),
                            expected=f"{calc_cur:.2f} руб.",
                            actual=f"{p_cur:.2f} руб.",
                            severity="Ошибка",
                        )
                    )
    return issues


@register_rule(
    code="CALC-05-12",
    name="Сверка индекса изменения стоимости ресурса со сплит-формой ФГИС ЦС",
    stage=STAGE,
    group=GROUP,
)
def calc_05_12_resource_index_split_form(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        if str(lsr.get("method") or "").upper() != "РИМ":
            continue
        reg, per = _get_lsr_region_and_period(lsr, ctx)
        if not has_split_for_region(reg, per):
            continue

        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if item.get("is_work", True):
                continue
            raw_code = str(item.get("code") or "").strip()
            act_idx = _flt(item.get("index_val") or item.get("gosr_index"))
            if act_idx <= 0:
                continue

            ref_res = find_split_resource(raw_code, reg, per)
            if not ref_res or _flt(ref_res.get("index_val")) <= 0:
                continue

            exp_idx = _flt(ref_res["index_val"])
            if abs(act_idx - exp_idx) > INDEX_TOLERANCE:
                pos = str(item.get("num", ""))
                issues.append(
                    AuditIssue(
                        rule_code="CALC-05-12",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Сверка индекса изменения стоимости ресурса со сплит-формой ФГИС ЦС",
                        description=(
                            f"В позиции {pos} ({raw_code}) ЛСР ({lsr_num}) применённый индекс ресурса "
                            f"({act_idx:.2f}) отличается от индекса в сплит-форме ФГИС ЦС ({exp_idx:.2f})."
                        ),
                        expected=f"{exp_idx:.2f}",
                        actual=f"{act_idx:.2f}",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-05-13",
    name="Наличие шифра ресурса в сплит-форме ФГИС ЦС региона",
    stage=STAGE,
    group=GROUP,
)
def calc_05_13_resource_in_gosr(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        if str(lsr.get("method") or "").upper() != "РИМ":
            continue
        reg, per = _get_lsr_region_and_period(lsr, ctx)
        if not has_split_for_region(reg, per):
            continue

        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if item.get("is_work", True):
                continue
            raw_code = str(item.get("code") or "").strip()
            if not raw_code or raw_code.upper().startswith(("ТЦ_", "КА_", "ПРАЙС", "СЧЕТ", "КП") + TRANSPORT_PREFIXES):
                continue

            g_code = str(item.get("gosr_code") or _extract_ksr_group(raw_code)).strip()
            in_res = find_split_resource(raw_code, reg, per) is not None
            in_gosr = bool(g_code) and (find_split_gosr(g_code, reg, per) is not None)

            if not in_res and not in_gosr:
                pos = str(item.get("num", ""))
                issues.append(
                    AuditIssue(
                        rule_code="CALC-05-13",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Наличие шифра ресурса в сплит-форме ФГИС ЦС региона",
                        description=(
                            f"Ресурс «{raw_code}» (группа {g_code or 'не определена'}) в позиции {pos} ЛСР ({lsr_num}) "
                            f"не найден в сплит-форме ФГИС ЦС и группах однородных строительных ресурсов (ГОСР) для региона {reg}."
                        ),
                        expected="Наличие ресурса или группы КСР в ГОСР сплит-формы ФГИС ЦС",
                        actual="Ресурс/группа отсутствует в ГОСР",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-05-14",
    name="Наличие шифра перевозки в сплит-форме ФГИС ЦС региона",
    stage=STAGE,
    group=GROUP,
)
def calc_05_14_resource_in_transport_tariffs(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        reg, per = _get_lsr_region_and_period(lsr, ctx)
        if not has_split_for_region(reg, per):
            continue

        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            raw_code = str(item.get("code") or "").strip()
            is_trans = (
                str(item.get("res_type") or "") == "Transport"
                or str(item.get("work_type") or "").lower() == "перевозка"
                or raw_code.upper().startswith(TRANSPORT_PREFIXES)
            )
            if not is_trans or not raw_code:
                continue

            if find_split_transport(raw_code, reg, per) is None:
                pos = str(item.get("num", ""))
                issues.append(
                    AuditIssue(
                        rule_code="CALC-05-14",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Наличие шифра перевозки в сплит-форме ФГИС ЦС региона",
                        description=(
                            f"Шифр перевозки «{raw_code}» в позиции {pos} ЛСР ({lsr_num}) "
                            f"не найден в тарифах на перевозку сплит-формы ФГИС ЦС для региона {reg}."
                        ),
                        expected=f"Наличие кода {raw_code} в тарифах на перевозку ФГИС ЦС",
                        actual="Код отсутствует в тарифах на перевозку",
                        severity="Ошибка",
                    )
                )
    return issues
