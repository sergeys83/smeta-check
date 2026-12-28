import re
from typing import List, Optional
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 3. Междокументный аудит сметного пакета"
GROUP = "Единообразие наименования стройки и объекта по всем документам пакета"


def _norm_text(val: Optional[str]) -> str:
    """Нормализует наименование: убирает двойные пробелы, переносы строк, унифицирует кавычки и тире."""
    if not val:
        return ""
    s = str(val).strip()
    s = re.sub(r"\s+", " ", s)
    s = s.replace("«", '"').replace("»", '"').replace("“", '"').replace("”", '"')
    s = s.replace("—", "-").replace("–", "-")
    return s.strip()


def _detect_kind(*parts: str) -> str:
    raw = " ".join(str(p or "") for p in parts).lower()
    if re.search(r"(?:^|[\s(._-])искл(?:[\s)._-]|$)", raw) or "исключ" in raw:
        return "exclude"
    if re.search(r"(?:^|[\s(._-])(?:доб|доп)(?:[\s)._-]|$)", raw) or "добавл" in raw:
        return "add"
    return "regular"


def _doc_kind(doc: dict) -> str:
    return doc.get("change_kind") or _detect_kind(
        doc.get("full_num", ""), doc.get("filename", ""), doc.get("name", "")
    )


def _get_reference_construction_name(package: dict, ctx: dict) -> str:
    """Определяет эталонное наименование стройки (из контекста проекта, ССРСС или ОСР)."""
    if ctx.get("construction_name"):
        return str(ctx["construction_name"]).strip()

    for doc_type in ("ССРСС", "ОСР", "ЛСР", "ПЗ сметная", "КА", "ВОР"):
        for doc in package.get(doc_type, []):
            name = (doc.get("construction_name") or "").strip()
            if name:
                return name
    return ""


def _get_reference_object_name(package: dict, ctx: dict, doc: dict) -> str:
    """Определяет эталонное наименование объекта для конкретного документа с учётом контуров доб./искл."""
    if ctx.get("object_name"):
        return str(ctx["object_name"]).strip()

    doc_type = str(doc.get("doc_type") or "").strip()
    short_num = str(doc.get("short_num") or "").strip()
    kind = _doc_kind(doc)

    if doc_type == "ЛСР":
        parts = short_num.split("-")
        if len(parts) >= 2:
            osr_num = f"{parts[0]}-{parts[1]}"
            same_kind_osr = [
                osr for osr in package.get("ОСР", [])
                if str(osr.get("short_num") or "").strip() == osr_num and _doc_kind(osr) == kind
            ]
            for osr in same_kind_osr:
                if (osr.get("object_name") or "").strip():
                    return (osr.get("object_name") or "").strip()
            if kind == "regular":
                for osr in package.get("ОСР", []):
                    if str(osr.get("short_num") or "").strip() == osr_num:
                        return (osr.get("object_name") or "").strip()
        return ""

    if doc_type == "ОСР":
        ssrss_list = package.get("ССРСС", [])
        if not ssrss_list:
            return ""
        for ssr in ssrss_list:
            for item in ssr.get("items", []):
                item_kind = item.get("change_kind") or _detect_kind(
                    item.get("reason", ""), item.get("link_file", ""), item.get("name", "")
                )
                if str(item.get("short_num") or "").strip() == short_num and item_kind == kind:
                    item_name = str(item.get("name") or "").strip()
                    if item_name:
                        return item_name
            ssr_obj = (ssr.get("object_name") or "").strip()
            if ssr_obj:
                return ssr_obj
        return ""

    parts = short_num.split("-")
    if len(parts) >= 2:
        osr_num = f"{parts[0]}-{parts[1]}"
        for osr in package.get("ОСР", []):
            if str(osr.get("short_num") or "").strip() == osr_num:
                osr_obj = (osr.get("object_name") or "").strip()
                if osr_obj:
                    return osr_obj

    for ref_type in ("ССРСС", "ПЗ сметная"):
        for ref_doc in package.get(ref_type, []):
            if ref_doc is doc:
                continue
            name = (ref_doc.get("object_name") or "").strip()
            if name:
                return name
    return ""


def _check_object_name_for_type(
    package: dict, ctx: dict, doc_key: str, doc_label: str, rule_code: str
) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    docs = package.get(doc_key, [])
    if not docs:
        return issues

    for doc in docs:
        expected_raw = _get_reference_object_name(package, ctx, doc)
        if not expected_raw:
            continue

        actual_raw = (doc.get("object_name") or "").strip()
        if _norm_text(actual_raw).lower() != _norm_text(expected_raw).lower():
            issues.append(
                AuditIssue(
                    rule_code=rule_code,
                    stage=STAGE,
                    group=GROUP,
                    filename=doc.get("filename", ""),
                    doc_type=doc_label,
                    smeta_num=doc.get("full_num") or doc.get("short_num") or "",
                    check_name=f"Проверка соответствия наименования объекта ({doc_label})",
                    description=(
                        f"Наименование объекта в документе {doc_label} "
                        f"({doc.get('full_num') or doc.get('filename', '')}) "
                        f"не соответствует эталонному наименованию объекта проекта."
                    ),
                    expected=expected_raw,
                    actual=actual_raw or "Не заполнено",
                    severity="Ошибка",
                )
            )
    return issues


def _check_construction_name_for_type(
    package: dict, ctx: dict, doc_key: str, doc_label: str, rule_code: str
) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    docs = package.get(doc_key, [])
    if not docs:
        return issues

    expected_raw = _get_reference_construction_name(package, ctx)
    if not expected_raw:
        return issues

    expected_norm = _norm_text(expected_raw).lower()

    for doc in docs:
        actual_raw = (doc.get("construction_name") or "").strip()
        if _norm_text(actual_raw).lower() != expected_norm:
            issues.append(
                AuditIssue(
                    rule_code=rule_code,
                    stage=STAGE,
                    group=GROUP,
                    filename=doc.get("filename", ""),
                    doc_type=doc_label,
                    smeta_num=doc.get("full_num") or doc.get("short_num") or "",
                    check_name=f"Проверка соответствия наименования стройки ({doc_label})",
                    description=(
                        f"Наименование стройки в документе {doc_label} "
                        f"({doc.get('full_num') or doc.get('filename', '')}) "
                        f"не соответствует эталонному наименованию стройки."
                    ),
                    expected=expected_raw,
                    actual=actual_raw or "Не заполнено",
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(
    code="CC-06-02",
    name="Проверка соответствия наименования объекта (КАЦ)",
    stage=STAGE,
    group=GROUP,
)
def cc_06_02_object_kac(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_object_name_for_type(package, ctx, "КА", "КАЦ", "CC-06-02")


@register_rule(
    code="CC-06-03",
    name="Проверка соответствия наименования объекта (ЛСР)",
    stage=STAGE,
    group=GROUP,
)
def cc_06_03_object_lsr(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_object_name_for_type(package, ctx, "ЛСР", "ЛСР", "CC-06-03")


@register_rule(
    code="CC-06-04",
    name="Проверка соответствия наименования объекта (ОСР)",
    stage=STAGE,
    group=GROUP,
)
def cc_06_04_object_osr(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_object_name_for_type(package, ctx, "ОСР", "ОСР", "CC-06-04")


@register_rule(
    code="CC-06-05",
    name="Проверка соответствия наименования объекта (ПЗ сметная)",
    stage=STAGE,
    group=GROUP,
)
def cc_06_05_object_pz(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_object_name_for_type(package, ctx, "ПЗ сметная", "ПЗ сметная", "CC-06-05")


@register_rule(
    code="CC-06-06",
    name="Проверка соответствия наименования стройки (ЛСР)",
    stage=STAGE,
    group=GROUP,
)
def cc_06_06_construction_lsr(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_construction_name_for_type(package, ctx, "ЛСР", "ЛСР", "CC-06-06")


@register_rule(
    code="CC-06-07",
    name="Проверка соответствия наименования стройки (ОСР)",
    stage=STAGE,
    group=GROUP,
)
def cc_06_07_construction_osr(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_construction_name_for_type(package, ctx, "ОСР", "ОСР", "CC-06-07")


@register_rule(
    code="CC-06-08",
    name="Проверка соответствия наименования стройки (ССР)",
    stage=STAGE,
    group=GROUP,
)
def cc_06_08_construction_ssr(package: dict, ctx: dict) -> List[AuditIssue]:
    return _check_construction_name_for_type(package, ctx, "ССРСС", "ССР", "CC-06-08")
