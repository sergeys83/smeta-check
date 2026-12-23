import re
from typing import List, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Перекрестные проверки"
GROUP = "Проверка наличия ЛСР (по номерам), указанных в ОСР"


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


def _item_key(item: dict, parent_kind: str) -> Tuple[str, str]:
    s_num = str(item.get("short_num") or "").strip()
    kind = item.get("change_kind") or _detect_kind(
        item.get("reason", ""), item.get("link_file", ""), item.get("name", "")
    )
    if kind == "regular" and parent_kind in ("add", "exclude"):
        kind = parent_kind
    return (s_num, kind)


@register_rule(
    code="CC-03-01",
    name="Проверка наличия ЛСР, указанного в ОСР",
    stage=STAGE,
    group=GROUP,
)
def check_lsr_from_osr_in_package(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет, что все ЛСР, перечисленные внутри ОСР (с учётом доб./искл.), присутствуют в пакете."""
    issues: List[AuditIssue] = []
    osr_list = package.get("ОСР", [])
    lsr_list = package.get("ЛСР", [])
    if not osr_list:
        return issues

    lsr_keys = {_doc_key(lsr) for lsr in lsr_list if lsr.get("short_num")}
    lsr_nums = {k[0] for k in lsr_keys}

    for osr in osr_list:
        _, osr_kind = _doc_key(osr)
        for item in osr.get("items", []):
            s_num, item_kind = _item_key(item, osr_kind)
            if not s_num:
                continue
            found = (s_num, item_kind) in lsr_keys or (item_kind == "regular" and s_num in lsr_nums)
            if not found:
                suffix = " (доб.)" if item_kind == "add" else (" (искл.)" if item_kind == "exclude" else "")
                issues.append(
                    AuditIssue(
                        rule_code="CC-03-01",
                        filename=osr["filename"],
                        stage=STAGE,
                        doc_type="ОСР",
                        smeta_num=osr["full_num"],
                        position=str(item.get("num", "")),
                        check_name=GROUP,
                        description=f"ЛСР ({s_num}{suffix}), указанный в ОСР ({osr['full_num']}), отсутствует в проверяемом пакете сметной документации",
                        expected=f"{s_num}{suffix}",
                        actual="-",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CC-03-02",
    name="Проверка наличия повторяющихся ЛСР, указанного в ОСР",
    stage=STAGE,
    group=GROUP,
)
def check_duplicate_lsr_in_osr(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет отсутствие дублирования одних и тех же ЛСР внутри одного ОСР."""
    issues: List[AuditIssue] = []
    for osr in package.get("ОСР", []):
        _, osr_kind = _doc_key(osr)
        seen = {}
        for item in osr.get("items", []):
            key = _item_key(item, osr_kind)
            if not key[0]:
                continue
            if key in seen:
                issues.append(
                    AuditIssue(
                        rule_code="CC-03-02",
                        filename=osr["filename"],
                        stage=STAGE,
                        doc_type="ОСР",
                        smeta_num=osr["full_num"],
                        position=str(item.get("num", "")),
                        check_name=GROUP,
                        description=f"В ОСР ({osr['full_num']}) повторно указан ЛСР ({key[0]}) (ранее в позиции {seen[key]})",
                        expected="Уникальный номер ЛСР",
                        actual=key[0],
                        severity="Ошибка",
                    )
                )
            else:
                seen[key] = str(item.get("num", ""))
    return issues