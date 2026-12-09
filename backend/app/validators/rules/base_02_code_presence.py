import re
from typing import List, Optional, Tuple
from app.validators.engine import register_rule, AuditIssue
from app.services.fsnb_service import find_norm, find_resource

STAGE = "Сверка с Базой"
GROUP = "Проверка наличия кода норматива в ФСНБ"

NON_BASE_PREFIXES = ("ТЦ_", "ТЦ-", "КА_", "ПРАЙС", "СЧЕТ", "КП", "ПЕРЕВОЗ", "ПГ_")
WORK_PREFIXES = ("ГЭСНМР", "ГЭСНП", "ГЭСНМ", "ГЭСНР", "ГЭСН", "ФЕРМР", "ФЕРП", "ФЕРМ", "ФЕРР", "ФЕР", "ФССЦПГ")
RES_PREFIXES = ("ФСБЦ", "ФСЭМ", "ФССЦ", "ТСЭМ", "ТССЦ")


def _split_prefix_and_code(raw_code: str) -> Tuple[Optional[str], str]:
    c = raw_code.strip()
    if not c:
        return None, ""
    m = re.match(
        r"^(ГЭСНмр|ГЭСНп|ГЭСНм|ГЭСНр|ГЭСН|ФЕРмр|ФЕРп|ФЕРм|ФЕРр|ФЕР|ФСБЦ|ФСЭМ|ФССЦпг|ФССЦ|ТСЭМ|ТССЦ)[\s\-_:]+(.+)$",
        c,
        re.IGNORECASE,
    )
    if m:
        return m.group(1), m.group(2).strip()
    return None, c


def _detect_base_year(lsr: dict, prefix: Optional[str]) -> str:
    snb_type = str(lsr.get("snb_type") or lsr.get("snb_name") or "").upper()
    method = str(lsr.get("method") or "").upper()
    pref_u = (prefix or "").upper()
    if "2020" in snb_type or method == "БИМ" or pref_u.startswith(("ФЕР", "ФССЦ", "ФСЭМ")):
        return "2020"
    return "2022"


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
        supplement = str(lsr.get("snb_addon") or "").strip() or None

        for item in lsr.get("items", []):
            raw_code = str(item.get("code") or "").strip()
            if not raw_code or raw_code.upper().startswith(NON_BASE_PREFIXES):
                continue

            prefix, clean_code = _split_prefix_and_code(raw_code)
            if not clean_code:
                continue

            base_year = _detect_base_year(lsr, prefix)
            pref_u = (prefix or "").upper()
            is_work = bool(item.get("is_work")) or pref_u.startswith(WORK_PREFIXES)

            found = None
            if is_work:
                found = find_norm(clean_code, code_prefix=prefix, supplement=supplement, base_year=base_year)
                if found is None and prefix:
                    found = find_norm(clean_code, code_prefix=None, supplement=supplement, base_year=base_year)
            else:
                found = find_resource(clean_code, supplement=supplement, base_year=base_year)
                if found is None and pref_u.startswith(RES_PREFIXES):
                    found = find_norm(clean_code, code_prefix=prefix, supplement=supplement, base_year=base_year)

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
