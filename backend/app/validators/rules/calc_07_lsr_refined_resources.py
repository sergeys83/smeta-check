from typing import List
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 2. Математический и индексный аудит расчетов"
GROUP = "Арифметика уточняющих ресурсов и перевозки для открытых расценок"

RUB_TOLERANCE = 0.02
QTY_REL_TOLERANCE = 1e-4


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _iter_refined_resources(lsr: dict):
    """Перебирает все уточняющие ресурсы (<Item><Resources>) внутри позиций ЛСР."""
    for item in lsr.get("items", []):
        if not item.get("is_work", True):
            continue
        pos = str(item.get("num", ""))
        item_qty = _flt(item.get("qty"))
        for sub in item.get("resources") or []:
            if isinstance(sub, dict) and sub.get("is_refined_override"):
                yield item, pos, item_qty, sub


@register_rule(
    code="CALC-07-01",
    name="Проверка результирующего количества строительного ресурса на весь объем работ",
    stage=STAGE,
    group=GROUP,
)
def calc_07_01_refined_resource_total_qty(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for _, pos, item_qty, sub in _iter_refined_resources(lsr):
            unit = str(sub.get("unit") or "").strip()
            r_code = str(sub.get("code") or "").strip()
            if unit == "%" or r_code.upper().startswith("421/ПР"):
                continue

            qty_per_unit = _flt(sub.get("qty_per_unit"))
            qty_total = _flt(sub.get("qty"))
            coeff_qty = _flt(sub.get("coeff_qty")) or 1.0

            if item_qty == 0.0 or qty_per_unit == 0.0 or qty_total == 0.0:
                continue

            expected_qty = round(item_qty * qty_per_unit * coeff_qty, 6)
            tol = max(1e-4, abs(expected_qty) * QTY_REL_TOLERANCE)
            if abs(qty_total - expected_qty) > tol:
                issues.append(
                    AuditIssue(
                        rule_code="CALC-07-01",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка результирующего количества строительного ресурса на весь объем работ",
                        description=(
                            f"В позиции {pos} ЛСР ({lsr_num}) для уточняющего ресурса «{r_code}» "
                            f"результирующий расход ({qty_total:g}) не равен произведению объема работ ({item_qty:g}), "
                            f"нормы расхода ({qty_per_unit:g}) и коэффициента ({coeff_qty:g})."
                        ),
                        expected=f"{expected_qty:g}",
                        actual=f"{qty_total:g}",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-07-02",
    name="Проверка расчета стоимости перевозки в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_07_02_refined_transport_base_cost(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for _, pos, _, sub in _iter_refined_resources(lsr):
            if str(sub.get("res_type") or "") != "Transport":
                continue

            qty = _flt(sub.get("qty"))
            price_base = _flt(sub.get("price_base_unit"))
            total_base = _flt(sub.get("total_base"))
            coeff = _flt(sub.get("coeff_price") or sub.get("coeff_val")) or 1.0

            if qty == 0.0 or price_base == 0.0 or total_base == 0.0:
                continue

            expected_base = round(qty * price_base * coeff, 2)
            if abs(total_base - expected_base) > RUB_TOLERANCE:
                r_code = str(sub.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="CALC-07-02",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка расчета стоимости перевозки в базисном уровне цен",
                        description=(
                            f"В позиции {pos} ЛСР ({lsr_num}) базисная стоимость перевозки «{r_code}» "
                            f"({total_base:.2f} руб.) не соответствует произведению количества ({qty:g}), "
                            f"базисной цены ({price_base:.2f} руб.) и коэффициента ({coeff:g})."
                        ),
                        expected=f"{expected_base:.2f} руб.",
                        actual=f"{total_base:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CALC-07-03",
    name="Проверка расчета стоимости ресурса ТЦ в базисном уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_07_03_refined_tc_base_cost(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет базисную стоимость вложенных ресурсов ТЦ_ (только БИМ 3.01)."""
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        if str(lsr.get("method") or "").upper() == "РИМ":
            continue
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for _, pos, _, sub in _iter_refined_resources(lsr):
            r_code = str(sub.get("code") or "").strip()
            if not r_code.upper().startswith(("ТЦ_", "ТЦ-")):
                continue

            qty = _flt(sub.get("qty"))
            price_base = _flt(sub.get("price_base_unit"))
            total_base = _flt(sub.get("total_base"))
            coeff = _flt(sub.get("coeff_price") or sub.get("coeff_val")) or 1.0

            if qty != 0.0 and price_base != 0.0 and total_base != 0.0:
                expected_base = round(qty * price_base * coeff, 2)
                if abs(total_base - expected_base) > RUB_TOLERANCE:
                    issues.append(
                        AuditIssue(
                            rule_code="CALC-07-03",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Проверка расчета стоимости ресурса ТЦ в базисном уровне цен",
                            description=(
                                f"В позиции {pos} ЛСР ({lsr_num}) базисная стоимость ресурса ТЦ «{r_code}» "
                                f"({total_base:.2f} руб.) не соответствует произведению расхода ({qty:g}), "
                                f"базисной цены ({price_base:.2f} руб.) и коэффициента ({coeff:g})."
                            ),
                            expected=f"{expected_base:.2f} руб.",
                            actual=f"{total_base:.2f} руб.",
                            severity="Ошибка",
                        )
                    )
    return issues


@register_rule(
    code="CALC-07-04",
    name="Проверка расчета стоимости ресурса ТЦ в текущем уровне цен",
    stage=STAGE,
    group=GROUP,
)
def calc_07_04_refined_tc_current_cost(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет текущую стоимость вложенных ресурсов ТЦ_ (БИМ 3.01 и РИМ 3.01)."""
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for _, pos, _, sub in _iter_refined_resources(lsr):
            r_code = str(sub.get("code") or "").strip()
            if not r_code.upper().startswith(("ТЦ_", "ТЦ-")):
                continue

            qty = _flt(sub.get("qty"))
            price_cur = _flt(sub.get("price_cur_unit"))
            total_cur = _flt(sub.get("total_cur"))
            coeff = _flt(sub.get("coeff_price") or sub.get("coeff_val")) or 1.0

            if qty != 0.0 and price_cur != 0.0 and total_cur != 0.0:
                expected_cur = round(qty * price_cur * coeff, 2)
                if abs(total_cur - expected_cur) > RUB_TOLERANCE:
                    issues.append(
                        AuditIssue(
                            rule_code="CALC-07-04",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Проверка расчета стоимости ресурса ТЦ в текущем уровне цен",
                            description=(
                                f"В позиции {pos} ЛСР ({lsr_num}) текущая стоимость ресурса ТЦ «{r_code}» "
                                f"({total_cur:.2f} руб.) не соответствует произведению расхода ({qty:g}), "
                                f"текущей цены ({price_cur:.2f} руб.) и коэффициента ({coeff:g})."
                            ),
                            expected=f"{expected_cur:.2f} руб.",
                            actual=f"{total_cur:.2f} руб.",
                            severity="Ошибка",
                        )
                    )
    return issues