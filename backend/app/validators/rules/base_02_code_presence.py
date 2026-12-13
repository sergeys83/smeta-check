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
    normalize_resource_code,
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


@register_rule(
    code="BASE-02-02",
    name="Проверка наличия кода ресурса в составе норматива",
    stage=STAGE,
    group=GROUP,
)
def base_02_02_resource_code_in_norm(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue

            sub_resources = item.get("resources") or []
            if not sub_resources:
                continue

            db_norm = lookup_norm_for_item(lsr, item)
            if db_norm is None:
                continue

            db_res_list = db_norm.get("resources") or []
            if not db_res_list:
                continue

            db_codes = {
                normalize_resource_code(r.get("res_code"))
                for r in db_res_list
                if str(r.get("res_code") or "").strip()
            }

            pos = str(item.get("num", ""))
            norm_code = str(item.get("code") or "").strip()

            for res in sub_resources:
                if res.get("is_refined_override"):
                    continue
                raw_r = str(res.get("raw_code") or res.get("code") or "").strip()
                if not raw_r or raw_r == "999-9900" or raw_r.upper().startswith(NON_BASE_PREFIXES):
                    continue

                _, clean_r = split_prefix_and_code(raw_r)
                canon_r = normalize_resource_code(clean_r)
                if not canon_r:
                    continue

                if canon_r not in db_codes:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-02-02",
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Проверка наличия кода ресурса в составе норматива",
                            description=(
                                f"Код ресурса «{raw_r}» в позиции {pos} ({norm_code}) ЛСР ({lsr_num}) "
                                f"отсутствует в эталонном составе норматива в ФСНБ."
                            ),
                            expected=f"Наличие ресурса {raw_r} в составе расценки {norm_code}",
                            actual="Ресурс отсутствует в составе норматива",
                            severity="Ошибка",
                        )
                    )
    return issues
