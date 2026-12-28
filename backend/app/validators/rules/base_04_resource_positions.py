import re
from typing import List, Optional
from app.validators.engine import register_rule, AuditIssue
from app.validators.rules.snb_helpers import (
    NON_BASE_PREFIXES,
    detect_base_year,
    flt,
    lookup_resource_for_code,
    norm_text,
    norm_unit,
    split_prefix_and_code,
)

STAGE = "Этап 1. Аудит нормативной базы и состава сметных позиций"
GROUP = "Аудит отдельных ресурсных строк (материалы, машины, перевозка, КАЦ)"

PRICE_TOLERANCE = 0.02
QTY_REL_TOLERANCE = 1e-4

SPECIAL_PREFIXES = ("ФССЦПГ", "ТССЦПГ", "ПЕРЕВОЗ", "ПГ_", "ПГ-", "ОССЦЖ", "ОССПЖ", "ОСЭМЖ", "ОСОЦЖО")
MACHINIST_CODE_RE = re.compile(r"^4-100-\d{3}$")

TC_CODE_RE = re.compile(
    r"^ТЦ_(?:"
    r"(?:\d{2}\.\d+\.\d{2}\.\d{2}(?:-\d{4})?|\d{3})_"
    r"\d{2}_"
    r"(?:\d{10,12}|[A-Za-z0-9\-]{4,20})_"
    r"\d{2}\.\d{2}\.\d{4}_"
    r"(?:01-1|01|02)_"
    r"\d+(?:[\.\-]\d+)*"
    r"|\d{2}_(?:\d{10,12}|[A-Za-z0-9\-]{4,20})_\d{2}\.\d{2}\.\d{4}_\d+(?:[\.\-]\d+)*"
    r"|ФСБЦ-[\d\.\-]+_\d+(?:[\.\-]\d+)*"
    r")$",
    re.IGNORECASE,
)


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
    if not raw_code or _is_special_resource(item):
        return None
    return lookup_resource_for_code(lsr, raw_code)


@register_rule(
    code="BASE-04-01",
    name="Соответствие шифра оплаты труда разряду машиниста (4-100-0XX)",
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
        grade = flt(mach.get("grade"))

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
                    check_name="Соответствие шифра оплаты труда разряду машиниста (4-100-0XX)",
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
                        check_name="Соответствие шифра оплаты труда разряду машиниста (4-100-0XX)",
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
    name="Поиск кода ресурса в сборниках ФСБЦ / ФСЭМ (ФССЦ)",
    stage=STAGE,
    group=GROUP,
)
def base_04_02_resource_code_in_fsbc(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, item in _iter_resource_items(package):
        raw_code = str(item.get("code") or "").strip()
        if not raw_code or raw_code.upper().startswith(NON_BASE_PREFIXES) or _is_special_resource(item):
            continue

        prefix, clean_code = split_prefix_and_code(raw_code)
        if not clean_code:
            continue

        db_res = lookup_resource_for_code(lsr, raw_code)
        if db_res is None:
            lsr_fn = lsr.get("filename", "")
            lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
            pos = str(item.get("num", ""))
            base_year = detect_base_year(lsr, prefix)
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
                    check_name="Поиск кода ресурса в сборниках ФСБЦ / ФСЭМ (ФССЦ)",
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
    name="Контроль заполнения блока машиниста для строительных машин",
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

        salary_mach = flt(db_res.get("salary_mach"))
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
                    check_name="Контроль заполнения блока машиниста для строительных машин",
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
    name="Контроль шифров КАЦ (п. 23 Методики № 421/пр) и видов работ ресурсов",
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
                        check_name="Контроль шифров КАЦ (п. 23 Методики № 421/пр) и видов работ ресурсов",
                        description=(
                            f"Шифр ресурса по конъюнктурному анализу «{raw_code}» в позиции {pos} "
                            f"ЛСР ({lsr_num}) не соответствует структуре шифра по п. 23 Методики № 421/пр."
                        ),
                        expected="ТЦ_<КСР (4 группы)>_<регион>_<ИНН>_<ДД.ММ.ГГГГ>_<01|01-1|02>_<№ п/п>",
                        actual=raw_code,
                        severity="Замечание",
                    )
                )

        # В XSD БИМ 3.01 у самостоятельных строк перевозки <Transport> штатно указан WorkType='Строительные',
        # поэтому не считаем это несоответствием вида работ.
        if (pref in ("ФССЦПГ", "ТССЦПГ") or raw_code.upper().startswith(("ФССЦПГ", "ТССЦПГ", "ПЕРЕВОЗ"))) and res_type != "Transport":
            if work_type and work_type != "Перевозка":
                issues.append(
                    AuditIssue(
                        rule_code="BASE-04-04",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Контроль шифров КАЦ (п. 23 Методики № 421/пр) и видов работ ресурсов",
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
                        check_name="Контроль шифров КАЦ (п. 23 Методики № 421/пр) и видов работ ресурсов",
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
    name="Сверка трудозатрат машиниста со временем работы машины",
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

        m_qty_unit = flt(mach.get("qty_per_unit"))
        m_qty_total = flt(mach.get("qty_total"))
        m_count = flt(mach.get("count"))
        mach_qty_unit = flt(item.get("qty_per_unit"))
        mach_qty_total = flt(item.get("qty"))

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
                        check_name="Сверка трудозатрат машиниста со временем работы машины",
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
                        check_name="Сверка трудозатрат машиниста со временем работы машины",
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
    name="Сверка единицы измерения ресурсной строки со сборником ФСБЦ/ФССЦ",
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
        if norm_unit(act_unit) != norm_unit(exp_unit):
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
                    check_name="Сверка единицы измерения ресурсной строки со сборником ФСБЦ/ФССЦ",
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
    name="Контроль наименования ресурсной строки по сборнику ФСБЦ/ФССЦ",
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
        if norm_text(act_name) != norm_text(exp_name):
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
                    check_name="Контроль наименования ресурсной строки по сборнику ФСБЦ/ФССЦ",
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
    name="Сверка базисной цены ресурса со сборником ФСБЦ (ФССЦ)",
    stage=STAGE,
    group=GROUP,
)
def base_04_08_resource_base_unit_price(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, item in _iter_resource_items(package):
        db_res = _lookup_snb_resource(lsr, item)
        if not db_res or db_res.get("price_base") in (None, ""):
            continue

        expected_price = flt(db_res.get("price_base"))
        actual_price = flt(item.get("price_base_unit"))

        if actual_price == 0.0:
            qty = flt(item.get("qty"))
            tot_base = flt(item.get("total_base"))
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
                    check_name="Сверка базисной цены ресурса со сборником ФСБЦ (ФССЦ)",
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
