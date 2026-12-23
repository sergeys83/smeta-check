import io
import re
import zipfile
from copy import copy
from pathlib import Path
from typing import Callable, List, Dict, Optional
from lxml import etree
import xmlschema
from pydantic import BaseModel
from app.core.config import settings

PROTOCOL_TEMPLATE = Path("templates/protocol.xlsx")

ACTIVE_XSD_SCHEMAS = {
    ("ЛС", "БИМ"): ("lsr_bim/LocalEstimateBaseIndexMethod-3_01.xsd", "3.01"),
    ("ЛС", "РИМ"): ("lsr_rim/LocalEstimateResourceIndexMethod-3_01.xsd", "3.01"),
    ("ОСР", ""): ("osr/ObjectEstimate-3_01.xsd", "3.01"),
    ("ССР", ""): ("ssr/SummaryEstimate-3_01.xsd", "3.01"),
    ("КА", ""): ("kac/MarketAnalysis-4_02.xsd", "4.02"),
    ("ВОР", ""): ("vor/QuantityTakeoff-3_01.xsd", "3.01"),
    ("Ведомость объемов работ", ""): ("vor/QuantityTakeoff-3_01.xsd", "3.01"),
    ("ПЗ", ""): ("pz/ExplanatoryNoteEstimate-4_01.xsd", "4.01"),
    ("Пояснительная записка", ""): ("pz/ExplanatoryNoteEstimate-4_01.xsd", "4.01"),
}

_xsd_cache: Dict[tuple, xmlschema.XMLSchema11] = {}


def _clean_rule_title(title: str) -> str:
    """Нормализует названия правил: убирает дублирование 'Проверка...' и упоминания ГГЭ/экспертизы."""
    t = (title or "").strip()
    t = re.sub(r"^Проверка\s+", "", t, flags=re.IGNORECASE)
    t = re.sub(r"ГГЭ", "XML-формата Минстроя", t)
    t = re.sub(r"повторн(ая|ой|ую)\s+экспертиз[а-я]*", r"повторн проверк", t, flags=re.IGNORECASE)
    t = re.sub(r"экспертиз[а-я]*", "проверки", t, flags=re.IGNORECASE)
    return t[0].upper() + t[1:] if t else t


class AuditIssue(BaseModel):
    rule_code: str = ""
    stage: str = ""           # Этап проверки (например: "Перекрестные проверки")
    group: str = ""           # Группа проверок
    filename: str = ""        # Имя файла для фильтрации на фронтенде
    doc_type: str = ""        # Столбец A: Тип (ЛСР, ОСР, ССРСС, КА, ВОР)
    smeta_num: str = ""       # Столбец B: Смета
    position: str = ""        # Столбец C: Позиция
    check_name: str = ""      # Столбец D: Проверка
    description: str = ""     # Столбец E: Описание ошибки
    expected: str = "-"       # Столбец F: Ожидаемое значение
    actual: str = "-"         # Столбец G: Полученное значение
    severity: str = "Ошибка"  # Столбец H: Значимость (Ошибка | Замечание | Уведомление)


RULES_CATALOG: Dict[str, dict] = {}


def register_rule(code: str, name: str, stage: str = "Перекрестные проверки", group: str = "Общие"):
    """Декоратор регистрации правила с иерархией: Этап -> Группа -> Проверка."""
    def decorator(func: Callable) -> Callable:
        RULES_CATALOG[code] = {
            "code": code,
            "name": _clean_rule_title(name),
            "stage": stage,
            "group": group,
            "func": func,
        }
        return func
    return decorator


def get_available_rules() -> List[dict]:
    """Возвращает плоский и сгруппированный список правил для отрисовки на фронтенде."""
    import app.validators.rules  # noqa: F401
    return [
        {
            "code": r["code"],
            "name": _clean_rule_title(r["name"]),
            "stage": r["stage"],
            "group": r["group"],
        }
        for r in RULES_CATALOG.values()
    ]


def _get_xsd_validator(key: tuple) -> Optional[xmlschema.XMLSchema11]:
    if key in _xsd_cache:
        return _xsd_cache[key]

    entry = ACTIVE_XSD_SCHEMAS.get(key)
    if not entry:
        return None

    rel_path, _ = entry
    full_path = Path(settings.XSD_SCHEMAS_PATH) / rel_path
    if not full_path.exists():
        return None

    schema = xmlschema.XMLSchema11(str(full_path))
    _xsd_cache[key] = schema
    return schema


def _unpack_xml_files(raw_files: list[tuple[str, bytes]]) -> list[tuple[str, bytes]]:
    """Извлекает все .gge и .xml из загруженных файлов, включая архивы .zip и .gsfx."""
    unpacked: list[tuple[str, bytes]] = []
    for filename, raw in raw_files:
        ext = Path(filename).suffix.lower()
        if ext in (".gge", ".xml"):
            unpacked.append((filename, raw))
        elif ext in (".zip", ".gsfx"):
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                    for info in zf.infolist():
                        if info.is_dir():
                            continue
                        inner_name = info.filename
                        if not (info.flag_bits & 0x800):
                            try:
                                inner_name = inner_name.encode("cp437").decode("cp866")
                            except Exception:
                                pass
                        base = Path(inner_name).name
                        if base.lower().endswith((".gge", ".xml")):
                            unpacked.append((base, zf.read(info.filename)))
            except zipfile.BadZipFile:
                unpacked.append((filename, raw))
    return unpacked


def validate_package_xsd(raw_files: list[tuple[str, bytes]]) -> List[AuditIssue]:
    """Проверка соответствия только последним актуальным XSD-схемам Минстроя."""
    issues: List[AuditIssue] = []
    type_map = {
        "ЛС": "ЛСР",
        "ОСР": "ОСР",
        "ССР": "ССРСС",
        "КА": "КА",
        "ВОР": "ВОР",
        "Ведомость объемов работ": "ВОР",
        "ПЗ": "ПЗ сметная",
        "Пояснительная записка": "ПЗ сметная",
    }

    for filename, raw in _unpack_xml_files(raw_files):
        try:
            root = etree.fromstring(raw)
        except etree.XMLSyntaxError as e:
            issues.append(AuditIssue(
                rule_code="XSD-000",
                stage="Форматно-логический контроль (XSD)",
                group="Проверка структуры XML",
                filename=filename,
                smeta_num=Path(filename).stem,
                check_name="Проверка соответствия XSD-схеме Минстроя",
                description=f"Файл поврежден (синтаксическая ошибка XML): {str(e)}",
                severity="Ошибка",
            ))
            continue

        if etree.QName(root).localname == "ExplanatoryNote":
            continue

        if etree.QName(root).localname == "Document" and root.get("Generator") == "GrandSmeta":
            issues.append(AuditIssue(
                rule_code="XSD-GSFX",
                stage="Форматно-логический контроль (XSD)",
                group="Формат загруженных файлов",
                filename=filename,
                doc_type="КА",
                smeta_num=Path(filename).stem,
                check_name="Проверка формата файла ГРАНД-Сметы (.gsfx)",
                description="Документ загружен во внутреннем формате ГРАНД-Сметы (.gsfx). Проверка по XSD-схеме Минстроя пропущена, выполнены логические проверки.",
                severity="Уведомление",
            ))
            continue

        meta_type = "".join(root.xpath(".//*[local-name()='Meta']/*[local-name()='File']/*[local-name()='Type']/text()")).strip()
        file_ver = "".join(root.xpath(".//*[local-name()='Meta']/*[local-name()='File']/*[local-name()='Version']/text()")).strip()
        method = ("БИМ" if root.xpath(".//*[local-name()='IndexType']") else "РИМ") if meta_type == "ЛС" else ""
        doc_type = type_map.get(meta_type, "")

        if doc_type == "ПЗ сметная":
            schema_loc = " ".join(str(v) for v in root.attrib.values())
            if not root.xpath("./*[local-name()='ExplanatoryNoteEstimate']") and "ExplanatoryNoteEstimate" not in schema_loc:
                continue

        key = (meta_type, method if meta_type == "ЛС" else "")
        schema_entry = ACTIVE_XSD_SCHEMAS.get(key)
        if not schema_entry:
            issues.append(AuditIssue(
                rule_code="XSD-001",
                stage="Форматно-логический контроль (XSD)",
                group="Проверка соответствия XSD-схеме Минстроя",
                filename=filename,
                doc_type=doc_type,
                smeta_num=Path(filename).stem,
                check_name="Проверка соответствия XSD-схеме Минстроя",
                description=f"Не поддерживаемый тип документа '{meta_type or 'неизвестен'}' ({method}).",
                severity="Ошибка",
            ))
            continue

        rel_path, expected_ver = schema_entry
        expected_xsd_name = Path(rel_path).name

        if file_ver != expected_ver:
            issues.append(AuditIssue(
                rule_code="XSD-VER",
                stage="Форматно-логический контроль (XSD)",
                group="Проверка актуальности версии XSD-схемы",
                filename=filename,
                doc_type=doc_type,
                smeta_num=Path(filename).stem,
                position="Meta/File/Version",
                check_name="Проверка актуальности версии XSD-схемы Минстроя",
                description=(
                    f"Файл сформирован по устаревшей или неподдерживаемой версии XSD-схемы ({file_ver or 'не указана'}). "
                    f"Принимаются только документы, соответствующие актуальной схеме {expected_xsd_name} (версия {expected_ver})."
                ),
                expected=f"Версия {expected_ver} ({expected_xsd_name})",
                actual=f"Версия {file_ver or 'не указана'}",
                severity="Ошибка",
            ))
            continue

        schema = _get_xsd_validator(key)
        if not schema:
            issues.append(AuditIssue(
                rule_code="XSD-001",
                stage="Форматно-логический контроль (XSD)",
                group="Проверка соответствия XSD-схеме Минстроя",
                filename=filename,
                doc_type=doc_type,
                smeta_num=Path(filename).stem,
                check_name="Проверка соответствия XSD-схеме Минстроя",
                description=f"На сервере отсутствует файл актуальной XSD-схемы: {rel_path}.",
                severity="Ошибка",
            ))
            continue

        for err in list(schema.iter_errors(raw))[:50]:
            issues.append(AuditIssue(
                rule_code="XSD-002",
                stage="Форматно-логический контроль (XSD)",
                group="Проверка соответствия XSD-схеме Минстроя",
                filename=filename,
                doc_type=doc_type,
                smeta_num=Path(filename).stem,
                position=err.path or "",
                check_name="Проверка соответствия XSD-схеме Минстроя",
                description=f"Нарушение XSD-схемы ({expected_xsd_name}): {err.reason}. {err.message[:250]}",
                severity="Ошибка",
            ))

    return issues
    
def _is_exclude_doc(doc: dict) -> bool:
    """Определяет, относится ли документ к сметам на исключение (искл.)."""
    if doc.get("change_kind") == "exclude":
        return True
    raw = " ".join(
        str(doc.get(k) or "")
        for k in ("filename", "full_num", "short_num", "name", "reason")
    ).lower()
    return bool(re.search(r"(?:^|[\s(._-])искл(?:[\s)._-]|$)", raw) or "исключ" in raw)

def _filter_package_without_exclude(package: dict) -> dict:
    """Возвращает копию пакета без смет на исключение (искл.)."""
    lsr_list = package.get("ЛСР", list())
    if not any(_is_exclude_doc(d) for d in lsr_list):
        return package

    filtered = dict(package)
    filtered["ЛСР"] = [d for d in lsr_list if not _is_exclude_doc(d)]
    if "documents" in filtered:
        filtered["documents"] = [
            d for d in filtered["documents"]
            if not (d.get("doc_type") == "ЛСР" and _is_exclude_doc(d))
        ]
    return filtered

def _rule_allows_exclude_lsr(rule: dict) -> bool:
    """Сметы на исключение (искл.) участвуют только в перекрестных проверках состава/итогов (CC-01..CC-06) и итогах CALC."""
    code = str(rule.get("code") or "").upper()
    group = str(rule.get("group") or "").lower()
    name = str(rule.get("name") or "").lower()

    # Перекрестные проверки состава и итогов (исключая сверку с ВОР CC-08 и КАЦ TC-*)
    if code.startswith(("CC-01", "CC-02", "CC-03", "CC-04", "CC-05", "CC-06")):
        return True

    # Проверки итогов сметы и разделов (CALC-*)
    if code.startswith("CALC-") and ("итог" in group or "итог" in name or "сводн" in group):
        return True

    return False

def _is_vor_mandatory_rule(rule: dict) -> bool:
    """Правила обязательного наличия ссылок на ВОР в ЛСР (отключаются при повторной проверке)."""
    code = str(rule.get("code") or "").upper()
    name = str(rule.get("name") or "").lower()
    group = str(rule.get("group") or "").lower()
    if code.startswith(("CC-01", "CC-02", "CC-03", "CC-04", "CC-05", "CC-06")):
        return False
    return (
        "ведомост" in name
        or "вор" in name
        or "qtf" in name
        or "ведомост" in group
        or "объемов работ" in name
        or "объемов работ" in group
    )


def run_package_audit(
    raw_files: list[tuple[str, bytes]],
    package: dict,
    selected_rules: Optional[List[str]] = None,
    is_reexamination: bool = False,
) -> List[AuditIssue]:
    import app.validators.rules  # noqa: F401

    all_issues: List[AuditIssue] = list()
    all_issues.extend(validate_package_xsd(raw_files))

    context = {
        "is_reexamination": bool(is_reexamination),
        "re_examination": bool(is_reexamination),
        "reexamination": bool(is_reexamination),
    }
    if selected_rules is None:
        rules_to_run = list(RULES_CATALOG.values())
    else:
        rules_to_run = [
            RULES_CATALOG[code] for code in selected_rules if code in RULES_CATALOG
        ]

    package_no_exclude = _filter_package_without_exclude(package)

    for rule in rules_to_run:
        if is_reexamination and _is_vor_mandatory_rule(rule):
            continue

        target_pkg = package if _rule_allows_exclude_lsr(rule) else package_no_exclude
        try:
            issues = rule["func"](target_pkg, context)
            if issues:
                all_issues.extend(issues)
        except Exception as e:
            all_issues.append(AuditIssue(
                rule_code=rule["code"],
                stage=rule["stage"],
                group=rule["group"],
                check_name=rule["group"],
                description=f"Сбой при выполнении проверки «{rule['name']}»: {str(e)}",
                severity="Уведомление",
            ))

    return all_issues


def export_issues_to_excel(issues: List[AuditIssue], template_path: Path = PROTOCOL_TEMPLATE) -> io.BytesIO:
    import openpyxl

    if not template_path.exists():
        raise FileNotFoundError(f"Не найден шаблон протокола: {template_path.resolve()}")

    wb = openpyxl.load_workbook(template_path)
    ws = wb.active
    start_row = 2

    if ws.max_row > start_row:
        ws.delete_rows(start_row + 1, amount=ws.max_row - start_row)

    if not issues:
        for col in range(1, 9):
            ws.cell(row=start_row, column=col, value="")
        ws.cell(row=start_row, column=1, value="-")
        ws.cell(row=start_row, column=5, value="Ошибок и несоответствий по XSD и выбранным правилам не выявлено.")
    else:
        if len(issues) > 1:
            ws.insert_rows(start_row + 1, amount=len(issues) - 1)

        for idx, err in enumerate(issues):
            row = start_row + idx
            if idx > 0:
                for col in range(1, 9):
                    src = ws.cell(row=start_row, column=col)
                    dst = ws.cell(row=row, column=col)
                    if src.has_style:
                        dst.font = copy(src.font)
                        dst.border = copy(src.border)
                        dst.alignment = copy(src.alignment)
                        dst.fill = copy(src.fill)

            ws.cell(row=row, column=1, value=err.doc_type)
            ws.cell(row=row, column=2, value=err.smeta_num)
            ws.cell(row=row, column=3, value=err.position)
            ws.cell(row=row, column=4, value=err.check_name)
            ws.cell(row=row, column=5, value=err.description)
            ws.cell(row=row, column=6, value=err.expected)
            ws.cell(row=row, column=7, value=err.actual)
            ws.cell(row=row, column=8, value=err.severity)

    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return out
