"""
Модуль проверки соответствия методическим рекомендациям
(Этап 3. Проверка расчетов -> Проверка соответствия методическим рекомендациям).

РЕАЛИЗОВАНО В ЭТОМ ФАЙЛЕ (7 проверок без внешних справочных таблиц):
- CALC-13-01: В ЛСР включены недопустимые расценки (смешивание баз ФЕР/ТЕР в сметах РИМ/ФСНБ-2022 и наоборот)
- CALC-13-02: Проверка допустимости применения коэффициентов к затратам на перевозку (запрет поправок Прил. 10 / демонтажа на перевозку по п. 63 Методики № 421/пр)
- CALC-13-03: Проверка множественного применения коэффициентов при демонтаже (запрет одновременного применения нескольких демонтажных поправок по п. 3.3.1 Методики № 571/пр)
- CALC-13-04: Проверка одновременного применения поправок на капремонт и демонтаж (запрет одновременного применения п. 586 Методики № 421/пр и демонтажа)
- CALC-13-05: Проверка применения поправок, предусмотренных методикой 571 (запрет демонтажных поправок 571/пр к сборникам ремонтно-строительных работ ГЭСНр/ФЕРр)
- CALC-13-06: Проверка применения поправок, предусмотренных методикой 648 (запрет ссылок на 648/пр в сметах РИМ / ФСНБ-2022)
- CALC-13-07: Проверка условия (капитальный ремонт) применения коэффициентов к НР и СП (п. 586 Методики № 421/пр)

ОСТАЛОСЬ ДОБАВИТЬ ПОСЛЕ ЗАГРУЗКИ ТАБЛИЦ И МАТРИЦ МЕТОДИК (14 проверок):
1. CALC-13-08 — Проверка наличия коэффициентов поправок к НР для капремонта (п. 586 Методики № 421/пр)
   (требуется таблица исключений по сборникам ГЭСН/ФЕР, к которым коэффициент 0,9 не применяется).
2. CALC-13-09 — Проверка наличия коэффициентов поправок к СП для капремонта (п. 586 Методики № 421/пр)
   (требуется таблица исключений по сборникам ГЭСН/ФЕР, к которым коэффициент 0,85 не применяется).
3. CALC-13-10..13 — Проверка наличия коэффициентов поправок на капремонт (п. 586 Методики № 421/пр: 1,15 к ОТ и 1,25 к ЭМ/ЗТМ)
   (требуется перечень сборников-исключений и видов работ, на которые п. 586 не распространяется).
4. CALC-13-14..16 — Проверка допустимости применения коэффициентов к расценкам (нормам)
   (требуется реестр допустимых поправок по видам работ: строительные, монтажные, ПНР).
5. CALC-13-17 — Проверка применения коэффициентов к расходу кирпича 250x120x88 мм и раствора
   (требуется справочник таблиц кладки ГЭСН 08 с конкретными габаритами кирпича).
6. CALC-13-18..21 — Проверка условий применения коэффициентов, предусмотренных Прил. 10 (т. 1, т. 3, т. 5, т. 7 и снижение производительности)
   (требуется матрица совместимости пунктов Приложения 10 к Методике № 421/пр с таблицами ГЭСН и данными ПОС).
"""

import re
from typing import List, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 2. Математический и индексный аудит расчетов"
GROUP = "Соблюдение методических ограничений (Методики № 421/пр, № 571/пр, № 648/пр)"

TRANSPORT_PREFIXES = ("ФССЦПГ", "ТССЦПГ", "ПЕРЕВОЗ", "ПГ_", "ПГ-")
DISMANTLE_VALS = (0.5, 0.6, 0.7, 0.8)

def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0

def _is_dismantle_coef(row: dict) -> bool:
    reason = str(row.get("reason") or "").lower()
    name = str(row.get("name") or "").lower()
    txt = f"{reason} {name}"
    if "демонтаж" in txt or "разборк" in txt or "571/пр" in txt:
        vals = [_flt(v.get("value")) for v in (row.get("values") or [])]
        if any(any(abs(v - dv) <= 1e-3 for dv in DISMANTLE_VALS) for v in vals) or "демонтаж" in txt or "разборк" in txt:
            return True
    return False

def _is_cap_repair_586_coef(row: dict) -> bool:
    reason = str(row.get("reason") or "").lower()
    name = str(row.get("name") or "").lower()
    txt = f"{reason} {name}"
    if "586" in txt or "капитальн" in txt or "капремонт" in txt:
        return True
    vals = [_flt(v.get("value")) for v in (row.get("values") or [])]
    has_115_125 = any(abs(v - 1.15) <= 1e-3 or abs(v - 1.25) <= 1e-3 for v in vals)
    return has_115_125 and ("421/пр" in txt or "ремонт" in txt)

def _is_capital_repair_project(package: dict, lsr: dict) -> bool:
    """Определяет, относится ли объект/смета к капитальному ремонту (по ПЗ, заголовку ЛСР или имени файла)."""
    for pz in package.get("ПЗ сметная") or []:
        ctype = str(((pz.get("pz") or {}).get("object") or {}).get("construction_type") or "").lower()
        if "капитальн" in ctype or "капремонт" in ctype:
            return True
    header_txt = " ".join(
        str(lsr.get(k) or "") for k in ("name", "object_name", "construction_name", "filename")
    ).lower()
    return "капитальн" in header_txt or "капремонт" in header_txt or "кап.ремонт" in header_txt

# ==============================================================================
# CALC-13-01: В ЛСР включены недопустимые расценки
# ==============================================================================
@register_rule(
    code="CALC-13-01",
    name="Запрет применения ФЕР/ТЕР в сметах РИМ (ФСНБ-2022)",
    stage=STAGE,
    group=GROUP,
)
def calc_13_01_forbidden_norms_in_lsr(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет отсутствие смешивания несовместимых сметно-нормативных баз (ФЕР/ТЕР в РИМ 2022 и т.п.)."""
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР") or []:
        if not isinstance(lsr, dict):
            continue
        method = str(lsr.get("method") or "").upper()
        snb_name = str(lsr.get("snb_name") or "").upper()
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        is_2022_rim = method == "РИМ" or "2022" in snb_name or "1046/ПР" in snb_name

        for item in lsr.get("items") or []:
            if not isinstance(item, dict) or not item.get("is_work", True):
                continue
            code = str(item.get("code") or "").strip().upper()
            pref = str(item.get("prefix") or "").strip().upper()
            pos = str(item.get("num", ""))

            if is_2022_rim and (pref.startswith(("ФЕР", "ТЕР")) or code.startswith(("ФЕР", "ТЕР"))):
                issues.append(
                    AuditIssue(
                        rule_code="CALC-13-01",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Запрет применения ФЕР/ТЕР в сметах РИМ (ФСНБ-2022)",
                        description=(
                            f"В ЛСР ({lsr_num}), составленном ресурсно-индексным методом в базе ФСНБ-2022, "
                            f"в позиции {pos} применена недопустимая расценка ({code})."
                        ),
                        expected="Применение сметных норм ГЭСН (ФСНБ-2022)",
                        actual=code,
                        severity="Ошибка",
                    )
                )
    return issues

# ==============================================================================
# CALC-13-02: Проверка допустимости применения коэффициентов к затратам на перевозку
# ==============================================================================
@register_rule(
    code="CALC-13-02",
    name="Запрет начисления поправок на перевозку грузов (п. 63 Методики № 421/пр)",
    stage=STAGE,
    group=GROUP,
)
def calc_13_02_transport_coefficients_allowed(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет, что к затратам на перевозку не применены коэффициенты на условия работ (Прил. 10) и демонтаж."""
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР") or []:
        if not isinstance(lsr, dict):
            continue
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items") or []:
            if not isinstance(item, dict):
                continue
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()
            is_trans = (
                str(item.get("res_type") or "") == "Transport"
                or str(item.get("work_type") or "").lower() == "перевозка"
                or code.upper().startswith(TRANSPORT_PREFIXES)
            )
            if not is_trans:
                continue

            for row in item.get("coef_rows") or []:
                if not isinstance(row, dict):
                    continue
                reason = str(row.get("reason") or "").strip()
                name = str(row.get("name") or "").strip()
                txt = f"{reason} {name}".lower()
                if "прил.10" in txt or "прил. 10" in txt or _is_dismantle_coef(row) or _is_cap_repair_586_coef(row):
                    issues.append(
                        AuditIssue(
                            rule_code="CALC-13-02",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Запрет начисления поправок на перевозку грузов (п. 63 Методики № 421/пр)",
                            description=(
                                f"В позиции перевозки {pos} ({code}) ЛСР ({lsr_num}) применен недопустимый "
                                f"поправочный коэффициент: «{reason or name}»."
                            ),
                            expected="Без коэффициентов на условия производства работ / демонтаж / капремонт",
                            actual=reason or name,
                            severity="Ошибка",
                        )
                    )
    return issues

# ==============================================================================
# CALC-13-03: Проверка множественного применения коэффициентов при демонтаже
# ==============================================================================
@register_rule(
    code="CALC-13-03",
    name="Запрет дублирования демонтажных коэффициентов в одной позиции (Методика № 571/пр)",
    stage=STAGE,
    group=GROUP,
)
def calc_13_03_multiple_dismantle_coefficients(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет отсутствие одновременного применения нескольких демонтажных коэффициентов в одной позиции."""
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР") or []:
        if not isinstance(lsr, dict):
            continue
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items") or []:
            if not isinstance(item, dict) or not item.get("is_work", True):
                continue

            dismantle_rows = [
                r for r in (item.get("coef_rows") or [])
                if isinstance(r, dict) and _is_dismantle_coef(r)
            ]
            if len(dismantle_rows) > 1:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                labels = "; ".join(str(r.get("reason") or r.get("name") or "").strip() for r in dismantle_rows)
                issues.append(
                    AuditIssue(
                        rule_code="CALC-13-03",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Запрет дублирования демонтажных коэффициентов в одной позиции (Методика № 571/пр)",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) одновременно применено несколько "
                            f"демонтажных коэффициентов ({len(dismantle_rows)} шт.): {labels}."
                        ),
                        expected="Однократное применение коэффициента на демонтаж (п. 3.3.1 Методики № 571/пр)",
                        actual=labels,
                        severity="Ошибка",
                    )
                )
    return issues

# ==============================================================================
# CALC-13-04: Проверка одновременного применения поправок на капремонт и демонтаж
# ==============================================================================
@register_rule(
    code="CALC-13-04",
    name="Запрет одновременного применения поправок на капремонт (п. 586) и демонтажа",
    stage=STAGE,
    group=GROUP,
)
def calc_13_04_cap_repair_and_dismantle_conflict(package: dict, ctx: dict) -> List[AuditIssue]:
    """По п. 586 Методики № 421/пр поправки на капремонт (1,15 / 1,25) не применяются к демонтажным работам."""
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР") or []:
        if not isinstance(lsr, dict):
            continue
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items") or []:
            if not isinstance(item, dict) or not item.get("is_work", True):
                continue

            coef_rows = [r for r in (item.get("coef_rows") or []) if isinstance(r, dict)]
            has_cap_586 = any(_is_cap_repair_586_coef(r) for r in coef_rows)
            if not has_cap_586:
                continue

            code = str(item.get("code") or "").strip()
            code_u = code.upper()
            name_low = str(item.get("name") or "").lower()
            is_dismantle_work = (
                any(_is_dismantle_coef(r) for r in coef_rows)
                or code_u.startswith(("ГЭСН 46-", "ГЭСН46-", "ФЕР 46-", "ФЕР46-"))
                or "демонтаж" in name_low
                or "разборк" in name_low
            )

            if is_dismantle_work:
                pos = str(item.get("num", ""))
                issues.append(
                    AuditIssue(
                        rule_code="CALC-13-04",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Запрет одновременного применения поправок на капремонт (п. 586) и демонтажа",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) одновременно применены поправка на "
                            f"капитальный ремонт (п. 586 Методики № 421/пр) и демонтажные работы/коэффициенты."
                        ),
                        expected="Исключение коэффициентов на капремонт (1,15 / 1,25) для демонтажных работ",
                        actual="Одновременное применение поправок капремонта и демонтажа",
                        severity="Ошибка",
                    )
                )
    return issues

# ==============================================================================
# CALC-13-05: Проверка применения поправок, предусмотренных методикой 571
# ==============================================================================
@register_rule(
    code="CALC-13-05",
    name="Запрет применения демонтажных поправок 571/пр к ремонтным сборникам ГЭСНр/ФЕРр",
    stage=STAGE,
    group=GROUP,
)
def calc_13_05_methodology_571_on_repair_norms(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет, что демонтажные поправки по Методике № 571/пр не применены к сборникам ГЭСНр/ФЕРр."""
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР") or []:
        if not isinstance(lsr, dict):
            continue
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items") or []:
            if not isinstance(item, dict) or not item.get("is_work", True):
                continue

            code = str(item.get("code") or "").strip()
            pref = str(item.get("prefix") or "").strip().upper()
            if not (pref.startswith(("ГЭСНР", "ФЕРР")) or code.upper().startswith(("ГЭСНР", "ФЕРР"))):
                continue

            dismantle_rows = [
                r for r in (item.get("coef_rows") or [])
                if isinstance(r, dict) and _is_dismantle_coef(r)
            ]
            if dismantle_rows:
                pos = str(item.get("num", ""))
                labels = "; ".join(str(r.get("reason") or r.get("name") or "").strip() for r in dismantle_rows)
                issues.append(
                    AuditIssue(
                        rule_code="CALC-13-05",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Запрет применения демонтажных поправок 571/пр к ремонтным сборникам ГЭСНр/ФЕРр",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) к ремонтно-строительной норме (ГЭСНр/ФЕРр) "
                            f"применена демонтажная поправка по Методике № 571/пр: {labels}."
                        ),
                        expected="Без демонтажных коэффициентов 571/пр к расценкам сборников ГЭСНр/ФЕРр",
                        actual=labels,
                        severity="Ошибка",
                    )
                )
    return issues

# ==============================================================================
# CALC-13-06: Проверка применения поправок, предусмотренных методикой 648
# ==============================================================================
@register_rule(
    code="CALC-13-06",
    name="Запрет применения поправок Методики № 648/пр в сметах РИМ (ФСНБ-2022)",
    stage=STAGE,
    group=GROUP,
)
def calc_13_06_methodology_648_in_rim(package: dict, ctx: dict) -> List[AuditIssue]:
    """Методика № 648/пр применяется только для ФЕР (БИМ); в сметах РИМ (ФСНБ-2022) её поправки недопустимы."""
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР") or []:
        if not isinstance(lsr, dict):
            continue
        method = str(lsr.get("method") or "").upper()
        snb_name = str(lsr.get("snb_name") or "").upper()
        if method != "РИМ" and "2022" not in snb_name and "1046/ПР" not in snb_name:
            continue

        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items") or []:
            if not isinstance(item, dict):
                continue
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()

            for row in item.get("coef_rows") or []:
                if not isinstance(row, dict):
                    continue
                reason = str(row.get("reason") or "").strip()
                name = str(row.get("name") or "").strip()
                if "648/пр" in f"{reason} {name}".lower():
                    issues.append(
                        AuditIssue(
                            rule_code="CALC-13-06",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Запрет применения поправок Методики № 648/пр в сметах РИМ (ФСНБ-2022)",
                            description=(
                                f"В позиции {pos} ({code}) ЛСР ({lsr_num}), составленной в базе ФСНБ-2022 (РИМ), "
                                f"применена поправка по Методике № 648/пр (предназначенной для ФЕР): «{reason or name}»."
                            ),
                            expected="Применение поправок согласно Методике № 421/пр (без 648/пр)",
                            actual=reason or name,
                            severity="Ошибка",
                        )
                    )
    return issues

# ==============================================================================
# CALC-13-07: Проверка условия (капитальный ремонт) применения коэффициентов к НР и СП
# ==============================================================================
@register_rule(
    code="CALC-13-07",
    name="Запрет понижающих коэффициентов к НР/СП для капремонта на новом строительстве",
    stage=STAGE,
    group=GROUP,
)
def calc_13_07_cap_repair_condition_for_nr_sp(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет, что понижающие коэффициенты к НР/СП для капремонта (п. 586) не применены на новом строительстве."""
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР") or []:
        if not isinstance(lsr, dict):
            continue
        if _is_capital_repair_project(package, lsr):
            continue

        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items") or []:
            if not isinstance(item, dict) or not item.get("is_work", True):
                continue
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()

            for label, block in (("НР", item.get("nr")), ("СП", item.get("sp"))):
                if not isinstance(block, dict):
                    continue
                reasons = str(block.get("coeff_reasons") or "").strip()
                r_low = reasons.lower()
                if "586" in r_low or "капремонт" in r_low or "капитальн" in r_low:
                    issues.append(
                        AuditIssue(
                            rule_code="CALC-13-07",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Запрет понижающих коэффициентов к НР/СП для капремонта на новом строительстве",
                            description=(
                                f"В позиции {pos} ({code}) ЛСР ({lsr_num}) к {label} применен коэффициент "
                                f"для капитального ремонта ({reasons}), хотя объект не относится к капитальному ремонту."
                            ),
                            expected=f"Применение нормативов {label} без коэффициентов капремонта (п. 586)",
                            actual=f"Коэффициент к {label}: {reasons}",
                            severity="Ошибка",
                        )
                    )
    return issues
