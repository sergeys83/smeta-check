"""
Модуль справочной проверки уточнения позиций ЛСР
(Этап 3. Проверка расчетов -> Справочная проверка уточнения позиций).

РЕАЛИЗОВАНО В ЭТОМ ФАЙЛЕ (2 проверки без внешних справочных таблиц):
- REF-01-01: Проверка возможности сравнения расхода обобщенного и уточненного ресурса (Уведомление при разных ед. изм., напр. поз. 50)
- REF-01-02: Проверка соответствия расхода уточненных ресурсов (Уведомление при расхождении суммарного расхода по IDResourceLink с нормой, напр. поз. 16)

ОСТАЛОСЬ ДОБАВИТЬ ПОСЛЕ ЗАГРУЗКИ ТАБЛИЦ ТЕХНОЛОГИЧЕСКИХ ГРУПП ФСНБ (1 проверка):
1. REF-01-03 — Проверка соответствия рекомендуемым заменам по технологическим группам
   (требуется справочная таблица технологических групп замен ФСНБ-2022/2020 по расценкам ГЭСН/ФЕР;
   после подключения также позволит заменить жесткую сверку 4-й группы КСР в BASE-08-16 на проверку принадлежности к тех. группе).
"""

import re
from typing import Dict, List, Optional
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 2. Математический и индексный аудит расчетов"
GROUP = "Справочная проверка уточнения позиций"

QTY_REL_TOLERANCE = 1e-4


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _norm_unit(u: Optional[str]) -> str:
    if not u:
        return ""
    s = str(u).lower().replace("ё", "е").replace(".", "").replace(" ", "").strip()
    s = s.replace("м2", "м²").replace("м3", "м³")
    return s


def _collect_refined_groups(item: dict) -> List[tuple[dict, List[dict]]]:
    """Группирует уточняющие ресурсы (<Item>/<Resources>) по базовому неучтённому ресурсу (<Cost>/<Resources>)."""
    resources = item.get("resources") or []
    unacc_by_id: Dict[str, dict] = {
        str(r.get("id_resource") or "").strip(): r
        for r in resources
        if isinstance(r, dict)
        and r.get("is_unaccounted")
        and not r.get("is_refined_override")
        and str(r.get("id_resource") or "").strip()
    }
    if not unacc_by_id:
        return []

    links_map: Dict[str, List[dict]] = {}
    for res in resources:
        if not isinstance(res, dict) or not res.get("is_refined_override"):
            continue
        link_id = str(res.get("id_resource_link") or "").strip()
        if link_id and link_id in unacc_by_id:
            links_map.setdefault(link_id, []).append(res)

    return [(unacc_by_id[lid], ref_list) for lid, ref_list in links_map.items()]


# ==============================================================================
# REF-01-01: Проверка возможности сравнения расхода обобщенного и уточненного ресурса
# ==============================================================================
@register_rule(
    code="REF-01-01",
    name="Сопоставимость единиц измерения неучтенного и уточняющего ресурсов",
    stage=STAGE,
    group=GROUP,
)
def ref_01_01_comparable_units(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР") or []:
        if not isinstance(lsr, dict):
            continue
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items") or []:
            if not isinstance(item, dict) or not item.get("is_work", True):
                continue
            pos = str(item.get("num", ""))

#  пропускаем неучтённые ресурсы с нулевым расходом норматива
            for unacc, ref_list in _collect_refined_groups(item):
                if _flt(unacc.get("qty")) <= 0:
                    continue
                u_unit_raw = str(unacc.get("unit") or "").strip()
                u_unit_raw = str(unacc.get("unit") or "").strip()
                u_unit = _norm_unit(u_unit_raw)
                u_code = str(unacc.get("code") or "").strip()
                if not u_unit:
                    continue

                for ref in ref_list:
                    r_unit_raw = str(ref.get("unit") or "").strip()
                    r_unit = _norm_unit(r_unit_raw)
                    r_code = str(ref.get("code") or "").strip()
                    if r_unit and r_unit != u_unit:
                        issues.append(
                            AuditIssue(
                                rule_code="REF-01-01",
                                stage=STAGE,
                                group=GROUP,
                                filename=fn,
                                doc_type="ЛСР",
                                smeta_num=lsr_num,
                                position=pos,
                                check_name="Сопоставимость единиц измерения неучтенного и уточняющего ресурсов",
                                description=(
                                    f"В позиции ({pos}) невозможно сравнить расход обобщенного ресурса "
                                    f"«{u_code}» ({u_unit_raw}) и уточненного ресурса «{r_code}» ({r_unit_raw}) "
                                    f"из-за несопоставимости единиц измерения."
                                ),
                                expected=f"Единица измерения: {u_unit_raw}",
                                actual=f"Единица измерения: {r_unit_raw}",
                                severity="Уведомление",
                            )
                        )
    return issues


# ==============================================================================
# REF-01-02: Проверка соответствия расхода уточненных ресурсов
# ==============================================================================
@register_rule(
    code="REF-01-02",
    name="Сверка суммарного расхода уточняющих ресурсов по IDResourceLink с нормой расценки",
    stage=STAGE,
    group=GROUP,
)
def ref_01_02_refined_consumption_match(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР") or []:
        if not isinstance(lsr, dict):
            continue
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items") or []:
            if not isinstance(item, dict) or not item.get("is_work", True):
                continue
            pos = str(item.get("num", ""))

#  учитываем коэффициент к расходу (coeff_qty) уточняющего ресурса
            for unacc, ref_list in _collect_refined_groups(item):
                u_unit = _norm_unit(unacc.get("unit"))
                u_code = str(unacc.get("code") or "").strip()
                base_expected_qty = _flt(unacc.get("qty"))
                if base_expected_qty <= 0:
                    continue

                if any(_norm_unit(r.get("unit")) != u_unit for r in ref_list):
                    continue

                # Если к уточняющим ресурсам применён коэффициент к расходу (например, 0.9 или 0.77 по Прил. 8.1)
                qty_coeffs = {_flt(r.get("coeff_qty")) or 1.0 for r in ref_list}
                eff_coeff = qty_coeffs.pop() if len(qty_coeffs) == 1 else 1.0
                expected_qty = round(base_expected_qty * eff_coeff, 6)

                actual_qty = round(sum(_flt(r.get("qty")) for r in ref_list), 6)
                tol = max(1e-4, abs(expected_qty) * QTY_REL_TOLERANCE)
                if abs(actual_qty - expected_qty) > tol:
                    ref_codes = ", ".join(str(r.get("code") or "").strip() for r in ref_list)
                    issues.append(
                        AuditIssue(
                            rule_code="REF-01-02",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Сверка суммарного расхода уточняющих ресурсов по IDResourceLink с нормой расценки",
                            description=(
                                f"В позиции ({pos}) суммарный расход уточненных ресурсов ({ref_codes}) "
                                f"составляет {actual_qty:g} {unacc.get('unit') or ''}, что отличается от расхода "
                                f"неучтенного ресурса норматива «{u_code}» ({expected_qty:g} {unacc.get('unit') or ''})."
                            ),
                            expected=f"{expected_qty:g}",
                            actual=f"{actual_qty:g}",
                            severity="Уведомление",
                        )
                    )
    return issues
