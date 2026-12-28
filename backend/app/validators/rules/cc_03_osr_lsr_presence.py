import re
from typing import List, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 3. Междокументный аудит сметного пакета"
GROUP = "Сверка перечня локальных смет в составе объектных расчетов (ОСР)"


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
    name="Наличие в пакете всех файлов ЛСР, перечисленных в ОСР",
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
                        check_name="Наличие в пакете всех файлов ЛСР, перечисленных в ОСР",
                        description=f"ЛСР ({s_num}{suffix}), указанный в ОСР ({osr['full_num']}), отсутствует в проверяемом пакете сметной документации",
                        expected=f"{s_num}{suffix}",
                        actual="-",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CC-03-02",
    name="Отсутствие повторного включения одного ЛСР в рамках одного ОСР",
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
                        check_name="Отсутствие повторного включения одного ЛСР в рамках одного ОСР",
                        description=f"В ОСР ({osr['full_num']}) повторно указан ЛСР ({key[0]}) (ранее в позиции {seen[key]})",
                        expected="Уникальный номер ЛСР",
                        actual=key[0],
                        severity="Ошибка",
                    )
                )
            else:
                seen[key] = str(item.get("num", ""))
    return issues
    
@register_rule(
    code="CC-03-03",
    name="Включение всех загруженных ЛСР объекта в соответствующий ОСР",
    stage=STAGE,
    group=GROUP,
)
def check_loaded_lsr_included_in_osr(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет, что каждый загруженный ЛСР включен в соответствующий ОСР (если ОСР по объекту загружен)."""
    issues: List[AuditIssue] = []
    osr_list = package.get("ОСР", [])
    lsr_list = package.get("ЛСР", [])
    if not osr_list or not lsr_list:
        return issues

    loaded_osr_prefs = {str(o.get("short_num") or "").strip() for o in osr_list if o.get("short_num")}
    mentioned_in_osr = set()
    mentioned_nums = set()
    for osr in osr_list:
        _, osr_kind = _doc_key(osr)
        for item in osr.get("items", []):
            key = _item_key(item, osr_kind)
            if key[0]:
                mentioned_in_osr.add(key)
                mentioned_nums.add(key[0])

    for lsr in lsr_list:
        s_num, kind = _doc_key(lsr)
        parts = s_num.split("-")
        if len(parts) < 2:
            continue
        parent_osr = f"{parts[0]}-{parts[1]}"
        if parent_osr not in loaded_osr_prefs:
            continue

        if (s_num, kind) not in mentioned_in_osr and not (kind == "regular" and s_num in mentioned_nums):
            issues.append(
                AuditIssue(
                    rule_code="CC-03-03",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr["filename"],
                    doc_type="ЛСР",
                    smeta_num=lsr.get("full_num", ""),
                    check_name="Включение всех загруженных ЛСР объекта в соответствующий ОСР",
                    description=f"Загруженный ЛСР ({lsr.get('full_num', s_num)}) не включен в ОСР ({parent_osr}).",
                    expected=f"Наличие {s_num} в ОСР {parent_osr}",
                    actual="Не включен в ОСР",
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(
    code="CC-03-04",
    name="Исключение двойного учета одного ЛСР в нескольких ОСР пакета",
    stage=STAGE,
    group=GROUP,
)
def check_lsr_unique_across_all_osr(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет, что один и тот же ЛСР не включен одновременно в два разных ОСР."""
    issues: List[AuditIssue] = []
    seen_global = {}
    for osr in package.get("ОСР", []):
        _, osr_kind = _doc_key(osr)
        osr_num = osr.get("full_num") or osr.get("filename", "")
        for item in osr.get("items", []):
            key = _item_key(item, osr_kind)
            if not key[0]:
                continue
            if key in seen_global and seen_global[key] != osr_num:
                issues.append(
                    AuditIssue(
                        rule_code="CC-03-04",
                        stage=STAGE,
                        group=GROUP,
                        filename=osr["filename"],
                        doc_type="ОСР",
                        smeta_num=osr_num,
                        position=str(item.get("num", "")),
                        check_name="Исключение двойного учета одного ЛСР в нескольких ОСР пакета",
                        description=(
                            f"ЛСР ({key[0]}) включен в ОСР ({osr_num}), но ранее уже учтен "
                            f"в другом ОСР ({seen_global[key]})."
                        ),
                        expected="Однократный учет ЛСР в одном ОСР",
                        actual=f"Повтор в {osr_num} и {seen_global[key]}",
                        severity="Ошибка",
                    )
                )
            else:
                seen_global[key] = osr_num
    return issues
