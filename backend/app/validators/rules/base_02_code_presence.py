from typing import List
from app.validators.engine import register_rule, AuditIssue
from app.validators.rules.snb_helpers import (
    NON_BASE_PREFIXES,
    WORK_PREFIXES,
    RES_PREFIXES,
    split_prefix_and_code,
    detect_base_year,
    extract_addon_from_lsr,
    lookup_norm_for_item,
    lookup_resource_for_code,
)

STAGE = "Сверка с Базой"
GROUP = "Проверка наличия кода норматива в ФСНБ"


@register_rule(
    code="BASE-02-01",
    name="Проверка наличия в СНБ шифра норматива",
    stage=STAGE,
    group=GROUP,
)
def base_02_01_norm_code_in_fsnb(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            raw_code = str(item.get("code") or "").strip()
            if not raw_code or raw_code.upper().startswith(NON_BASE_PREFIXES):
                continue

            prefix, clean_code = split_prefix_and_code(raw_code)
            if not clean_code:
                continue

            base_year = detect_base_year(lsr, prefix)
            supplement = extract_addon_from_lsr(lsr) if base_year == "2022" else None
            pref_u = (prefix or "").upper()
            is_work = bool(item.get("is_work")) or pref_u.startswith(WORK_PREFIXES)

            found = None
            if is_work:
                found = lookup_norm_for_item(lsr, item)
            else:
                found = lookup_resource_for_code(lsr, raw_code)
                if found is None and pref_u.startswith(RES_PREFIXES):
                    found = lookup_norm_for_item(lsr, item)

            if found is None:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-02-01",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=str(item.get("num", "")),
                        check_name="Проверка наличия в СНБ шифра норматива",
                        description=(
                            f"Шифр норматива «{raw_code}» (поз. {item.get('num', '')} ЛСР {lsr_num}) "
                            f"не найден в базе ФСНБ-{base_year}"
                            f"{f' (доп. {supplement})' if supplement and base_year == '2022' else ''}."
                        ),
                        expected=f"Наличие шифра {raw_code} в ФСНБ-{base_year}",
                        actual="Шифр отсутствует в базе",
                        severity="Ошибка",
                    )
                )
    return issues
