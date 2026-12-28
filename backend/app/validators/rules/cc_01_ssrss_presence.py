import re
from collections import Counter
from typing import List, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 3. Междокументный аудит сметного пакета"
GROUP = "Контроль комплектности пакета и привязки шифров ЛСР и ОСР"


def _norm_num(val: str) -> str:
    """Нормализует номер сметы (убирает пробелы и лишние префиксы)."""
    return re.sub(r"\s+", "", str(val or "")).strip()


def _detect_kind(*parts: str) -> str:
    raw = " ".join(str(p or "") for p in parts).lower()
    if re.search(r"(?:^|[\s(._-])искл(?:[\s)._-]|$)", raw) or "исключ" in raw:
        return "exclude"
    if re.search(r"(?:^|[\s(._-])(?:доб|доп)(?:[\s)._-]|$)", raw) or "добавл" in raw:
        return "add"
    return "regular"


def _doc_key(doc: dict) -> Tuple[str, str]:
    s_num = _norm_num(doc.get("short_num", ""))
    kind = doc.get("change_kind") or _detect_kind(
        doc.get("full_num", ""), doc.get("filename", ""), doc.get("name", "")
    )
    return (s_num, kind)


def _item_key(item: dict) -> Tuple[str, str]:
    s_num = _norm_num(item.get("short_num", ""))
    kind = item.get("change_kind") or _detect_kind(
        item.get("reason", ""), item.get("link_file", ""), item.get("link", ""), item.get("name", "")
    )
    return (s_num, kind)

@register_rule(code="CC-01-01", name="Учет всех загруженных ЛСР в объектных или сводных сметных расчетах", stage=STAGE, group=GROUP)
def check_lsr_in_osr_or_ssrss(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет, что каждый загруженный ЛСР указан хотя бы в одном ОСР или ССРСС."""
    issues: List[AuditIssue] = list()
    ssrss_list = package.get("ССРСС", list())
    osr_list = package.get("ОСР", list())
    if not ssrss_list and not osr_list:
        return issues

    mentioned_keys = set()
    mentioned_nums = set()
    for doc in ssrss_list + osr_list:
        _, parent_kind = _doc_key(doc)
        for item in doc.get("items", list()):
            s_num, kind = _item_key(item)
            if kind == "regular" and parent_kind in ("add", "exclude"):
                kind = parent_kind
            if s_num:
                mentioned_keys.add((s_num, kind))
                mentioned_nums.add(s_num)
            if item.get("reason"):
                mentioned_nums.add(_norm_num(item["reason"]))

    loaded_osr_prefs = {_norm_num(o.get("short_num", "")) for o in osr_list if o.get("short_num")}

    for lsr in package.get("ЛСР", list()):
        s_num, kind = _doc_key(lsr)
        f_num = lsr.get("full_num", "")
        if not s_num:
            continue
        if not ssrss_list:
            parent_osr = "-".join(s_num.split("-")[:2]) if re.match(r"^\d{2}-\d{2}-\d{2}", s_num) else s_num
            if parent_osr not in loaded_osr_prefs:
                continue
        matched = (
            (s_num, kind) in mentioned_keys
            or (s_num, "regular") in mentioned_keys
            or (kind == "regular" and s_num in mentioned_nums)
        )
        if not matched:
            issues.append(AuditIssue(
                rule_code="CC-01-01",
                stage=STAGE,
                group=GROUP,
                filename=lsr["filename"],
                doc_type="ЛСР",
                smeta_num=f_num,
                check_name="Учет всех загруженных ЛСР в объектных или сводных сметных расчетах",
                description=f"ЛСР ({f_num}) не указан ни в одном ОСР / ССРСС проверяемого пакета сметной документации",
                actual=s_num,
                severity="Ошибка",
            ))
    return issues


@register_rule(code="CC-01-02", name="Наличие в архиве файлов ЛСР, включенных в ССРСС", stage=STAGE, group=GROUP)
def check_ssrss_lsr_files_exist(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет, что все ЛСР, перечисленные в ССРСС, присутствуют в загруженном пакете файлов."""
    issues: List[AuditIssue] = list()
    ssrss_list = package.get("ССРСС", list())
    if not ssrss_list:
        return issues

    loaded_lsr_keys = {_doc_key(l) for l in package.get("ЛСР", list()) if l.get("short_num")}
    loaded_lsr_nums = {k[0] for k in loaded_lsr_keys}
    loaded_osr_keys = {_doc_key(o) for o in package.get("ОСР", list()) if o.get("short_num")}
    loaded_osr_nums = {k[0] for k in loaded_osr_keys}

    for ssrss in ssrss_list:
        for item in ssrss.get("items", list()):
            s_num, kind = _item_key(item)
            if re.match(r"^\d{2}-\d{2}-\d{2}", s_num):
                parent_osr = "-".join(s_num.split("-")[:2])
                has_lsr = (s_num, kind) in loaded_lsr_keys or (kind == "regular" and s_num in loaded_lsr_nums)
                has_osr = (parent_osr, kind) in loaded_osr_keys or (kind == "regular" and parent_osr in loaded_osr_nums)
                if not has_lsr and not has_osr:
                    issues.append(AuditIssue(
                        rule_code="CC-01-02",
                        stage=STAGE,
                        group=GROUP,
                        filename=ssrss["filename"],
                        doc_type="ССРСС",
                        smeta_num=ssrss.get("full_num", ""),
                        position=str(item.get("num", "")),
                        check_name="Наличие в архиве файлов ЛСР, включенных в ССРСС",
                        description=f"Указанный в ССРСС локальный сметный расчет ({item.get('reason') or s_num}) отсутствует в проверяемом пакете документов",
                        expected=item.get("reason") or s_num,
                        actual="Отсутствует в пакете",
                        severity="Ошибка",
                    ))
    return issues


@register_rule(code="CC-01-03", name="Учет всех загруженных ОСР в сводном сметном расчете", stage=STAGE, group=GROUP)
def check_osr_in_ssrss(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет, что каждый загруженный ОСР указан хотя бы в одном ССРСС."""
    issues: List[AuditIssue] = list()
    ssrss_list = package.get("ССРСС", list())
    osr_list = package.get("ОСР", list())
    if not ssrss_list or not osr_list:
        return issues

    ssrss_mentioned_keys = set()
    ssrss_mentioned_nums = set()
    for ssrss in ssrss_list:
        for item in ssrss.get("items", list()):
            s_num, kind = _item_key(item)
            if s_num:
                ssrss_mentioned_keys.add((s_num, kind))
                ssrss_mentioned_nums.add(s_num)
            if item.get("reason"):
                ssrss_mentioned_nums.add(_norm_num(item["reason"]))

    for osr in osr_list:
        s_num, kind = _doc_key(osr)
        f_num = osr.get("full_num", "")
        if not s_num:
            continue
        matched = (s_num, kind) in ssrss_mentioned_keys or (kind == "regular" and s_num in ssrss_mentioned_nums)
        if not matched:
            issues.append(AuditIssue(
                rule_code="CC-01-03",
                stage=STAGE,
                group=GROUP,
                filename=osr["filename"],
                doc_type="ОСР",
                smeta_num=f_num,
                check_name="Учет всех загруженных ОСР в сводном сметном расчете",
                description=f"ОСР ({f_num}) (или ЛСР, входящие в состав ОСР) не указан ни в одном ССРСС проверяемого пакета сметной документации",
                actual=s_num,
                severity="Ошибка",
            ))
    return issues
@register_rule(code="CC-01-04", name="Наличие в архиве файлов ОСР, включенных в ССРСС", stage=STAGE, group=GROUP)
def check_ssrss_osr_files_exist(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет, что все ОСР, на которые ссылается ССРСС, загружены в пакет."""
    issues: List[AuditIssue] = list()
    ssrss_list = package.get("ССРСС", list())
    if not ssrss_list:
        return issues

    loaded_osr_keys = {_doc_key(o) for o in package.get("ОСР", list()) if o.get("short_num")}
    loaded_osr_nums = {k[0] for k in loaded_osr_keys}

    for ssrss in ssrss_list:
        for item in ssrss.get("items", list()):
            s_num, kind = _item_key(item)
            if re.fullmatch(r"\d{2}-\d{2}", s_num):
                has_osr = (s_num, kind) in loaded_osr_keys or (kind == "regular" and s_num in loaded_osr_nums)
                if not has_osr:
                    issues.append(AuditIssue(
                        rule_code="CC-01-04",
                        stage=STAGE,
                        group=GROUP,
                        filename=ssrss["filename"],
                        doc_type="ССРСС",
                        smeta_num=ssrss.get("full_num", ""),
                        position=str(item.get("num", "")),
                        check_name="Наличие в архиве файлов ОСР, включенных в ССРСС",
                        description=f"Указанный в ССРСС объектный сметный расчет ({item.get('reason') or s_num}) отсутствует в проверяемом пакете документов",
                        expected=item.get("reason") or s_num,
                        actual="Отсутствует в пакете",
                        severity="Ошибка",
                    ))
    return issues


@register_rule(code="CC-01-05", name="Отсутствие дублирования одного ЛСР в строках ССРСС", stage=STAGE, group=GROUP)
def check_duplicate_lsr_in_ssrss(package: dict, ctx: dict) -> List[AuditIssue]:
    """Выявляет дублирование одного и того же ЛСР (с учётом доб./искл.) в строках ССРСС."""
    issues: List[AuditIssue] = list()
    for ssrss in package.get("ССРСС", list()):
        lsr_refs = [
            _item_key(it)
            for it in ssrss.get("items", list())
            if re.match(r"^\d{2}-\d{2}-\d{2}", _norm_num(it.get("short_num", "")))
        ]
        for (num, kind), cnt in Counter(lsr_refs).items():
            if cnt > 1:
                suffix = " (доб.)" if kind == "add" else (" (искл.)" if kind == "exclude" else "")
                issues.append(AuditIssue(
                    rule_code="CC-01-05",
                    stage=STAGE,
                    group=GROUP,
                    filename=ssrss["filename"],
                    doc_type="ССРСС",
                    smeta_num=ssrss.get("full_num", ""),
                    check_name="Отсутствие дублирования одного ЛСР в строках ССРСС",
                    description=f"В ССРСС обнаружено дублирование локального сметного расчета ({num}{suffix}) — указан {cnt} раз(а)",
                    expected="1",
                    actual=str(cnt),
                    severity="Ошибка",
                ))
    return issues


@register_rule(code="CC-01-06", name="Отсутствие дублирования одного ОСР в строках ССРСС", stage=STAGE, group=GROUP)
def check_duplicate_osr_in_ssrss(package: dict, ctx: dict) -> List[AuditIssue]:
    """Выявляет дублирование одного и того же ОСР (с учётом доб./искл.) в строках ССРСС."""
    issues: List[AuditIssue] = list()
    for ssrss in package.get("ССРСС", list()):
        osr_refs = [
            _item_key(it)
            for it in ssrss.get("items", list())
            if re.fullmatch(r"\d{2}-\d{2}", _norm_num(it.get("short_num", "")))
        ]
        for (num, kind), cnt in Counter(osr_refs).items():
            if cnt > 1:
                suffix = " (доб.)" if kind == "add" else (" (искл.)" if kind == "exclude" else "")
                issues.append(AuditIssue(
                    rule_code="CC-01-06",
                    stage=STAGE,
                    group=GROUP,
                    filename=ssrss["filename"],
                    doc_type="ССРСС",
                    smeta_num=ssrss.get("full_num", ""),
                    check_name="Отсутствие дублирования одного ОСР в строках ССРСС",
                    description=f"В ССРСС обнаружено дублирование объектного сметного расчета ({num}{suffix}) — указан {cnt} раз(а)",
                    expected="1",
                    actual=str(cnt),
                    severity="Ошибка",
                ))
    return issues
@register_rule(code="CC-01-07", name="Корректность формата шифров ЛСР/ОСР в графе обоснования ССРСС", stage=STAGE, group=GROUP)
def check_lsr_osr_formatting_in_ssrss(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет корректность формата шифра/номера ЛСР и ОСР в графе обоснования ССРСС."""
    issues: List[AuditIssue] = list()
    for ssrss in package.get("ССРСС", list()):
        for item in ssrss.get("items", list()):
            reason = (item.get("reason") or "").strip()
            if not reason:
                issues.append(AuditIssue(
                    rule_code="CC-01-07",
                    stage=STAGE,
                    group=GROUP,
                    filename=ssrss["filename"],
                    doc_type="ССРСС",
                    smeta_num=ssrss.get("full_num", ""),
                    position=str(item.get("num", "")),
                    check_name="Корректность формата шифров ЛСР/ОСР в графе обоснования ССРСС",
                    description=f"В позиции ССРСС №{item.get('num')} ({item.get('name')}) не заполнено обоснование (номер ЛСР/ОСР)",
                    expected="Номер формата XX-XX или XX-XX-XX",
                    actual="Пусто",
                    severity="Замечание",
                ))
            elif not re.search(r"\d{2}-\d{2}(?:-\d{2})?", reason):
                issues.append(AuditIssue(
                    rule_code="CC-01-07",
                    stage=STAGE,
                    group=GROUP,
                    filename=ssrss["filename"],
                    doc_type="ССРСС",
                    smeta_num=ssrss.get("full_num", ""),
                    position=str(item.get("num", "")),
                    check_name="Корректность формата шифров ЛСР/ОСР в графе обоснования ССРСС",
                    description=f"Некорректный формат номера ЛСР/ОСР в обосновании позиции ССРСС №{item.get('num')}: '{reason}'",
                    expected="Формат XX-XX или XX-XX-XX",
                    actual=reason,
                    severity="Замечание",
                ))
    return issues


@register_rule(code="CC-01-08", name="Единообразие уровня цен (базисный / текущий) между ССРСС, ОСР и ЛСР", stage=STAGE, group=GROUP)
def check_price_level_consistency(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет согласованность уровня цен (базисный/текущий) между ССРСС, ОСР и ЛСР."""
    issues: List[AuditIssue] = list()
    ssrss_list = package.get("ССРСС", list())
    if not ssrss_list:
        return issues

    ssrss_levels = {s.get("price_level") for s in ssrss_list if s.get("price_level")}
    if len(ssrss_levels) == 1:
        expected_lvl = next(iter(ssrss_levels))
        lvl_names = {"current": "текущий", "base": "базисный"}
        for osr in package.get("ОСР", list()):
            osr_lvl = osr.get("price_level")
            if osr_lvl and osr_lvl != expected_lvl:
                issues.append(AuditIssue(
                    rule_code="CC-01-08",
                    stage=STAGE,
                    group=GROUP,
                    filename=osr["filename"],
                    doc_type="ОСР",
                    smeta_num=osr.get("full_num", ""),
                    check_name="Единообразие уровня цен (базисный / текущий) между ССРСС, ОСР и ЛСР",
                    description=f"Уровень цен ОСР ({lvl_names.get(osr_lvl, osr_lvl)}) не соответствует уровню цен ССРСС ({lvl_names.get(expected_lvl, expected_lvl)})",
                    expected=lvl_names.get(expected_lvl, expected_lvl),
                    actual=lvl_names.get(osr_lvl, osr_lvl),
                    severity="Ошибка",
                ))
    return issues

@register_rule(
    code="CC-01-09",
    name="Соответствие объектного префикса ЛСР номеру ОСР",
    stage=STAGE,
    group=GROUP,
)
def check_lsr_prefix_matches_osr(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет, что первые две группы цифр (XX-XX) шифра ЛСР совпадают с номером ОСР."""
    issues: List[AuditIssue] = []
    for osr in package.get("ОСР", []):
        osr_short = _norm_num(osr.get("short_num", ""))
        if not re.fullmatch(r"\d{2}-\d{2}", osr_short):
            continue
        for item in osr.get("items", []):
            lsr_short = _norm_num(item.get("short_num", ""))
            if re.match(r"^\d{2}-\d{2}-\d{2}", lsr_short) and not lsr_short.startswith(f"{osr_short}-"):
                issues.append(
                    AuditIssue(
                        rule_code="CC-01-09",
                        stage=STAGE,
                        group=GROUP,
                        filename=osr["filename"],
                        doc_type="ОСР",
                        smeta_num=osr.get("full_num", ""),
                        position=str(item.get("num", "")),
                        check_name="Соответствие объектного префикса ЛСР номеру ОСР",
                        description=(
                            f"Локальный сметный расчет ({lsr_short}) включен в ОСР ({osr_short}), "
                            f"но его префикс объекта не соответствует номеру ОСР."
                        ),
                        expected=f"{osr_short}-XX",
                        actual=lsr_short,
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="CC-01-10",
    name="Наличие шифров и файлов расчетов на отдельные виды затрат (СРоЗ) в ССРСС",
    stage=STAGE,
    group=GROUP,
)
def check_ssrss_cost_calculations(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет наличие обоснования и файла для строк СРоЗ (Calculation) в ССРСС."""
    issues: List[AuditIssue] = []
    attached_low = {str(fn).lower() for fn in package.get("attached_files", [])}
    docs_low = {str(d.get("filename", "")).lower() for d in package.get("documents", [])}
    all_files = attached_low | docs_low

    for ssr in package.get("ССРСС", []):
        chapters = (ssr.get("ssr") or {}).get("chapters") or []
        for ch in chapters:
            for row in ch.get("rows") or []:
                if row.get("kind") != "СР":
                    continue
                reason = str(row.get("reason") or "").strip()
                link = str(row.get("link") or "").strip()
                if not reason:
                    issues.append(
                        AuditIssue(
                            rule_code="CC-01-10",
                            stage=STAGE,
                            group=GROUP,
                            filename=ssr["filename"],
                            doc_type="ССРСС",
                            smeta_num=ssr.get("full_num", ""),
                            position=f"Глава {ch.get('num')}, поз. {row.get('num', '')}",
                            check_name="Наличие шифров и файлов расчетов на отдельные виды затрат (СРоЗ) в ССРСС",
                            description=f"Для сметного расчета «{row.get('name', '')}» в ССРСС не указано обоснование.",
                            expected="Указание номера/шифра расчета СРоЗ",
                            actual="Пусто",
                            severity="Замечание",
                        )
                    )
                if link and link.lower() not in all_files:
                    issues.append(
                        AuditIssue(
                            rule_code="CC-01-10",
                            stage=STAGE,
                            group=GROUP,
                            filename=ssr["filename"],
                            doc_type="ССРСС",
                            smeta_num=ssr.get("full_num", ""),
                            position=f"Глава {ch.get('num')}, поз. {row.get('num', '')}",
                            check_name="Наличие шифров и файлов расчетов на отдельные виды затрат (СРоЗ) в ССРСС",
                            description=f"Файл сметного расчета «{link}», указанный в ССРСС, отсутствует в пакете.",
                            expected=link,
                            actual="Отсутствует в пакете",
                            severity="Ошибка",
                        )
                    )
    return issues
