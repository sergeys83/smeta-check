"""
Модуль проверки сводных подытогов ССРСС (Этап 3. Проверка расчетов -> Проверка расчета сводных подытогов ССРСС).
Все 25 проверок (5 граф x 5 рубежей накопительных итогов по главам) работают без внешних справочных таблиц.
"""

from typing import List, Optional, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 2. Математический и индексный аудит расчетов"
GROUP = "Контроль накопительных рубежей по главам ССРСС (1–7, 1–8, 1–9, 1–12)"

RUB_TOLERANCE = 0.02


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _check_ssrss_milestone_subtotal(
    package: dict,
    rule_code: str,
    check_name: str,
    col_key: str,
    col_label: str,
    max_chapter: Optional[int],
    milestone_label: str,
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

        running = 0.0
        for ch in chapters:
            if not isinstance(ch, dict):
                continue
            ch_num = int(ch.get("num") or 0)
            ch_val = _flt((ch.get("summary") or {}).get(col_key))
            running = round(running + ch_val, 2)

            if max_chapter is not None and ch_num != max_chapter:
                continue

            sub_sum = ch.get("sub_summary")
            if not isinstance(sub_sum, dict) or sub_sum.get(col_key) is None:
                continue

            actual = round(_flt(sub_sum.get(col_key)), 2)
            if abs(actual - running) > RUB_TOLERANCE:
                issues.append(
                    AuditIssue(
                        rule_code=rule_code,
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ССРСС",
                        smeta_num=ssr_num,
                        position=f"Итого по главам 1–{ch_num}",
                        check_name=check_name,
                        description=(
                            f"В ССРСС ({ssr_num}) сводный подытог ({milestone_label}) по {col_label} "
                            f"({actual:.2f} тыс. руб.) не совпадает с суммой итогов глав 1–{ch_num} "
                            f"({running:.2f} тыс. руб.)."
                        ),
                        expected=f"{running:.2f} тыс. руб.",
                        actual=f"{actual:.2f} тыс. руб.",
                        severity="Ошибка",
                    )
                )
    return issues


# 5 граф x 5 рубежей (главы 1-7, 1-8, 1-9, 1-12, все промежуточные SubSummary) = 25 правил (CALC-11-01 .. CALC-11-25)
_COLUMNS: Tuple[Tuple[str, str, str], ...] = (
    ("mounting", "сметной стоимости монтажных работ (графа 5)", "графе 5 (монтажные работы)"),
    ("equipment", "сметной стоимости оборудования (графа 6)", "графе 6 (оборудование)"),
    ("total", "сметной стоимости по всем видам работ и затрат (графа 8)", "графе 8 (всего)"),
    ("other", "сметной стоимости прочих работ и затрат (графа 7)", "графе 7 (прочие затраты)"),
    ("building", "сметной стоимости строительных работ (графа 4)", "графе 4 (строительные работы)"),
)

_MILESTONES: Tuple[Tuple[Optional[int], str], ...] = (
    (7, "по главам 1–7"),
    (8, "по главам 1–8"),
    (9, "по главам 1–9"),
    (12, "по главам 1–12"),
    (None, "по промежуточным главам"),
)

_rule_idx = 1
for _col_key, _title_part, _col_label in _COLUMNS:
    for _max_ch, _ms_label in _MILESTONES:
        _code = f"CALC-11-{_rule_idx:02d}"
        _name = f"Проверка расчета значения суммарных подытогов {_title_part} ({_ms_label})"

        def _make_rule(rc: str, rn: str, ck: str, cl: str, mc: Optional[int], ml: str):
            @register_rule(code=rc, name=rn, stage=STAGE, group=GROUP)
            def _rule(package: dict, ctx: dict) -> List[AuditIssue]:
                return _check_ssrss_milestone_subtotal(package, rc, rn, ck, cl, mc, ml)

            return _rule

        _make_rule(_code, _name, _col_key, _col_label, _max_ch, _ms_label)
        _rule_idx += 1
