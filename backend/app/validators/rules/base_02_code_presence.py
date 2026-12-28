from typing import List
from app.validators.engine import register_rule, AuditIssue
from app.validators.rules.snb_helpers import (
    NON_BASE_PREFIXES,
    split_prefix_and_code,
    detect_base_year,
    extract_addon_from_lsr,
    lookup_norm_strict_edition,
    normalize_resource_code,
    is_pnr_item,
)
STAGE = "Этап 1. Аудит нормативной базы и состава сметных позиций"
GROUP = "Верификация шифров расценок и ресурсной части по ФСНБ"

AGGREGATE_LABOR_CODES = {"1", "1.1", "2", "2.1"}

@register_rule(
    code="BASE-02-01",
    name="Поиск шифра единичной расценки в актуальной редакции ФСНБ",
    stage=STAGE,
    group=GROUP,
)
def base_02_01_norm_code_in_fsnb(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue

            raw_code = str(item.get("code") or "").strip()
            if not raw_code or raw_code.upper().startswith(NON_BASE_PREFIXES):
                continue

            prefix, clean_code = split_prefix_and_code(raw_code)
            if not clean_code:
                continue

            base_year = detect_base_year(lsr, prefix)
            supplement = extract_addon_from_lsr(lsr) if base_year == "2022" else None

            found = lookup_norm_strict_edition(lsr, item)
            if found is None:
                ed_label = f" (доп. {supplement})" if supplement and base_year == "2022" else ""
                issues.append(
                    AuditIssue(
                        rule_code="BASE-02-01",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=str(item.get("num", "")),
                        check_name="Поиск шифра единичной расценки в актуальной редакции ФСНБ",
                        description=(
                            f"Шифр норматива «{raw_code}» (поз. {item.get('num', '')} ЛСР {lsr_num}) "
                            f"отсутствует в базе ФСНБ-{base_year}{ed_label} текущей редакции."
                        ),
                        expected=f"Наличие шифра {raw_code} в ФСНБ-{base_year}{ed_label}",
                        actual="Шифр отсутствует в указанной редакции СНБ",
                        severity="Ошибка",
                    )
                )
    return issues

@register_rule(
    code="BASE-02-02",
    name="Контроль полноты ресурсной части норматива по эталону ФСНБ",
    stage=STAGE,
    group=GROUP,
)
def base_02_02_resource_code_in_norm(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        method = str(lsr.get("method") or "").upper()

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue

            sub_resources = item.get("resources") or []
            db_norm = lookup_norm_strict_edition(lsr, item)
            if db_norm is None:
                continue

            db_res_list = db_norm.get("resources") or []
            if not db_res_list:
                continue
            db_required_codes = {
                normalize_resource_code(r.get("res_code")).upper()
                for r in db_res_list
                if str(r.get("res_code") or "").strip()
                and str(r.get("res_code") or "").strip() not in AGGREGATE_LABOR_CODES
                and str(r.get("res_code") or "").strip() not in ("999-9899", "999-9900")
                and int(r.get("is_abstract") or 0) == 0
            }
            if not db_required_codes:
                continue

            pnr_flag = is_pnr_item(item)
            xml_canon_codes: set[str] = set()
            for res in sub_resources:
                raw_r = str(res.get("raw_code") or res.get("code") or "").strip()
                if not raw_r or raw_r in ("999-9899", "999-9900") or raw_r.upper().startswith(NON_BASE_PREFIXES):
                    continue
                _, clean_r = split_prefix_and_code(raw_r)
                canon_r = normalize_resource_code(clean_r, is_pnr=pnr_flag).upper()
                if canon_r:
                    xml_canon_codes.add(canon_r)


            if method == "БИМ" and not xml_canon_codes:
                continue

            missing = sorted(db_required_codes - xml_canon_codes)
            if missing:
                pos = str(item.get("num", ""))
                norm_code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="BASE-02-02",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Контроль полноты ресурсной части норматива по эталону ФСНБ",
                        description=(
                            f"В позиции {pos} ({norm_code}) ЛСР ({lsr_num}) отсутствуют обязательные ресурсы "
                            f"из состава норматива ФСНБ: {', '.join(missing[:6])}."
                        ),
                        expected=", ".join(sorted(db_required_codes)[:6]),
                        actual=", ".join(sorted(xml_canon_codes)[:6]) or "Ресурсы не указаны",
                        severity="Ошибка",
                    )
                )
    return issues
