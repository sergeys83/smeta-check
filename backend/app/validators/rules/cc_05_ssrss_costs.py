import re
from typing import Dict, List, Optional, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 3. Междокументный аудит сметного пакета"
GROUP = "Проверка в ССРСС показателей величины сметной стоимости в целом и в разрезе видов затрат"


def _strip_prefix(num_str: str, prefix: str) -> str:
    s = str(num_str or "").strip()
    if s.upper().startswith(prefix.upper()):
        s = s[len(prefix):].strip()
    return s


def _detect_kind(*parts: str) -> str:
    raw = " ".join(str(p or "") for p in parts).lower()
    if re.search(r"(?:^|[\s(._-])искл(?:[\s)._-]|$)", raw) or "исключ" in raw:
        return "exclude"
    if re.search(r"(?:^|[\s(._-])(?:доб|доп)(?:[\s)._-]|$)", raw) or "добавл" in raw:
        return "add"
    return "regular"


def _doc_key(doc: dict) -> Tuple[str, str]:
    s_num = str(doc.get("short_num") or "").strip()
    kind = doc.get("change_kind") or _detect_kind(
        doc.get("full_num", ""), doc.get("filename", ""), doc.get("name", "")
    )
    return (s_num, kind)


def _match_doc(
    item: dict,
    by_key: Dict[Tuple[str, str], dict],
    by_short: Dict[str, dict],
) -> Optional[dict]:
    short_num = str(item.get("short_num") or "").strip()
    if not short_num:
        return None
    kind = item.get("change_kind") or _detect_kind(
        item.get("reason", ""), item.get("link_file", ""), item.get("link", ""), item.get("name", "")
    )
    if (short_num, kind) in by_key:
        return by_key[(short_num, kind)]
    if kind == "regular" and short_num in by_short:
        return by_short[short_num]
    return None


def _compare_ssrss_cost(package: dict, cost_key: str, cost_label: str, rule_code: str) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    osr_by_key: Dict[Tuple[str, str], dict] = {}
    osr_by_short: Dict[str, dict] = {}
    for d in package.get("ОСР", []):
        s_num, kind = _doc_key(d)
        if not s_num:
            continue
        osr_by_key[(s_num, kind)] = d
        if s_num not in osr_by_short or kind == "regular":
            osr_by_short[s_num] = d

    lsr_by_key: Dict[Tuple[str, str], dict] = {}
    lsr_by_short: Dict[str, dict] = {}
    for d in package.get("ЛСР", []):
        s_num, kind = _doc_key(d)
        if not s_num:
            continue
        lsr_by_key[(s_num, kind)] = d
        if s_num not in lsr_by_short or kind == "regular":
            lsr_by_short[s_num] = d

    for ssr in package.get("ССРСС", []):
        ssr_clean = _strip_prefix(ssr.get("full_num") or ssr.get("short_num"), "ССРСС")
        ssr_clean = _strip_prefix(ssr_clean, "ССР")
        level = ssr.get("price_level", "current")
        level_text = "базисном" if level == "base" else "текущем"

        for item in ssr.get("items", []):
            short_num = item.get("short_num", "")
            ssr_val = round(float(item.get(cost_key, 0.0)), 2)

            osr = _match_doc(item, osr_by_key, osr_by_short)
            if osr is not None:
                osr_clean = _strip_prefix(osr.get("full_num") or short_num, "ОСР")
                ref_val = round(float(osr.get(cost_key, 0.0)), 2)
                if abs(ssr_val - ref_val) > 0.015:
                    issues.append(
                        AuditIssue(
                            rule_code=rule_code,
                            stage=STAGE,
                            filename=ssr["filename"],
                            doc_type="ССРСС",
                            smeta_num=ssr.get("full_num", ""),
                            position=str(item.get("num", "")),
                            check_name=GROUP,
                            description=(
                                f"{cost_label} в позиции ({item.get('num', '')}) ССРСС ({ssr_clean}) "
                                f"в {level_text} уровне цен не соответствует показателю в ОСР ({osr_clean})."
                            ),
                            expected=f"{ref_val:.2f}",
                            actual=f"{ssr_val:.2f}",
                            severity="Ошибка",
                        )
                    )
                continue

            lsr = _match_doc(item, lsr_by_key, lsr_by_short)
            if lsr is not None:
                lsr_clean = _strip_prefix(lsr.get("full_num") or short_num, "ЛСР")
                if level == "base":
                    ref_val = round(float(lsr.get(f"{cost_key}_base_rub", 0.0)) / 1000.0, 2)
                else:
                    ref_val = round(float(lsr.get(f"{cost_key}_rub", 0.0)) / 1000.0, 2)

                if abs(ssr_val - ref_val) > 0.015:
                    issues.append(
                        AuditIssue(
                            rule_code=rule_code,
                            stage=STAGE,
                            filename=ssr["filename"],
                            doc_type="ССРСС",
                            smeta_num=ssr.get("full_num", ""),
                            position=str(item.get("num", "")),
                            check_name=GROUP,
                            description=(
                                f"{cost_label} в позиции ({item.get('num', '')}) ССРСС ({ssr_clean}) "
                                f"в {level_text} уровне цен не соответствует показателю в ЛСР ({lsr_clean})."
                            ),
                            expected=f"{ref_val:.2f}",
                            actual=f"{ssr_val:.2f}",
                            severity="Ошибка",
                        )
                    )
    return issues


@register_rule(
    code="CC-05-01",
    name="Сверка итоговой стоимости ОСР/ЛСР с графой 8 (Всего) позиции ССРСС",
    stage=STAGE,
    group=GROUP,
)
def cc_05_01_ssrss_total(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_ssrss_cost(package, "total", "Итоговая сметная стоимость", "CC-05-01")


@register_rule(
    code="CC-05-02",
    name="Сверка стоимости строительных работ с графой 4 ССРСС",
    stage=STAGE,
    group=GROUP,
)
def cc_05_02_ssrss_mounting(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_ssrss_cost(package, "mounting", "Сметная стоимость монтажных работ", "CC-05-02")


@register_rule(
    code="CC-05-03",
    name="Сверка стоимости монтажных работ с графой 5 ССРСС",
    stage=STAGE,
    group=GROUP,
)
def cc_05_03_ssrss_equipment(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_ssrss_cost(package, "equipment", "Сметная стоимость оборудования", "CC-05-03")


@register_rule(
    code="CC-05-04",
    name="Сверка стоимости оборудования с графой 6 ССРСС",
    stage=STAGE,
    group=GROUP,
)
def cc_05_04_ssrss_other(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_ssrss_cost(package, "other", "Сметная стоимость прочих затрат", "CC-05-04")


@register_rule(
    code="CC-05-05",
    name="Сверка стоимости прочих затрат с графой 7 ССРСС",
    stage=STAGE,
    group=GROUP,
)
def cc_05_05_ssrss_building(package: dict, ctx: dict) -> List[AuditIssue]:
    return _compare_ssrss_cost(package, "building", "Сметная стоимость строительных работ", "CC-05-05")

@register_rule(
    code="CC-05-06",
    name="Исключение ПНР «под нагрузкой» из стоимости строительства в ССРСС (п. 129 Методики № 421/пр)",
    stage=STAGE,
    group=GROUP,
)
def cc_05_06_pnr_idle_and_load_transfer(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет, что при наличии в ЛСР ПНР под нагрузкой они не включены в ССРСС на строительство (гл. 1–12)."""
    issues: List[AuditIssue] = []
    lsr_by_short = {
        str(d.get("short_num") or "").strip(): d
        for d in package.get("ЛСР", [])
        if d.get("short_num")
    }

    for ssr in package.get("ССРСС", []):
        level = ssr.get("price_level", "current")
        for item in ssr.get("items", []):
            lsr = lsr_by_short.get(str(item.get("short_num") or "").strip())
            if not lsr:
                continue
            load_rub = float(lsr.get("load_total_rub") or 0.0)
            idle_rub = float(lsr.get("idle_total_base_rub" if level == "base" else "idle_total_rub") or 0.0)
            total_rub = float(lsr.get("total_base_rub" if level == "base" else "total_rub") or 0.0)
            ssr_val = round(float(item.get("total") or 0.0), 2)

            if load_rub > 0 and idle_rub > 0 and abs(ssr_val - round(total_rub / 1000.0, 2)) <= 0.02:
                issues.append(
                    AuditIssue(
                        rule_code="CC-05-06",
                        stage=STAGE,
                        group=GROUP,
                        filename=ssr["filename"],
                        doc_type="ССРСС",
                        smeta_num=ssr.get("full_num", ""),
                        position=str(item.get("num", "")),
                        check_name="Исключение ПНР «под нагрузкой» из стоимости строительства в ССРСС (п. 129 Методики № 421/пр)",
                        description=(
                            f"В позицию ({item.get('num', '')}) ССРСС перенесена полная стоимость ЛСР ({lsr.get('full_num', '')}), "
                            f"включающая ПНР под нагрузкой, которые по п. 129 Методики № 421/пр относятся на основную деятельность."
                        ),
                        expected=f"{round(idle_rub / 1000.0, 2):.2f} тыс. руб. (только ПНР вхолостую)",
                        actual=f"{ssr_val:.2f} тыс. руб.",
                        severity="Ошибка",
                    )
                )
    return issues
