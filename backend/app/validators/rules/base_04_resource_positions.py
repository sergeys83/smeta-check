import re
from typing import List, Optional, Tuple
from app.validators.engine import register_rule, AuditIssue
from app.services.fsnb_service import find_resource

STAGE = "Сверка с Базой"
GROUP = "Проверка параметров ресурсных позиций ЛСР"

PRICE_TOLERANCE = 0.02
QTY_REL_TOLERANCE = 1e-4

EXTERNAL_RES_PREFIXES = ("ТЦ_", "ТЦ-", "КА_", "ПРАЙС", "СЧЕТ", "КП")
SPECIAL_PREFIXES = ("ФССЦПГ", "ТССЦПГ", "ПЕРЕВОЗ", "ПГ_", "ПГ-", "ОССЦЖ", "ОССПЖ", "ОСЭМЖ", "ОСОЦЖО")
MACHINIST_CODE_RE = re.compile(r"^(?:ФСБЦ-|ФССЦ-|ТСЭМ-|ФСЭМ-)?4-(?:100-\d{3}|\d+-\d+)$", re.IGNORECASE)

TC_CODE_RE = re.compile(
    r"^ТЦ_"
    r"\d{2}\.\d+\.\d{2}\.\d{2}_"
    r"\d{2}_"
    r"(?:\d{10,12}|[A-Za-z0-9\-]{4,20})_"
    r"\d{2}\.\d{2}\.\d{4}_"
    r"(?:01-1|01|02)_"
    r"\d+(?:[\.\-]\d+)*$",
    re.IGNORECASE,
)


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
        r"^(ФСБЦ|ФСЭМ|ФССЦпг|ФССЦ|ТССЦпг|ТСЭМ|ТССЦ|ОССЦЖ|ОССПЖ|ОСЭМЖ|ОСОЦЖо)[\s\-_:]+(.+)$",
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


def _is_external_resource(raw_code: str) -> bool:
    return raw_code.strip().upper().startswith(EXTERNAL_RES_PREFIXES)


def _is_special_resource(item: dict) -> bool:
    raw_code = str(item.get("code") or "").strip().upper()
    pref = str(item.get("prefix") or "").strip().upper()
    res_type = str(item.get("res_type") or "").strip()
    work_type = str(item.get("work_type") or "").strip()
    if pref in SPECIAL_PREFIXES or raw_code.startswith(SPECIAL_PREFIXES):
        return True
    if res_type == "Transport" or work_type == "Перевозка":
        return True
    return False


def _iter_resource_items(package: dict):
    """Итератор по отдельным ресурсным позициям ЛСР."""
    for lsr in package.get("ЛСР", []):
        for item in lsr.get("items", []):
            if item.get("is_work", True):
                continue
            yield lsr, item


def _lookup_snb_resource(lsr: dict, item: dict) -> Optional[dict]:
    raw_code = str(item.get("code") or "").strip()
    if not raw_code or _is_external_resource(raw_code) or _is_special_resource(item):
        return None
    prefix, clean_code = _split_prefix_and_code(raw_code)
    if not clean_code:
        return None
    base_year = _detect_base_year(lsr, prefix)
    supplement = str(lsr.get("snb_addon") or "").strip() or None
    return find_resource(clean_code, supplement=supplement, base_year=base_year)


@register_rule(
    code="BASE-04-01",
    name="Проверка кода среднего разряда машиниста в ресурсе (машины и механизмы)",
    stage=STAGE,
    group=GROUP,
)
def base_04_01_machinist_grade_code(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, item in _iter_resource_items(package):
        if item.get("res_type") != "Machine":
            continue
        mach = item.get("machinist")
        if not mach:
            continue

        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        pos = str(item.get("num", ""))
        r_code = str(item.get("code") or "").strip()
        m_code = str(mach.get("code") or "").strip()
        grade = _flt(mach.get("grade"))

        if not m_code or not MACHINIST_CODE_RE.match(m_code):
            issues.append(
                AuditIssue(
                    rule_code="BASE-04-01",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position=pos,
                    check_name="Проверка кода среднего разряда машиниста в ресурсе (машины и механизмы)",
                    description=(
                        f"В ресурсной позиции {pos} ({r_code}) ЛСР ({lsr_num}) указан некорректный "
                        f"шифр среднего разряда машиниста «{m_code or 'не указан'}»."
                    ),
                    expected="Код оплаты труда машиниста вида 4-100-0XX",
                    actual=m_code or "Код не указан",
                    severity="Ошибка",
                )
            )
            continue

        if grade > 0:
            expected_suffix = f"{int(round(grade * 10)):03d}"
            clean_m = m_code.split("-")[-1] if m_code.startswith("4-100-") else ""
            if clean_m and clean_m != expected_suffix:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-04-01",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка кода среднего разряда машиниста в ресурсе (машины и механизмы)",
                        description=(
                            f"В ресурсной позиции {pos} ({r_code}) ЛСР ({lsr_num}) код машиниста «{m_code}» "
                            f"не соответствует указанному среднему разряду ({grade:g})."
                        ),
                        expected=f"4-100-{expected_suffix}",
                        actual=m_code,
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="BASE-04-02",
    name="Проверка наличия в ФСБЦ (ФССЦ) кода ресурса",
    stage=STAGE,
    group=GROUP,
)
def base_04_02_resource_code_in_fsbc(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, item in _iter_resource_items(package):
        raw_code = str(item.get("code") or "").strip()
        if not raw_code or _is_external_resource(raw_code) or _is_special_resource(item):
            continue

        prefix, clean_code = _split_prefix_and_code(raw_code)
        if not clean_code:
            continue

        base_year = _detect_base_year(lsr, prefix)
        supplement = str(lsr.get("snb_addon") or "").strip() or None
        db_res = find_resource(clean_code, supplement=supplement, base_year=base_year)

        if db_res is None:
            lsr_fn = lsr.get("filename", "")
            lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
            pos = str(item.get("num", ""))
            catalog_label = "ФССЦ / ФСЭМ" if base_year == "2020" else "ФСБЦ / ФСЭМ"
            issues.append(
                AuditIssue(
                    rule_code="BASE-04-02",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position=pos,
                    check_name="Проверка наличия в ФСБЦ (ФССЦ) кода ресурса",
                    description=(
                        f"Код ресурса «{raw_code}» в позиции {pos} ЛСР ({lsr_num}) "
                        f"отсутствует в {catalog_label} выбранной редакции ФСНБ-{base_year}."
                    ),
                    expected=f"Наличие кода {raw_code} в {catalog_label}",
                    actual="Код ресурса не найден в СНБ",
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(
    code="BASE-04-03",
    name="Проверка наличия машиниста в ресурсе (машины и механизмы)",
    stage=STAGE,
    group=GROUP,
)
def base_04_03_machinist_presence(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, item in _iter_resource_items(package):
        if item.get("res_type") != "Machine":
            continue

        db_res = _lookup_snb_resource(lsr, item)
        if db_res is None:
            continue

        salary_mach = _flt(db_res.get("salary_mach"))
        has_machinist = item.get("machinist") is not None

        if salary_mach > 0 and not has_machinist:
            lsr_fn = lsr.get("filename", "")
            lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
            pos = str(item.get("num", ""))
            raw_code = str(item.get("code") or "").strip()
            issues.append(
                AuditIssue(
                    rule_code="BASE-04-03",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position=pos,
                    check_name="Проверка наличия машиниста в ресурсе (машины и механизмы)",
                    description=(
                        f"Для машины «{raw_code}» в позиции {pos} ЛСР ({lsr_num}) по данным ФСНБ "
                        f"предусмотрена оплата труда машинистов ({salary_mach:.2f} руб./маш.-ч), "
                        f"но в структуре позиции отсутствует блок <Machinist>."
                    ),
                    expected="Наличие сведений о машинисте в составе машины",
                    actual="Машинист не указан",
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(
    code="BASE-04-04",
    name="Проверка наличия особых видов ресурсов и нормативов",
    stage=STAGE,
    group=GROUP,
)
def base_04_04_special_resources(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, item in _iter_resource_items(package):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        pos = str(item.get("num", ""))
        raw_code = str(item.get("code") or "").strip()
        pref = str(item.get("prefix") or "").strip().upper()
        res_type = str(item.get("res_type") or "").strip()
        work_type = str(item.get("work_type") or "").strip()
        summary_type = str(item.get("summary_type") or "").strip()

        if raw_code.upper().startswith("ТЦ_"):
            if not TC_CODE_RE.match(raw_code):
                issues.append(
                    AuditIssue(
                        rule_code="BASE-04-04",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка наличия особых видов ресурсов и нормативов",
                        description=(
                            f"Шифр ресурса по конъюнктурному анализу «{raw_code}» в позиции {pos} "
                            f"ЛСР ({lsr_num}) не соответствует структуре шифра по п. 23 Методики № 421/пр."
                        ),
                        expected="ТЦ_<КСР (4 группы)>_<регион>_<ИНН>_<ДД.ММ.ГГГГ>_<01|01-1|02>_<№ п/п>",
                        actual=raw_code,
                        severity="Замечание",
                    )
                )

        if pref in ("ФССЦПГ", "ТССЦПГ") or raw_code.upper().startswith(("ФССЦПГ", "ТССЦПГ", "ПЕРЕВОЗ")):
            if work_type and work_type != "Перевозка" and res_type != "Transport":
                issues.append(
                    AuditIssue(
                        rule_code="BASE-04-04",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка наличия особых видов ресурсов и нормативов",
                        description=(
                            f"Позиция перевозки «{raw_code}» (поз. {pos}) в ЛСР ({lsr_num}) отнесена "
                            f"к виду работ «{work_type}» вместо «Перевозка»."
                        ),
                        expected="WorkType = Перевозка",
                        actual=f"WorkType = {work_type}",
                        severity="Замечание",
                    )
                )

        if res_type == "Equipment":
            if summary_type and summary_type != "Оборудование":
                issues.append(
                    AuditIssue(
                        rule_code="BASE-04-04",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка наличия особых видов ресурсов и нормативов",
                        description=(
                            f"Позиция оборудования «{raw_code}» (поз. {pos}) в ЛСР ({lsr_num}) отнесена "
                            f"к графе объектной сметы «{summary_type}» вместо «Оборудование»."
                        ),
                        expected="SummaryType = Оборудование",
                        actual=f"SummaryType = {summary_type}",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="BASE-04-05",
    name="Проверка расхода машиниста в ресурсе (машины и механизмы)",
    stage=STAGE,
    group=GROUP,
)
def base_04_05_machinist_consumption(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, item in _iter_resource_items(package):
        if item.get("res_type") != "Machine":
            continue
        mach = item.get("machinist")
        if not mach:
            continue

        m_qty_unit = _flt(mach.get("qty_per_unit"))
        m_qty_total = _flt(mach.get("qty_total"))
        m_count = _flt(mach.get("count"))
        mach_qty_unit = _flt(item.get("qty_per_unit"))
        mach_qty_total = _flt(item.get("qty"))

        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        pos = str(item.get("num", ""))
        raw_code = str(item.get("code") or "").strip()

        if m_count > 0 and mach_qty_unit > 0 and m_qty_unit > 0:
            expected_unit = mach_qty_unit * m_count
            tol = max(1e-5, abs(expected_unit) * QTY_REL_TOLERANCE)
            if abs(m_qty_unit - expected_unit) > tol:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-04-05",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расхода машиниста в ресурсе (машины и механизмы)",
                        description=(
                            f"В позиции {pos} ({raw_code}) ЛСР ({lsr_num}) расход труда машиниста "
                            f"на единицу измерения не равен произведению расхода машины и числа машинистов ({int(m_count)} чел.)."
                        ),
                        expected=f"{expected_unit:.5f} чел.-ч",
                        actual=f"{m_qty_unit:.5f} чел.-ч",
                        severity="Ошибка",
                    )
                )
        elif mach_qty_total > 0 and m_qty_total > 0:
            if m_qty_total + 1e-5 < mach_qty_total:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-04-05",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расхода машиниста в ресурсе (машины и механизмы)",
                        description=(
                            f"В позиции {pos} ({raw_code}) ЛСР ({lsr_num}) итоговые затраты труда машиниста "
                            f"меньше времени работы самой машины."
                        ),
                        expected=f"Не менее {mach_qty_total:.5f} чел.-ч",
                        actual=f"{m_qty_total:.5f} чел.-ч",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="BASE-04-06",
    name="Проверка соответствия единицы измерения ресурса",
    stage=STAGE,
    group=GROUP,
)
def base_04_06_resource_unit(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, item in _iter_resource_items(package):
        act_unit = str(item.get("unit") or "").strip()
        if not act_unit:
            continue

        db_res = _lookup_snb_resource(lsr, item)
        if not db_res or not db_res.get("unit"):
            continue

        exp_unit = str(db_res["unit"]).strip()
        if _norm_unit(act_unit) != _norm_unit(exp_unit):
            lsr_fn = lsr.get("filename", "")
            lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
            pos = str(item.get("num", ""))
            raw_code = str(item.get("code") or "").strip()
            issues.append(
                AuditIssue(
                    rule_code="BASE-04-06",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position=pos,
                    check_name="Проверка соответствия единицы измерения ресурса",
                    description=(
                        f"Единица измерения ресурса «{raw_code}» в позиции {pos} ЛСР ({lsr_num}) "
                        f"не соответствует единице измерения в ФСНБ."
                    ),
                    expected=exp_unit,
                    actual=act_unit,
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(
    code="BASE-04-07",
    name="Проверка соответствия наименования ресурса",
    stage=STAGE,
    group=GROUP,
)
def base_04_07_resource_name(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, item in _iter_resource_items(package):
        act_name = str(item.get("name") or "").strip()
        if not act_name:
            continue

        db_res = _lookup_snb_resource(lsr, item)
        if not db_res or not db_res.get("name"):
            continue

        exp_name = str(db_res["name"]).strip()
        if _norm_text(act_name) != _norm_text(exp_name):
            lsr_fn = lsr.get("filename", "")
            lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
            pos = str(item.get("num", ""))
            raw_code = str(item.get("code") or "").strip()
            issues.append(
                AuditIssue(
                    rule_code="BASE-04-07",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position=pos,
                    check_name="Проверка соответствия наименования ресурса",
                    description=(
                        f"Наименование ресурса «{raw_code}» в позиции {pos} ЛСР ({lsr_num}) "
                        f"не соответствует эталонному наименованию в ФСНБ."
                    ),
                    expected=exp_name,
                    actual=act_name,
                    severity="Замечание",
                )
            )
    return issues


@register_rule(
    code="BASE-04-08",
    name="Проверка соответствия цены ресурса за единицу измерения в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def base_04_08_resource_base_unit_price(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, item in _iter_resource_items(package):
        db_res = _lookup_snb_resource(lsr, item)
        if not db_res or db_res.get("price_base") in (None, ""):
            continue

        expected_price = _flt(db_res.get("price_base"))
        actual_price = _flt(item.get("price_base_unit"))

        if actual_price == 0.0:
            qty = _flt(item.get("qty"))
            tot_base = _flt(item.get("total_base"))
            if qty > 0 and tot_base > 0:
                actual_price = tot_base / qty

        if actual_price == 0.0:
            continue

        if expected_price > 0 and abs(actual_price - expected_price) > PRICE_TOLERANCE:
            lsr_fn = lsr.get("filename", "")
            lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
            pos = str(item.get("num", ""))
            raw_code = str(item.get("code") or "").strip()
            issues.append(
                AuditIssue(
                    rule_code="BASE-04-08",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position=pos,
                    check_name="Проверка соответствия цены ресурса за единицу измерения в базисном уровне цен",
                    description=(
                        f"Базисная сметная цена за единицу измерения ресурса «{raw_code}» в позиции {pos} "
                        f"ЛСР ({lsr_num}) отличается от эталонного значения в ФСНБ."
                    ),
                    expected=f"{expected_price:.2f} руб.",
                    actual=f"{actual_price:.2f} руб.",
                    severity="Ошибка",
                )
            )
    return issues
