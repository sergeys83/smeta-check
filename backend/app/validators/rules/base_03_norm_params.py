import re
from typing import Dict, List, Optional, Tuple
from app.validators.engine import register_rule, AuditIssue
from app.services.fsnb_service import find_norm, find_resource

STAGE = "Сверка с Базой"
GROUP = "Проверка параметров сметных нормативов (ГЭСН, ФЕР)"

PRICE_TOLERANCE = 0.02
QTY_REL_TOLERANCE = 1e-4
NON_BASE_PREFIXES = ("ТЦ_", "ТЦ-", "КА_", "ПРАЙС", "СЧЕТ", "КП", "ПЕРЕВОЗ", "ПГ_")


def _norm_text(s: Optional[str]) -> str:
    return re.sub(r"\s+", " ", str(s or "").lower().replace("\xa0", " ").replace("ё", "е")).strip()


def _norm_unit(u: Optional[str]) -> str:
    return _norm_text(u).rstrip(".")


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _split_prefix_and_code(raw_code: str) -> Tuple[Optional[str], str]:
    c = raw_code.strip()
    if not c:
        return None, ""
    m = re.match(
        r"^(ГЭСНмр|ГЭСНп|ГЭСНм|ГЭСНр|ГЭСН|ФЕРмр|ФЕРп|ФЕРм|ФЕРр|ФЕР|ФСБЦ|ФСЭМ|ФССЦпг|ФССЦ|ТСЭМ|ТССЦ)[\s\-_:]+(.+)$",
        c,
        re.IGNORECASE,
    )
    if m:
        return m.group(1), m.group(2).strip()
    return None, c


def _detect_base_year(lsr: dict, prefix: Optional[str]) -> str:
    snb_type = str(lsr.get("snb_type") or lsr.get("snb_name") or "").upper()
    method = str(lsr.get("method") or "").upper()
    pref_u = (prefix or "").upper()
    if "2020" in snb_type or method == "БИМ" or pref_u.startswith(("ФЕР", "ФССЦ", "ФСЭМ")):
        return "2020"
    return "2022"


def _enrich_labor_from_resources(db_norm: dict) -> dict:
    """Дополняет нормы затрат труда ЗТ (1-*) и ЗТМ (2-*) из состава ресурсов для ФСНБ-2022."""
    res_list = db_norm.get("resources") or []
    if not res_list:
        return db_norm
    if "unit_zt" not in db_norm or db_norm["unit_zt"] is None:
        zt_sum = sum(
            _flt(r.get("quantity"))
            for r in res_list
            if str(r.get("res_code") or "").strip().startswith("1-")
        )
        if zt_sum > 0:
            db_norm["unit_zt"] = zt_sum
    if "unit_ztm" not in db_norm or db_norm["unit_ztm"] is None:
        ztm_sum = sum(
            _flt(r.get("quantity"))
            for r in res_list
            if str(r.get("res_code") or "").strip().startswith("2-")
        )
        if ztm_sum > 0:
            db_norm["unit_ztm"] = ztm_sum
    return db_norm


def _lookup_item_norm(lsr: dict, item: dict) -> Optional[dict]:
    raw_code = str(item.get("code") or "").strip()
    if not raw_code or raw_code.upper().startswith(NON_BASE_PREFIXES):
        return None
    prefix, clean_code = _split_prefix_and_code(raw_code)
    if not clean_code:
        return None
    base_year = _detect_base_year(lsr, prefix)
    supplement = str(lsr.get("snb_addon") or "").strip() or None

    db_norm = find_norm(clean_code, code_prefix=prefix, supplement=supplement, base_year=base_year)
    if db_norm is None and prefix:
        db_norm = find_norm(clean_code, code_prefix=None, supplement=supplement, base_year=base_year)
    if db_norm is not None:
        _enrich_labor_from_resources(db_norm)
    return db_norm


def _iter_matched_norms(package: dict):
    for lsr in package.get("ЛСР", []):
        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue
            db_norm = _lookup_item_norm(lsr, item)
            if db_norm is not None:
                yield lsr, item, db_norm


def _differs(actual: float, expected: float, abs_tol: float = PRICE_TOLERANCE) -> bool:
    return abs(actual - expected) > abs_tol


def _qty_differs(actual: float, expected: float) -> bool:
    tol = max(1e-5, abs(expected) * QTY_REL_TOLERANCE)
    return abs(actual - expected) > tol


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

        for item in lsr.get("items", []):
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()
            resources = item.get("resources") or []

            has_open_res = any(
                bool(
                    r.get("is_open")
                    or r.get("is_unaccounted")
                    or re.match(r"^\d{2}\.\d+\.\d{2}\.\d{2}$", str(r.get("code") or "").strip())
                )
                for r in resources
            )
            xml_marked_open = bool(item.get("is_open"))

            if has_open_res and not xml_marked_open:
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
                            f"Позиция {pos} ({code}) содержит неучтенные/открытые ресурсы по группе КСР, "
                            f"но в структуре XML-файла не помечена как «открытая»."
                        ),
                        expected="Признак открытой позиции в XML",
                        actual="Позиция оформлена как закрытая",
                        severity="Ошибка",
                    )
                )

            db_norm = _lookup_item_norm(lsr, item)
            if db_norm is not None:
                db_is_open = any(int(r.get("is_abstract") or 0) == 1 for r in (db_norm.get("resources") or []))
                if db_is_open != (xml_marked_open or has_open_res):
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
                            actual="Открытая" if (xml_marked_open or has_open_res) else "Закрытая",
                            severity="Ошибка",
                        )
                    )
    return issues


@register_rule(
    code="BASE-03-02",
    name="Некорректный состав ресурсов норматива",
    stage=STAGE,
    group=GROUP,
)
def base_03_02_resource_composition(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, item, db_norm in _iter_matched_norms(package):
        db_res_list = db_norm.get("resources") or []
        if not db_res_list:
            continue

        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        pos = str(item.get("num", ""))
        code = str(item.get("code") or "").strip()

        xml_res_codes = {
            str(r.get("code") or "").strip()
            for r in (item.get("resources") or [])
            if str(r.get("code") or "").strip()
        }
        db_res_codes = {
            str(r.get("res_code") or "").strip()
            for r in db_res_list
            if str(r.get("res_code") or "").strip() and int(r.get("is_abstract") or 0) == 0
        }

        missing = sorted(db_res_codes - xml_res_codes)
        if missing:
            issues.append(
                AuditIssue(
                    rule_code="BASE-03-02",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position=pos,
                    check_name="Некорректный состав ресурсов норматива",
                    description=(
                        f"В позиции {pos} ({code}) ЛСР ({lsr_num}) состав ресурсов не соответствует ФСНБ: "
                        f"отсутствуют обязательные ресурсы ({', '.join(missing[:5])})."
                    ),
                    expected=", ".join(sorted(db_res_codes)[:6]),
                    actual=", ".join(sorted(xml_res_codes)[:6]) or "Ресурсы не указаны",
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

        expected_val = _flt(db_norm[db_key])
        actual_val = _flt(item.get(xml_key))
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
            str(r.get("res_code") or "").strip(): r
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
            r_code = str(res.get("code") or "").strip()
            r_qty = _flt(res.get("qty_per_unit") or res.get("norm_qty"))
            is_excluded = bool(res.get("is_excluded")) or r_qty < 0
            if is_excluded and r_code not in db_res_map:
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
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) выполнено исключение ресурса «{r_code}», "
                            f"который изначально отсутствует в составе эталонного норматива ФСНБ."
                        ),
                        expected="Исключение ресурса, входящего в состав расценки",
                        actual=f"Исключен посторонний код {r_code}",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="BASE-03-09",
    name="Проверка наличия кода ресурса в составе норматива",
    stage=STAGE,
    group=GROUP,
)
def base_03_09_resource_code_presence(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        supplement = str(lsr.get("snb_addon") or "").strip() or None
        base_year = _detect_base_year(lsr, None)

        for item in lsr.get("items", []):
            pos = str(item.get("num", ""))
            for res in item.get("resources") or []:
                raw_r_code = str(res.get("code") or "").strip()
                if not raw_r_code or raw_r_code.upper().startswith(NON_BASE_PREFIXES):
                    continue
                if re.match(r"^\d{2}\.\d+\.\d{2}\.\d{2}$", raw_r_code):
                    continue
                _, clean_r_code = _split_prefix_and_code(raw_r_code)
                db_res = find_resource(clean_r_code, supplement=supplement, base_year=base_year)
                if db_res is None:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-03-09",
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Проверка наличия кода ресурса в составе норматива",
                            description=(
                                f"Код ресурса «{raw_r_code}» в позиции {pos} ЛСР ({lsr_num}) "
                                f"не найден в ФСБЦ / ФССЦ / ФСЭМ выбранной редакции ФСНБ-{base_year}."
                            ),
                            expected=f"Наличие кода {raw_r_code} в базе ресурсов",
                            actual="Код ресурса отсутствует в СНБ",
                            severity="Ошибка",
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
            str(r.get("res_code") or "").strip(): r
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
            r_code = str(res.get("code") or "").strip()
            db_res = db_res_map.get(r_code)
            if not db_res or db_res.get("quantity") in (None, ""):
                continue

            exp_qty = _flt(db_res["quantity"])
            act_qty = _flt(res.get("base_qty_per_unit") or res.get("qty_per_unit") or res.get("norm_qty"))
            if exp_qty == 0.0 and act_qty == 0.0:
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
        supplement = str(lsr.get("snb_addon") or "").strip() or None
        base_year = _detect_base_year(lsr, None)

        for item in lsr.get("items", []):
            pos = str(item.get("num", ""))
            for res in item.get("resources") or []:
                raw_r_code = str(res.get("code") or "").strip()
                act_unit = str(res.get("unit") or "").strip()
                if not raw_r_code or not act_unit or raw_r_code.upper().startswith(NON_BASE_PREFIXES):
                    continue
                _, clean_r_code = _split_prefix_and_code(raw_r_code)
                db_res = find_resource(clean_r_code, supplement=supplement, base_year=base_year)
                if not db_res or not db_res.get("unit"):
                    continue
                exp_unit = str(db_res["unit"]).strip()
                if _norm_unit(act_unit) != _norm_unit(exp_unit):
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
        if exp_unit and act_unit and _norm_unit(act_unit) != _norm_unit(exp_unit):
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
        if exp_name and act_name and _norm_text(act_name) != _norm_text(exp_name):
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
        supplement = str(lsr.get("snb_addon") or "").strip() or None
        base_year = _detect_base_year(lsr, None)

        for item in lsr.get("items", []):
            pos = str(item.get("num", ""))
            for res in item.get("resources") or []:
                raw_r_code = str(res.get("code") or "").strip()
                act_name = str(res.get("name") or "").strip()
                if not raw_r_code or not act_name or raw_r_code.upper().startswith(NON_BASE_PREFIXES):
                    continue
                _, clean_r_code = _split_prefix_and_code(raw_r_code)
                db_res = find_resource(clean_r_code, supplement=supplement, base_year=base_year)
                if not db_res or not db_res.get("name"):
                    continue
                exp_name = str(db_res["name"]).strip()
                if _norm_text(act_name) != _norm_text(exp_name):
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
