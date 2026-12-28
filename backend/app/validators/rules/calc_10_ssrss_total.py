"""
Модуль проверки расчетов итогов по главам ССРСС (Этап 3. Проверка расчетов -> Проверка расчетов итогов по главам ССРСС).

РЕАЛИЗОВАНО В ЭТОМ ФАЙЛЕ (9 проверок без внешних справочных таблиц):
- CALC-10-01: Проверка расчета значения итогов сметной стоимости монтажных работ (графа 5) по главам 1–14
- CALC-10-02: Проверка расчета значения итогов сметной стоимости оборудования (графа 6) по главам 1–14
- CALC-10-03: Проверка расчета значения итогов сметной стоимости по всем видам работ и затрат (графа 8) по главам 1–14
- CALC-10-04: Проверка расчета значения итогов сметной стоимости прочих работ (графа 7) по главам 1–14
- CALC-10-05: Проверка расчета значения итогов сметной стоимости строительных работ (графа 4) по главам 1–14
- CALC-10-06: Проверка расчета значения сметной стоимости по графе 8 (Всего) в ССРСС в целом (накопительные итоги SubSummary и GrandTotal)
- CALC-10-07: Проверка соответствия средств на покрытие затрат по уплате НДС (проверка арифметики расчета НДС по указанной ставке)
- CALC-10-08: Проверка соответствия ставки НДС с датой акта приема-передачи сметной документации (20% до 01.01.2026 / 22% с 01.01.2026 по НК РФ)

ОСТАЛОСЬ ДОБАВИТЬ ПОСЛЕ ЗАГРУЗКИ СПРАВОЧНЫХ ТАБЛИЦ НОРМАТИВОВ (6 проверок):
1. CALC-10-09 — Проверка ДЗ для работ, проводимых в зимнее время
   (требуется справочник нормативов дополнительных затрат в зимнее время по температурным зонам и видам строительства — Приказ Минстроя № 325/пр).
2. CALC-10-10 — Проверка соответствия затрат на ВЗиС
   (требуется справочник нормативов затрат на строительство титульных временных зданий и сооружений — Приказ Минстроя № 332/пр).
3. CALC-10-11 — Проверка соответствия затрат на осуществление авторского надзора
   (требуется таблица предельных нормативов затрат на авторский надзор по гл. 12 ССРСС — п. 173 Методики № 421/пр).
4. CALC-10-12 — Проверка соответствия затрат на осуществление строительного контроля
   (требуется таблица нормативов затрат на строительный контроль заказчика по Постановлению Правительства РФ № 468).
5. CALC-10-13 — Проверка соответствия затрат на снегоборьбу
   (требуется таблица нормативов затрат на снегоборьбу по территориальным районам — Прил. 9 к Методике № 421/пр / Приказ № 325/пр).
6. CALC-10-14 — Проверка соответствия резерва средств на непредвиденные работы и затраты
   (требуется таблица предельных процентов резерва 2% / 3% / 10% в зависимости от назначения объекта — п. 179 Методики № 421/пр).
"""

import re
from datetime import datetime
from typing import Dict, List, Optional
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 2. Математический и индексный аудит расчетов"
GROUP = "Сводный баланс глав ССРСС, накопительных итогов и ставки НДС"

RUB_TOLERANCE = 0.02
DATE_ISO_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
DATE_RU_RE = re.compile(r"^(\d{2})\.(\d{2})\.(\d{4})$")
PCT_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _parse_date(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    s = str(raw).strip()
    m_iso = DATE_ISO_RE.match(s)
    if m_iso:
        try:
            return datetime(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            return None
    m_ru = DATE_RU_RE.match(s)
    if m_ru:
        try:
            return datetime(int(m_ru.group(3)), int(m_ru.group(2)), int(m_ru.group(1)))
        except ValueError:
            return None
    return None


def _check_chapter_column(
    package: dict,
    rule_code: str,
    check_name: str,
    col_key: str,
    col_label: str,
) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for ssr in package.get("ССРСС") or []:
        if not isinstance(ssr, dict):
            continue
        ssr_data = ssr.get("ssr") or {}
        chapters = ssr_data.get("chapters") or []
        if not chapters:
            continue

        fn = ssr.get("filename", "")
        ssr_num = ssr.get("full_num") or ssr.get("short_num") or fn

        for ch in chapters:
            if not isinstance(ch, dict):
                continue
            ch_num = ch.get("num", "")
            ch_name = str(ch.get("custom_name") or ch.get("name") or f"Глава {ch_num}").strip()
            rows = ch.get("rows") or []
            summary = ch.get("summary") or {}

            if not rows or not isinstance(summary, dict):
                continue

            expected = round(sum(_flt(r.get(col_key)) for r in rows if isinstance(r, dict)), 2)
            actual = round(_flt(summary.get(col_key)), 2)

            if abs(actual - expected) > RUB_TOLERANCE:
                issues.append(
                    AuditIssue(
                        rule_code=rule_code,
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ССРСС",
                        smeta_num=ssr_num,
                        position=f"Глава {ch_num}",
                        check_name=check_name,
                        description=(
                            f"В главе {ch_num} («{ch_name[:60]}») ССРСС ({ssr_num}) итог по {col_label} "
                            f"({actual:.2f} тыс. руб.) не совпадает с суммой строк главы ({expected:.2f} тыс. руб.)."
                        ),
                        expected=f"{expected:.2f} тыс. руб.",
                        actual=f"{actual:.2f} тыс. руб.",
                        severity="Ошибка",
                    )
                )
    return issues


# ==============================================================================
# 1–5. Итоги по главам 1–14 ССРСС (графы 4, 5, 6, 7, 8)
# ==============================================================================
@register_rule(
    code="CALC-10-01",
    name="Проверка расчета значения итогов сметной стоимости монтажных работ (графа 5)",
    stage=STAGE,
    group=GROUP,
)
def calc_10_01_ssrss_chapter_mounting(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_chapter_column(
        package,
        rule_code="CALC-10-01",
        check_name="Проверка расчета значения итогов сметной стоимости монтажных работ (графа 5)",
        col_key="mounting",
        col_label="графе 5 (монтажные работы)",
    )


@register_rule(
    code="CALC-10-02",
    name="Проверка расчета значения итогов сметной стоимости оборудования (графа 6)",
    stage=STAGE,
    group=GROUP,
)
def calc_10_02_ssrss_chapter_equipment(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_chapter_column(
        package,
        rule_code="CALC-10-02",
        check_name="Проверка расчета значения итогов сметной стоимости оборудования (графа 6)",
        col_key="equipment",
        col_label="графе 6 (оборудование)",
    )

@register_rule(
    code="CALC-10-03",
    name="Проверка расчета значения итогов сметной стоимости по всем видам работ и затрат (графа 8)",
    stage=STAGE,
    group=GROUP,
)
def calc_10_03_ssrss_chapter_total(package: dict, ctx: dict) -> List[AuditIssue]:
    issues = _check_chapter_column(
        package,
        rule_code="CALC-10-03",
        check_name="Проверка расчета значения итогов сметной стоимости по всем видам работ и затрат (графа 8)",
        col_key="total",
        col_label="графе 8 (всего по главе)",
    )
    # Дополнительно проверяем горизонтальный баланс каждой строки ССРСС (включая extra_rows): гр. 4 + гр. 5 + гр. 6 + гр. 7 == гр. 8
    for ssr in package.get("ССРСС") or []:
        if not isinstance(ssr, dict):
            continue
        ssr_data = ssr.get("ssr") or {}
        fn = ssr.get("filename", "")
        ssr_num = ssr.get("full_num") or ssr.get("short_num") or fn

        for pos_label, r in _iter_all_ssrss_rows(ssr_data):
            b = _flt(r.get("building"))
            m = _flt(r.get("mounting"))
            e = _flt(r.get("equipment"))
            o = _flt(r.get("other"))
            tot = round(_flt(r.get("total")), 2)
            exp = round(b + m + e + o, 2)
            if abs(tot - exp) > RUB_TOLERANCE:
                r_num = str(r.get("num") or "")
                r_name = str(r.get("name") or f"строка {r_num}").strip()
                pos_str = f"{pos_label}, поз. {r_num}" if r_num else pos_label
                issues.append(
                    AuditIssue(
                        rule_code="CALC-10-03",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ССРСС",
                        smeta_num=ssr_num,
                        position=pos_str,
                        check_name="Проверка расчета значения итогов сметной стоимости по всем видам работ и затрат (графа 8)",
                        description=(
                            f"В ССРСС ({ssr_num}) в строке «{r_name[:60]}» ({pos_label}) значение по графе 8 "
                            f"({tot:.2f} тыс. руб.) не равно сумме граф 4–7 ({exp:.2f} тыс. руб.)."
                        ),
                        expected=f"{exp:.2f} тыс. руб.",
                        actual=f"{tot:.2f} тыс. руб.",
                        severity="Ошибка",
                    )
                )
    return issues



@register_rule(
    code="CALC-10-04",
    name="Проверка расчета значения итогов сметной стоимости прочих работ (графа 7)",
    stage=STAGE,
    group=GROUP,
)
def calc_10_04_ssrss_chapter_other(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_chapter_column(
        package,
        rule_code="CALC-10-04",
        check_name="Проверка расчета значения итогов сметной стоимости прочих работ (графа 7)",
        col_key="other",
        col_label="графе 7 (прочие работы и затраты)",
    )


@register_rule(
    code="CALC-10-05",
    name="Проверка расчета значения итогов сметной стоимости строительных работ (графа 4)",
    stage=STAGE,
    group=GROUP,
)
def calc_10_05_ssrss_chapter_building(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_chapter_column(
        package,
        rule_code="CALC-10-05",
        check_name="Проверка расчета значения итогов сметной стоимости строительных работ (графа 4)",
        col_key="building",
        col_label="графе 4 (строительные работы)",
    )

def _iter_all_ssrss_rows(ssr_data: dict):
    """Перебирает все строки ССРСС: сначала по главам 1–14, затем внеглавные строки (extra_rows)."""
    for ch in ssr_data.get("chapters") or []:
        if not isinstance(ch, dict):
            continue
        ch_label = f"Глава {ch.get('num', '')}"
        for r in ch.get("rows") or []:
            if isinstance(r, dict):
                yield ch_label, r

    for r in ssr_data.get("extra_rows") or []:
        if isinstance(r, dict):
            yield "Итоговая часть ССРСС", r


# ==============================================================================
# 6. Накопительные итоги по главам (SubSummary) и общий итог ССРСС (графа 8)
# ==============================================================================
@register_rule(
    code="CALC-10-06",
    name="Проверка расчета значения сметной стоимости по графе 8 (Всего) в ССРСС в целом",
    stage=STAGE,
    group=GROUP,
)
def calc_10_06_ssrss_grand_total(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for ssr in package.get("ССРСС") or []:
        if not isinstance(ssr, dict):
            continue
        ssr_data = ssr.get("ssr") or {}
        chapters = ssr_data.get("chapters") or []
        extra_rows = ssr_data.get("extra_rows") or []
        grand_total = ssr_data.get("grand_total") or {}
        if not chapters and not extra_rows:
            continue

        fn = ssr.get("filename", "")
        ssr_num = ssr.get("full_num") or ssr.get("short_num") or fn

        running_total = 0.0
        for ch in chapters:
            if not isinstance(ch, dict):
                continue
            ch_num = ch.get("num", "")
            ch_sum = _flt((ch.get("summary") or {}).get("total"))
            running_total = round(running_total + ch_sum, 2)

            sub_sum = ch.get("sub_summary")
            if isinstance(sub_sum, dict) and sub_sum.get("total") is not None:
                actual_sub = round(_flt(sub_sum.get("total")), 2)
                if actual_sub > 0 and abs(actual_sub - running_total) > RUB_TOLERANCE:
                    issues.append(
                        AuditIssue(
                            rule_code="CALC-10-06",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ССРСС",
                            smeta_num=ssr_num,
                            position=f"Итого по главам 1–{ch_num}",
                            check_name="Проверка расчета значения сметной стоимости по графе 8 (Всего) в ССРСС в целом",
                            description=(
                                f"В ССРСС ({ssr_num}) накопительный итог по графе 8 (Всего) после главы {ch_num} "
                                f"({actual_sub:.2f} тыс. руб.) не совпадает с суммой итогов глав 1–{ch_num} "
                                f"({running_total:.2f} тыс. руб.)."
                            ),
                            expected=f"{running_total:.2f} тыс. руб.",
                            actual=f"{actual_sub:.2f} тыс. руб.",
                            severity="Ошибка",
                        )
                    )

        for r in extra_rows:
            if isinstance(r, dict):
                running_total = round(running_total + _flt(r.get("total")), 2)

        actual_grand = round(_flt(grand_total.get("total")), 2)
        if actual_grand > 0 and abs(actual_grand - running_total) > RUB_TOLERANCE:
            issues.append(
                AuditIssue(
                    rule_code="CALC-10-06",
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="ССРСС",
                    smeta_num=ssr_num,
                    position="Всего по ССРСС",
                    check_name="Проверка расчета значения сметной стоимости по графе 8 (Всего) в ССРСС в целом",
                    description=(
                        f"В ССРСС ({ssr_num}) общий итог по графе 8 (Всего) ({actual_grand:.2f} тыс. руб.) "
                        f"не совпадает с суммой всех глав и лимитированных затрат ({running_total:.2f} тыс. руб.)."
                    ),
                    expected=f"{running_total:.2f} тыс. руб.",
                    actual=f"{actual_grand:.2f} тыс. руб.",
                    severity="Ошибка",
                )
            )
    return issues


# ==============================================================================
# 7. Проверка арифметики расчета НДС по указанной ставке (без справочников)
# ==============================================================================
@register_rule(
    code="CALC-10-07",
    name="Проверка арифметики начисления НДС от налогооблагаемой базы в ССРСС",
    stage=STAGE,
    group=GROUP,
)
def calc_10_07_ssrss_vat_calculation(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for ssr in package.get("ССРСС") or []:
        if not isinstance(ssr, dict):
            continue
        ssr_data = ssr.get("ssr") or {}
        if not ssr_data.get("chapters") and not ssr_data.get("extra_rows"):
            continue

        fn = ssr.get("filename", "")
        ssr_num = ssr.get("full_num") or ssr.get("short_num") or fn

        pre_vat_total = 0.0
        for pos_label, r in _iter_all_ssrss_rows(ssr_data):
            r_name = str(r.get("name") or "").strip()
            r_low = r_name.lower()
            row_tot = round(_flt(r.get("total")), 2)

            if "ндс" in r_low or "налог на добавленную стоимость" in r_low:
                m_pct = PCT_RE.search(r_name)
                if m_pct and pre_vat_total > 0:
                    vat_rate = _flt(m_pct.group(1))
                    expected_vat = round(pre_vat_total * (vat_rate / 100.0), 2)
                    if abs(row_tot - expected_vat) > RUB_TOLERANCE:
                        issues.append(
                            AuditIssue(
                                rule_code="CALC-10-07",
                                stage=STAGE,
                                group=GROUP,
                                filename=fn,
                                doc_type="ССРСС",
                                smeta_num=ssr_num,
                                position=f"{pos_label}, строка НДС",
                                check_name="Проверка арифметики начисления НДС от налогооблагаемой базы в ССРСС",
                                description=(
                                    f"В ССРСС ({ssr_num}) сумма средств на покрытие затрат по уплате НДС "
                                    f"({row_tot:.2f} тыс. руб.) не соответствует {vat_rate:g}% от налогооблагаемой "
                                    f"базы ({pre_vat_total:.2f} тыс. руб.)."
                                ),
                                expected=f"{expected_vat:.2f} тыс. руб.",
                                actual=f"{row_tot:.2f} тыс. руб.",
                                severity="Ошибка",
                            )
                        )
            else:
                pre_vat_total = round(pre_vat_total + row_tot, 2)
    return issues


# ==============================================================================
# 8. Проверка ставки НДС с датой акта приёма-передачи ПД/СД (20% до 2026 / 22% с 2026)
# ==============================================================================
@register_rule(
    code="CALC-10-08",
    name="Контроль ставки НДС на дату акта приема-передачи (20% / 22% по НК РФ)",
    stage=STAGE,
    group=GROUP,
)
def calc_10_08_ssrss_vat_rate_vs_act_date(package: dict, ctx: dict) -> List[AuditIssue]:
    raw_act_date = (ctx or {}).get("acceptance_act_date")
    act_dt = _parse_date(raw_act_date)
    if act_dt is None:
        return []

    expected_rate = 22.0 if act_dt >= datetime(2026, 1, 1) else 20.0
    issues: List[AuditIssue] = []

    for ssr in package.get("ССРСС") or []:
        if not isinstance(ssr, dict):
            continue
        ssr_data = ssr.get("ssr") or {}
        fn = ssr.get("filename", "")
        ssr_num = ssr.get("full_num") or ssr.get("short_num") or fn

        for pos_label, r in _iter_all_ssrss_rows(ssr_data):
            r_name = str(r.get("name") or "").strip()
            r_low = r_name.lower()
            if "ндс" not in r_low and "налог на добавленную стоимость" not in r_low:
                continue

            m_pct = PCT_RE.search(r_name)
            if not m_pct:
                continue
            actual_rate = _flt(m_pct.group(1))
            if abs(actual_rate - expected_rate) > 1e-3:
                issues.append(
                    AuditIssue(
                        rule_code="CALC-10-08",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ССРСС",
                        smeta_num=ssr_num,
                        position=f"{pos_label}, строка НДС",
                        check_name="Контроль ставки НДС на дату акта приема-передачи (20% / 22% по НК РФ)",
                        description=(
                            f"В ССРСС ({ssr_num}) применена ставка НДС {actual_rate:g}%, что не соответствует "
                            f"дате акта приема-передачи сметной документации ({act_dt.strftime('%d.%m.%Y')})."
                        ),
                        expected=f"Ставка НДС {expected_rate:g}%",
                        actual=f"Ставка НДС {actual_rate:g}%",
                        severity="Ошибка",
                    )
                )
    return issues
