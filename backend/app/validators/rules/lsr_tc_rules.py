import re
from typing import Dict, List, Optional
from app.validators.engine import register_rule, AuditIssue

STAGE = "Проверка ЛСР (позиции конъюнктурного анализа ТЦ_)"
GROUP_FORMAT = "Проверка формирования шифров и атрибутов позиций ТЦ_ в ЛСР"
GROUP_SYNC = "Проверка соответствия параметров позиций ТЦ_ в ЛСР и КАЦ"

TC_CODE_PATTERN = re.compile(
    r"^ТЦ_"
    r"(?P<ksr>\d{2}\.\d+\.\d{2}\.\d{2}(?:-\d{4})?)_"
    r"(?P<region>\d{2})_"
    r"(?P<inn>\d{10}|\d{12})_"
    r"(?P<date>\d{2}\.\d{2}\.\d{4})_"
    r"(?P<status>0[12])_"
    r"(?P<pos>\d+(?:\.\d+)*)$",
    re.IGNORECASE,
)


def _norm_code(code: Optional[str]) -> str:
    return re.sub(r"\s+", "", str(code or "")).strip()


def _norm_unit(u: Optional[str]) -> str:
    return re.sub(r"\s+", " ", str(u or "").lower().replace("\xa0", " ")).strip().rstrip(".")


def _get_kac_winners_map(package: dict) -> Dict[str, dict]:
    winners: Dict[str, dict] = {}
    for kac in package.get("КА", []):
        for item in kac.get("items", []):
            win = item.get("winner_offer") or {}
            code = _norm_code(win.get("offer_code") or item.get("code"))
            if code:
                winners[code] = {
                    "unit": win.get("offer_unit") or item.get("unit") or "",
                    "inn": str(win.get("inn") or "").strip(),
                    "offer_date": str(win.get("offer_date") or "").strip(),
                    "pos": str(item.get("num") or "").strip(),
                }
    return winners


@register_rule(
    code="TC-01",
    name="Проверка соответствия структуры шифра «ТЦ_» в ЛСР требованиям Методики № 421/пр",
    stage=STAGE,
    group=GROUP_FORMAT,
)
def tc_01_code_structure_in_lsr(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            code = _norm_code(item.get("code"))
            if not code.upper().startswith("ТЦ_"):
                continue

            if not TC_CODE_PATTERN.match(code):
                issues.append(
                    AuditIssue(
                        rule_code="TC-01",
                        stage=STAGE,
                        group=GROUP_FORMAT,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=str(item.get("num", "")),
                        check_name="Проверка соответствия структуры шифра «ТЦ_» в ЛСР требованиям Методики № 421/пр",
                        description=(
                            f"Шифр ресурса «{code}» в позиции {item.get('num', '')} ЛСР ({lsr_num}) "
                            f"не соответствует формату ТЦ_<КодКСР>_<КодРегиона>_<ИНН>_<ДД.ММ.ГГГГ>_<01|02>_<Поз>."
                        ),
                        expected="ТЦ_XX.X.XX.XX_XX_ИНН_ДД.ММ.ГГГГ_01_Поз",
                        actual=code,
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="TC-02",
    name="Проверка соответствия реквизитов в шифре «ТЦ_» (ИНН, позиция) данным победителя КАЦ",
    stage=STAGE,
    group=GROUP_FORMAT,
)
def tc_02_code_segments_match_kac(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    winners_map = _get_kac_winners_map(package)
    if not winners_map:
        return issues

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            code = _norm_code(item.get("code"))
            m = TC_CODE_PATTERN.match(code)
            win = winners_map.get(code)
            if not m or not win:
                continue

            code_inn = m.group("inn")
            if win["inn"] and code_inn != win["inn"]:
                issues.append(
                    AuditIssue(
                        rule_code="TC-02",
                        stage=STAGE,
                        group=GROUP_FORMAT,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=str(item.get("num", "")),
                        check_name="Проверка соответствия реквизитов в шифре «ТЦ_» (ИНН, позиция) данным победителя КАЦ",
                        description=(
                            f"ИНН поставщика в шифре ресурса ({code_inn}) в позиции {item.get('num', '')} ЛСР ({lsr_num}) "
                            f"не совпадает с ИНН победителя в КАЦ ({win['inn']})."
                        ),
                        expected=win["inn"],
                        actual=code_inn,
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="TC-03",
    name="Проверка соответствия единиц измерения позиции «ТЦ_» в КАЦ и в ЛСР",
    stage=STAGE,
    group=GROUP_SYNC,
)
def tc_03_unit_match_in_lsr(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    winners_map = _get_kac_winners_map(package)
    if not winners_map:
        return issues

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            code = _norm_code(item.get("code"))
            win = winners_map.get(code)
            if not win:
                continue

            lsr_u = str(item.get("unit") or "").strip()
            kac_u = str(win["unit"] or "").strip()
            if lsr_u and kac_u and _norm_unit(lsr_u) != _norm_unit(kac_u):
                issues.append(
                    AuditIssue(
                        rule_code="TC-03",
                        stage=STAGE,
                        group=GROUP_SYNC,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=str(item.get("num", "")),
                        check_name="Проверка соответствия единиц измерения позиции «ТЦ_» в КАЦ и в ЛСР",
                        description=(
                            f"Единица измерения ресурса ({code}) в позиции {item.get('num', '')} ЛСР ({lsr_num}) "
                            f"не совпадает с единицей измерения в КАЦ."
                        ),
                        expected=kac_u,
                        actual=lsr_u,
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="TC-04",
    name="Проверка наличия обосновывающей ссылки для ресурсов «ТЦ_» внутри расценок ЛСР",
    stage=STAGE,
    group=GROUP_SYNC,
)
def tc_04_unlinked_refined_tc_in_lsr(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            if item.get("has_unlinked_refined"):
                issues.append(
                    AuditIssue(
                        rule_code="TC-04",
                        stage=STAGE,
                        group=GROUP_SYNC,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=str(item.get("num", "")),
                        check_name="Проверка наличия обосновывающей ссылки для ресурсов «ТЦ_» внутри расценок ЛСР",
                        description=(
                            f"В позиции {item.get('num', '')} ЛСР ({lsr_num}) применен ресурс с шифром «ТЦ_...» "
                            f"без привязки к ресурсу-обоснованию (<LinkResource>)."
                        ),
                        expected="Наличие привязки <LinkResource>",
                        actual="Привязка отсутствует",
                        severity="Замечание",
                    )
                )
    return issues
