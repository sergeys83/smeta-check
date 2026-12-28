import re
from typing import List, Tuple
from app.validators.engine import register_rule, AuditIssue
from app.services.indices_service import (
    find_split_gosr,
    find_split_resource,
    find_split_transport,
    has_split_for_region,
)
from app.validators.rules.snb_helpers import (
    NON_BASE_PREFIXES,
    flt,
    normalize_resource_code,
    split_prefix_and_code,
)

STAGE = "Сверка с Базой"
GROUP = "Сверка смет РИМ со Сплит-формой ФГИС ЦС"

PRICE_TOLERANCE = 0.02
INDEX_TOLERANCE = 0.01

LABOR_CODE_RE = re.compile(r"^(?:1|2|3|4|5)-\d{3}-\d+$")

def _get_lsr_region_and_period(lsr: dict) -> Tuple[str, str]:
    meta = lsr.get("common_meta") or {}
    reg = str(lsr.get("region_code") or meta.get("region_code") or "").strip()
    if reg.isdigit():
        reg = reg.zfill(2)

    period = ""
    raw_pl = str(lsr.get("current_price_level") or lsr.get("cur_price_level") or lsr.get("price_level") or "").strip()
    m_q = re.search(r"(\d{4})\s*[-/._]?\s*Q?([1-4])", raw_pl, re.IGNORECASE)
    if m_q:
        period = f"{m_q.group(1)}-Q{m_q.group(2)}"
    else:
        m_ru = re.search(r"([1-4])\s*кв[^\d]*(\d{4})", raw_pl, re.IGNORECASE)
        if m_ru:
            period = f"{m_ru.group(2)}-Q{m_ru.group(1)}"
    return reg, period

def _iter_rim_lsr_with_split(package: dict):
    for lsr in package.get("ЛСР", []):
        if "РИМ" not in str(lsr.get("method") or "").upper():
            continue
        reg, period = _get_lsr_region_and_period(lsr)
        if not reg:
            continue
        if not has_split_for_region(reg, period):
            continue
        yield lsr, reg, period

def _extract_unit_cur_price(res: dict) -> float:
    p_unit = flt(res.get("price_cur_unit") or res.get("price_per_unit_cur"))
    if p_unit > 0:
        return p_unit
    tot_cur = flt(res.get("total_cur"))
    qty = flt(res.get("qty") or res.get("qty_total"))
    if tot_cur > 0 and qty > 0:
        return round(tot_cur / qty, 2)
    return 0.0

@register_rule(
    code="BASE-10-01",
    name="Проверка наличия загруженной Сплит-формы ФГИС ЦС для региона и периода ЛСР (РИМ)",
    stage=STAGE,
    group=GROUP,
)
def base_10_01_split_form_presence(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        if "РИМ" not in str(lsr.get("method") or "").upper():
            continue
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        reg, period = _get_lsr_region_and_period(lsr)
        if not reg:
            continue

        if not has_split_for_region(reg, period):
            issues.append(
                AuditIssue(
                    rule_code="BASE-10-01",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position="Заголовок ЛСР",
                    check_name="Проверка наличия загруженной Сплит-формы ФГИС ЦС для региона и периода ЛСР (РИМ)",
                    description=(
                        f"Для сметы РИМ ({lsr_num}) не найдена загруженная Сплит-форма ФГИС ЦС "
                        f"(субъект РФ: {reg}, период: {period or 'не указан'}). Сверка текущих цен и оплаты труда пропущена."
                    ),
                    expected=f"Загруженная Сплит-форма для региона {reg} ({period or 'актуальный квартал'})",
                    actual="Сплит-форма в справочниках отсутствует",
                    severity="Уведомление",
                )
            )
    return issues
@register_rule(
    code="BASE-10-02",
    name="Сверка оплаты труда рабочих, инженеров и машинистов (РИМ) со Сплит-формой ФГИС ЦС",
    stage=STAGE,
    group=GROUP,
)
def base_10_02_split_labor_rates(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, reg, period in _iter_rim_lsr_with_split(package):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            pos = str(item.get("num", ""))
            work_code = str(item.get("code") or "").strip()

            candidates = []
            if not item.get("is_work", True):
                candidates.append(item)
            for sub in item.get("resources") or []:
                candidates.append(sub)
            if item.get("machinist"):
                candidates.append(item["machinist"])

            for res in candidates:
                raw_code = str(res.get("raw_code") or res.get("code") or "").strip()
                if not raw_code or raw_code.upper().startswith(NON_BASE_PREFIXES):
                    continue
                _, clean_c = split_prefix_and_code(raw_code)
                canon_c = normalize_resource_code(clean_c)
                if not LABOR_CODE_RE.match(canon_c):
                    continue

                act_price = _extract_unit_cur_price(res)
                if act_price <= 0:
                    continue

                split_row = find_split_resource(canon_c, region_code=reg, period=period)
                if not split_row:
                    continue
                exp_price = flt(split_row.get("price_cur"))
                if exp_price <= 0:
                    continue

                if abs(act_price - exp_price) > PRICE_TOLERANCE:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-10-02",
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Сверка оплаты труда рабочих, инженеров и машинистов (РИМ) со Сплит-формой ФГИС ЦС",
                            description=(
                                f"Ставка оплаты труда по коду «{canon_c}» в позиции {pos} ({work_code}) ЛСР ({lsr_num}) "
                                f"не соответствует значению из Сплит-формы ФГИС ЦС (регион {reg}, {period})."
                            ),
                            expected=f"{exp_price:.2f} руб.",
                            actual=f"{act_price:.2f} руб.",
                            severity="Ошибка",
                        )
                    )
    return issues

@register_rule(
    code="BASE-10-03",
    name="Сверка текущих сметных цен ресурсов и индексов ГОСР (РИМ) со Сплит-формой ФГИС ЦС",
    stage=STAGE,
    group=GROUP,
)
def base_10_03_split_resource_prices(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr, reg, period in _iter_rim_lsr_with_split(package):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            pos = str(item.get("num", ""))
            candidates = []
            if not item.get("is_work", True):
                candidates.append(item)
            for sub in item.get("resources") or []:
                candidates.append(sub)

            for res in candidates:
                raw_code = str(res.get("raw_code") or res.get("code") or "").strip()
                if not raw_code or raw_code == "999-9900" or raw_code.upper().startswith(NON_BASE_PREFIXES):
                    continue
                _, clean_c = split_prefix_and_code(raw_code)
                canon_c = normalize_resource_code(clean_c)
                if not canon_c or LABOR_CODE_RE.match(canon_c) or re.match(r"^\d{2}\.\d+\.\d{2}\.\d{2}$", canon_c):
                    continue

                split_row = find_split_resource(canon_c, region_code=reg, period=period)
                if not split_row and re.match(r"^(?:\d{2}-\d{2}-|\d{2}-\d+$)", canon_c):
                    split_row = find_split_transport(canon_c, region_code=reg, period=period)
                if not split_row:
                    continue

                exp_cur = flt(split_row.get("price_cur"))
                exp_idx = flt(split_row.get("index_val"))
                act_cur = _extract_unit_cur_price(res)
                act_idx = flt(res.get("index_val"))

                if exp_cur > 0 and act_cur > 0 and abs(act_cur - exp_cur) > PRICE_TOLERANCE:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-10-03",
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Сверка текущих сметных цен ресурсов и индексов ГОСР (РИМ) со Сплит-формой ФГИС ЦС",
                            description=(
                                f"Текущая сметная цена ресурса «{raw_code}» в позиции {pos} ЛСР ({lsr_num}) "
                                f"не соответствует прямой цене в Сплит-форме ФГИС ЦС (регион {reg}, {period})."
                            ),
                            expected=f"{exp_cur:.2f} руб.",
                            actual=f"{act_cur:.2f} руб.",
                            severity="Ошибка",
                        )
                    )
                elif exp_idx > 0 and act_idx > 0 and abs(act_idx - exp_idx) > INDEX_TOLERANCE:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-10-03",
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Сверка текущих сметных цен ресурсов и индексов ГОСР (РИМ) со Сплит-формой ФГИС ЦС",
                            description=(
                                f"Индекс изменения сметной стоимости ресурса «{raw_code}» в позиции {pos} ЛСР ({lsr_num}) "
                                f"не соответствует индексу ГОСР из Сплит-формы ФГИС ЦС (регион {reg}, {period})."
                            ),
                            expected=f"{exp_idx:.2f}",
                            actual=f"{act_idx:.2f}",
                            severity="Ошибка",
                        )
                    )
    return issues
