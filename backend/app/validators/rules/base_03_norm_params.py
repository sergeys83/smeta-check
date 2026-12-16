import re
from typing import Dict, List, Tuple
from app.validators.engine import register_rule, AuditIssue
from app.validators.rules.snb_helpers import (
    NON_BASE_PREFIXES,
    flt,
    norm_text,
    norm_unit,
    normalize_resource_code,
    split_prefix_and_code,
    detect_base_year,
    lookup_norm_for_item,
    lookup_resource_for_code,
)

STAGE = "Сверка с Базой"
GROUP = "Проверка параметров сметных нормативов (ГЭСН, ФЕР)"

PRICE_TOLERANCE = 0.02
QTY_REL_TOLERANCE = 1e-4

AGGREGATE_LABOR_CODES = {"1", "1.1", "2", "2.1"}


def _iter_matched_norms(package: dict):
    for lsr in package.get("ЛСР", []):
        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue
            db_norm = lookup_norm_for_item(lsr, item)
            if db_norm is not None:
                yield lsr, item, db_norm


def _differs(actual: float, expected: float, abs_tol: float = PRICE_TOLERANCE) -> bool:
    return abs(actual - expected) > abs_tol


def _qty_differs(actual: float, expected: float) -> bool:
    tol = max(1e-5, abs(expected) * QTY_REL_TOLERANCE)
    return abs(actual - expected) > tol


def _clean_subres_code(res: dict) -> str:
    raw = str(res.get("raw_code") or res.get("code") or "").strip()
    _, clean = split_prefix_and_code(raw)
    return normalize_resource_code(clean)

@register_rule(
    code="BASE-03-01",
    name='Некорректное определение "открытых" позиций норматива в структуре xml-файла',
    stage=STAGE,
    group=GROUP,
)
def base_03_01_open_positions_xml(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        items = lsr.get("items", [])

        for idx, item in enumerate(items):
            if not item.get("is_work", True):
                continue
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()
            resources = item.get("resources") or []

            unacc_res = [
                r for r in resources
                if r.get("is_unaccounted") and not r.get("is_refined_override")
            ]
            refined_res = [r for r in resources if r.get("is_refined_override")]
            linked_ids = {
                str(r.get("id_resource_link") or "").strip()
                for r in refined_res
                if str(r.get("id_resource_link") or "").strip()
            }
            next_is_tc = (
                idx + 1 < len(items)
                and not items[idx + 1].get("is_work", True)
                and str(items[idx + 1].get("code") or "").strip().upper().startswith(("ТЦ_", "ФСБЦ", "ФССЦ"))
            )

            has_open_marker = any(
                re.match(r"^\d{2}\.\d+\.\d{2}\.\d{2}$", _clean_subres_code(r)) or bool(r.get("id_resource"))
                for r in unacc_res
            )

            for u_res in unacc_res:
                u_qty = flt(u_res.get("qty_per_unit") or u_res.get("norm_qty"))
                if u_qty == 0.0:
                    continue
                u_id = str(u_res.get("id_resource") or "").strip()
                is_linked = (u_id and u_id in linked_ids) or (not u_id and (bool(refined_res) or next_is_tc))
                if not is_linked:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-03-01",
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name='Некорректное определение "открытых" позиций норматива в структуре xml-файла',
                            description=(
                                f"Открытая позиция {pos} ({code}) в ЛСР ({lsr_num}) содержит неучтенный ресурс "
                                f"«{_clean_subres_code(u_res)}» (ID={u_id or '—'}), но к нему не привязан уточняющий ресурс."
                            ),
                            expected="Привязка уточняющего ресурса (ФСБЦ / ТЦ) по IDResourceLink",
                            actual="Уточняющий ресурс не привязан",
                            severity="Уведомление",
                        )
                    )

            db_norm = lookup_norm_for_item(lsr, item)
            if db_norm is not None:
                db_is_open = any(int(r.get("is_abstract") or 0) == 1 for r in (db_norm.get("resources") or []))
                if db_is_open != has_open_marker:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-03-01",
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name='Некорректное определение "открытых" позиций норматива в структуре xml-файла',
                            description=(
                                f"Статус «открытости» расценки {code} в позиции {pos} ЛСР ({lsr_num}) "
                                f"не соответствует эталонной базе ФСНБ."
                            ),
                            expected="Открытая" if db_is_open else "Закрытая",
                            actual="Открытая" if has_open_marker else "Закрытая",
                            severity="Ошибка",
                        )
                    )
    return issues


@register_rule(
    code="BASE-03-02",
    name="Проверка добавления в закрытую расценку дополнительных ресурсов",
    stage=STAGE,
    group=GROUP,
)
def base_03_02_extra_resources_in_closed_norm(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, item, db_norm in _iter_matched_norms(package):
        db_res_list = db_norm.get("resources") or []
        if not db_res_list:
            continue

        db_is_open = any(int(r.get("is_abstract") or 0) == 1 for r in db_res_list)
        if db_is_open:
            continue

        db_codes = {
            normalize_resource_code(r.get("res_code")).upper()
            for r in db_res_list
            if str(r.get("res_code") or "").strip()
        }

        sub_resources = item.get("resources") or []
        if not sub_resources:
            continue

        excluded_from_db: List[str] = []
        extra_codes: List[str] = []

        for res in sub_resources:
            raw_r = str(res.get("raw_code") or res.get("code") or "").strip()
            if not raw_r or raw_r == "999-9900" or raw_r.upper().startswith(NON_BASE_PREFIXES):
                continue
            canon_r = _clean_subres_code(res).upper()
            if not canon_r:
                continue

            r_qty = flt(res.get("qty_per_unit") or res.get("norm_qty"))
            is_excl = bool(res.get("is_excluded")) or r_qty < 0

            if is_excl and canon_r in db_codes:
                excluded_from_db.append(raw_r)
            elif not is_excl and canon_r not in db_codes:
                extra_codes.append(raw_r)

        if not extra_codes:
            continue

        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        pos = str(item.get("num", ""))
        code = str(item.get("code") or "").strip()
        added_str = ", ".join(extra_codes[:5])

        if excluded_from_db:
            replaced_str = ", ".join(excluded_from_db[:5])
            issues.append(
                AuditIssue(
                    rule_code="BASE-03-02",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position=pos,
                    check_name="Проверка добавления в закрытую расценку дополнительных ресурсов",
                    description=(
                        f"В закрытой расценке {code} (поз. {pos} ЛСР {lsr_num}) выполнена замена "
                        f"учтенного ресурса ({replaced_str}) на ресурс ({added_str}), что не допускается по Методике № 421/пр."
                    ),
                    expected=f"Ресурс по ФСНБ: {replaced_str}",
                    actual=f"Заменен на: {added_str}",
                    severity="Уведомление",
                )
            )
        else:
            issues.append(
                AuditIssue(
                    rule_code="BASE-03-02",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position=pos,
                    check_name="Проверка добавления в закрытую расценку дополнительных ресурсов",
                    description=(
                        f"В состав закрытой расценки {code} (поз. {pos} ЛСР {lsr_num}) добавлены "
                        f"дополнительные ресурсы, не предусмотренные нормативом ФСНБ: {added_str}."
                    ),
                    expected="Отсутствие дополнительных ресурсов внутри закрытой расценки",
                    actual=f"Добавлены ресурсы: {added_str}",
                    severity="Ошибка",
                )
            )
    return issues


def _check_unit_metric(
    package: dict,
    rule_code: str,
    check_name: str,
    xml_key: str,
    db_keys: Tuple[str, ...],
    unit_label: str,
    is_qty: bool = False,
) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, item, db_norm in _iter_matched_norms(package):
        db_key = next((k for k in db_keys if k in db_norm and db_norm[k] is not None), None)
        if db_key is None:
            continue

        expected_val = flt(db_norm[db_key])
        actual_val = flt(item.get(xml_key))
        if expected_val == 0.0 and actual_val == 0.0:
            continue

        diff = _qty_differs(actual_val, expected_val) if is_qty else _differs(actual_val, expected_val)
        if diff:
            lsr_fn = lsr.get("filename", "")
            lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()
            fmt = "{:.4f}" if is_qty else "{:.2f}"
            issues.append(
                AuditIssue(
                    rule_code=rule_code,
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position=pos,
                    check_name=check_name,
                    description=(
                        f"В позиции {pos} ({code}) ЛСР ({lsr_num}) показатель «{check_name}» "
                        f"не соответствует эталонному значению ФСНБ."
                    ),
                    expected=f"{fmt.format(expected_val)} {unit_label}",
                    actual=f"{fmt.format(actual_val)} {unit_label}",
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(
    code="BASE-03-03",
    name="Проверка величины оплаты труда машинистов на единицу измерителя единичной расценки",
    stage=STAGE,
    group=GROUP,
)
def base_03_03_otm_unit_price(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_unit_metric(
        package,
        rule_code="BASE-03-03",
        check_name="Проверка величины оплаты труда машинистов на единицу измерителя единичной расценки",
        xml_key="unit_otm",
        db_keys=("unit_otm", "salary_mach"),
        unit_label="руб.",
    )


@register_rule(
    code="BASE-03-04",
    name="Проверка величины оплаты труда рабочих на единицу измерителя единичной расценки",
    stage=STAGE,
    group=GROUP,
)
def base_03_04_ot_unit_price(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_unit_metric(
        package,
        rule_code="BASE-03-04",
        check_name="Проверка величины оплаты труда рабочих на единицу измерителя единичной расценки",
        xml_key="unit_ot",
        db_keys=("unit_ot", "salary"),
        unit_label="руб.",
    )


@register_rule(
    code="BASE-03-05",
    name="Проверка величины прямых затрат на единицу измерителя единичной расценки",
    stage=STAGE,
    group=GROUP,
)
def base_03_05_pz_unit_price(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_unit_metric(
        package,
        rule_code="BASE-03-05",
        check_name="Проверка величины прямых затрат на единицу измерителя единичной расценки",
        xml_key="unit_pz",
        db_keys=("unit_pz", "cost"),
        unit_label="руб.",
    )


@register_rule(
    code="BASE-03-06",
    name="Проверка затрат труда машинистов на единицу измерителя единичной расценки",
    stage=STAGE,
    group=GROUP,
)
def base_03_06_ztm_unit_qty(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_unit_metric(
        package,
        rule_code="BASE-03-06",
        check_name="Проверка затрат труда машинистов на единицу измерителя единичной расценки",
        xml_key="unit_ztm",
        db_keys=("unit_ztm",),
        unit_label="чел.-ч",
        is_qty=True,
    )


@register_rule(
    code="BASE-03-07",
    name="Проверка затрат труда рабочих на единицу измерителя единичной расценки",
    stage=STAGE,
    group=GROUP,
)
def base_03_07_zt_unit_qty(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_unit_metric(
        package,
        rule_code="BASE-03-07",
        check_name="Проверка затрат труда рабочих на единицу измерителя единичной расценки",
        xml_key="unit_zt",
        db_keys=("unit_zt",),
        unit_label="чел.-ч",
        is_qty=True,
    )
@register_rule(
    code="BASE-03-08",
    name="Проверка исключения ресурса из состава норматива",
    stage=STAGE,
    group=GROUP,
)
def base_03_08_resource_exclusion(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, item, db_norm in _iter_matched_norms(package):
        db_res_map: Dict[str, dict] = {
            normalize_resource_code(r.get("res_code")).upper(): r
            for r in (db_norm.get("resources") or [])
            if str(r.get("res_code") or "").strip()
        }
        if not db_res_map:
            continue

        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        pos = str(item.get("num", ""))
        code = str(item.get("code") or "").strip()

        for res in item.get("resources") or []:
            raw_r = str(res.get("raw_code") or res.get("code") or "").strip()
            r_code = _clean_subres_code(res).upper()
            if not r_code or r_code == "999-9900" or raw_r.upper().startswith(NON_BASE_PREFIXES):
                continue

            r_qty = flt(res.get("qty_per_unit") or res.get("norm_qty"))
            is_excluded = bool(res.get("is_excluded")) or r_qty < 0
            if not is_excluded:
                continue

            if r_code not in db_res_map:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-03-08",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка исключения ресурса из состава норматива",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) выполнено исключение ресурса «{raw_r}», "
                            f"который изначально отсутствует в составе эталонного норматива ФСНБ."
                        ),
                        expected="Исключение только допустимых ресурсов из состава расценки",
                        actual=f"Исключен посторонний код {raw_r}",
                        severity="Ошибка",
                    )
                )
            else:
                db_r_name = str(db_res_map[r_code].get("res_name") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="BASE-03-08",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка исключения ресурса из состава норматива",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) из состава норматива исключен "
                            f"учтенный ресурс «{raw_r}» ({db_r_name[:70]}), что не допускается по п. 53 Методики № 421/пр."
                        ),
                        expected=f"Сохранение учтенного ресурса {raw_r} в составе расценки",
                        actual=f"Исключен ресурс {raw_r}",
                        severity="Уведомление",
                    )
                )
    return issues


@register_rule(
    code="BASE-03-10",
    name="Проверка соответствия величины расхода ресурса в составе норматива",
    stage=STAGE,
    group=GROUP,
)
def base_03_10_resource_consumption(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, item, db_norm in _iter_matched_norms(package):
        db_res_map = {
            normalize_resource_code(r.get("res_code")): r
            for r in (db_norm.get("resources") or [])
            if str(r.get("res_code") or "").strip() and int(r.get("is_abstract") or 0) == 0
        }
        if not db_res_map:
            continue

        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        pos = str(item.get("num", ""))
        code = str(item.get("code") or "").strip()

        for res in item.get("resources") or []:
            if res.get("is_unaccounted") or res.get("is_refined_override"):
                continue
            r_code = _clean_subres_code(res)
            db_res = db_res_map.get(r_code)
            if not db_res or db_res.get("quantity") in (None, ""):
                continue

            exp_qty = flt(db_res["quantity"])
            act_qty = flt(res.get("base_qty_per_unit") or res.get("qty_per_unit") or res.get("norm_qty"))
            if exp_qty == 0.0:
                continue

            if _qty_differs(act_qty, exp_qty):
                issues.append(
                    AuditIssue(
                        rule_code="BASE-03-10",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка соответствия величины расхода ресурса в составе норматива",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) норма расхода ресурса «{r_code}» "
                            f"отличается от эталонного значения в ФСНБ."
                        ),
                        expected=f"{exp_qty:.5f}",
                        actual=f"{act_qty:.5f}",
                        severity="Ошибка",
                    )
                )
    return issues



@register_rule(
    code="BASE-03-11",
    name="Проверка соответствия единицы измерения ресурса в составе норматива",
    stage=STAGE,
    group=GROUP,
)
def base_03_11_resource_unit(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            pos = str(item.get("num", ""))
            for res in item.get("resources") or []:
                raw_r_code = str(res.get("code") or "").strip()
                act_unit = str(res.get("unit") or "").strip()
                if not raw_r_code or not act_unit or raw_r_code.upper().startswith(NON_BASE_PREFIXES):
                    continue
                db_res = lookup_resource_for_code(lsr, raw_r_code)
                if not db_res or not db_res.get("unit"):
                    continue
                if re.match(r"^(?:1|2|3|4)-\d{3}-\d+$", _clean_subres_code(res)) or re.match(r"^\d{2}\.\d+\.\d{2}\.\d{2}$", _clean_subres_code(res)):
                    continue
                exp_unit = str(db_res["unit"]).strip()
                if norm_unit(act_unit) != norm_unit(exp_unit):
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-03-11",
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Проверка соответствия единицы измерения ресурса в составе норматива",
                            description=(
                                f"Единица измерения ресурса «{raw_r_code}» в позиции {pos} ЛСР ({lsr_num}) "
                                f"не соответствует единице измерения в ФСНБ."
                            ),
                            expected=exp_unit,
                            actual=act_unit,
                            severity="Ошибка",
                        )
                    )
    return issues


@register_rule(
    code="BASE-03-12",
    name="Проверка соответствия измерителя норматива",
    stage=STAGE,
    group=GROUP,
)
def base_03_12_norm_unit_measure(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, item, db_norm in _iter_matched_norms(package):
        exp_unit = str(db_norm.get("unit") or "").strip()
        act_unit = str(item.get("unit") or "").strip()
        if exp_unit and act_unit and norm_unit(act_unit) != norm_unit(exp_unit):
            lsr_fn = lsr.get("filename", "")
            lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()
            issues.append(
                AuditIssue(
                    rule_code="BASE-03-12",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position=pos,
                    check_name="Проверка соответствия измерителя норматива",
                    description=(
                        f"Измеритель единичной расценки {code} в позиции {pos} ЛСР ({lsr_num}) "
                        f"не соответствует измерителю в эталонной ФСНБ."
                    ),
                    expected=exp_unit,
                    actual=act_unit,
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(
    code="BASE-03-13",
    name="Проверка соответствия наименования норматива",
    stage=STAGE,
    group=GROUP,
)
def base_03_13_norm_name(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, item, db_norm in _iter_matched_norms(package):
        exp_name = str(db_norm.get("name") or "").strip()
        act_name = str(item.get("name") or "").strip()
        if exp_name and act_name and norm_text(act_name) != norm_text(exp_name):
            lsr_fn = lsr.get("filename", "")
            lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()
            issues.append(
                AuditIssue(
                    rule_code="BASE-03-13",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position=pos,
                    check_name="Проверка соответствия наименования норматива",
                    description=(
                        f"Наименование расценки {code} в позиции {pos} ЛСР ({lsr_num}) "
                        f"отличается от наименования в эталонной базе ФСНБ."
                    ),
                    expected=exp_name,
                    actual=act_name,
                    severity="Замечание",
                )
            )
    return issues


@register_rule(
    code="BASE-03-14",
    name="Проверка соответствия наименования ресурса в составе норматива",
    stage=STAGE,
    group=GROUP,
)
def base_03_14_resource_name(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            pos = str(item.get("num", ""))
            for res in item.get("resources") or []:
                raw_r_code = str(res.get("code") or "").strip()
                act_name = str(res.get("name") or "").strip()
                if not raw_r_code or not act_name or raw_r_code.upper().startswith(NON_BASE_PREFIXES):
                    continue
                if re.match(r"^(?:1|2|3|4)-\d{3}-\d+$", _clean_subres_code(res)) or re.match(r"^\d{2}\.\d+\.\d{2}\.\d{2}$", _clean_subres_code(res)):
                    continue               
                db_res = lookup_resource_for_code(lsr, raw_r_code)
                if not db_res or not db_res.get("name"):
                    continue
                exp_name = str(db_res["name"]).strip()
                if norm_text(act_name) != norm_text(exp_name):
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-03-14",
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Проверка соответствия наименования ресурса в составе норматива",
                            description=(
                                f"Наименование ресурса «{raw_r_code}» в позиции {pos} ЛСР ({lsr_num}) "
                                f"не соответствует эталонному наименованию в СНБ."
                            ),
                            expected=exp_name,
                            actual=act_name,
                            severity="Замечание",
                        )
                    )
    return issues


@register_rule(
    code="BASE-03-15",
    name="Проверка стоимости материалов на единицу измерителя единичной расценки",
    stage=STAGE,
    group=GROUP,
)
def base_03_15_mat_unit_price(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_unit_metric(
        package,
        rule_code="BASE-03-15",
        check_name="Проверка стоимости материалов на единицу измерителя единичной расценки",
        xml_key="unit_mat",
        db_keys=("unit_mat", "materials"),
        unit_label="руб.",
    )


@register_rule(
    code="BASE-03-16",
    name="Проверка стоимости эксплуатации машин и механизмов на единицу измерителя единичной расценки",
    stage=STAGE,
    group=GROUP,
)
def base_03_16_em_unit_price(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_unit_metric(
        package,
        rule_code="BASE-03-16",
        check_name="Проверка стоимости эксплуатации машин и механизмов на единицу измерителя единичной расценки",
        xml_key="unit_em",
        db_keys=("unit_em", "machines"),
        unit_label="руб.",
    )
