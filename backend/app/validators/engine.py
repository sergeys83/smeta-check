import io
from copy import copy
from pathlib import Path
from typing import Callable, List, Dict, Optional
from lxml import etree
import xmlschema
from pydantic import BaseModel
from app.core.config import settings

PROTOCOL_TEMPLATE = Path("templates/protocol.xlsx")

XSD_SCHEMA_PATHS = {
    ("ЛС", "БИМ"): "lsr_bim/LocalEstimateBaseIndexMethod-3_01.xsd",
    ("ЛС", "РИМ"): "lsr_rim/LocalEstimateResourceIndexMethod-3_01.xsd",
    ("ОСР", ""): "osr/ObjectEstimate-3_01.xsd",
    ("ССР", ""): "ssr/SummaryEstimate-3_01.xsd",
    ("КА", ""): "kac/MarketAnalysis-4_02.xsd",
    ("Ведомость объемов работ", ""): "vor/QuantityTakeoff-3_01.xsd",
    ("Пояснительная записка", ""): "pz/ExplanatoryNoteEstimate-4_01.xsd",
}

_xsd_cache: Dict[tuple, xmlschema.XMLSchema11] = {}

class AuditIssue(BaseModel):
    rule_code: str = ""
    stage: str = ""           # Этап проверки (например: "Перекрестные проверки")
    group: str = ""           # Группа проверок (например: "Проверка наличия ЛСР и ОСР (по номерам), указанных в ССРСС")
    filename: str = ""        # Имя файла для фильтрации на фронтенде
    doc_type: str = ""        # Столбец A: Тип (ЛСР, ОСР, ССРСС, КА, ВОР)
    smeta_num: str = ""       # Столбец B: Смета
    position: str = ""        # Столбец C: Позиция
    check_name: str = ""      # Столбец D: Проверка (обычно совпадает с названием группы)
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
            "name": name,
            "stage": stage,
            "group": group,
            "func": func,
        }
        return func
    return decorator

def get_available_rules() -> List[dict]:
    """Возвращает плоский и сгруппированный список правил для отрисовки дерева чекбоксов на фронтенде."""
    import app.validators.rules  # noqa: F401
    return [
        {
            "code": r["code"],
            "name": r["name"],
            "stage": r["stage"],
            "group": r["group"],
        }
        for r in RULES_CATALOG.values()
    ]

def _get_xsd_validator(meta_type: str, method: str = "") -> Optional[xmlschema.XMLSchema11]:
    key = (meta_type, method if meta_type == "ЛС" else "")
    if key in _xsd_cache:
        return _xsd_cache[key]

    rel_path = XSD_SCHEMA_PATHS.get(key)
    if not rel_path:
        return None

    full_path = Path(settings.XSD_SCHEMAS_PATH) / rel_path
    if not full_path.exists():
        return None

    schema = xmlschema.XMLSchema11(str(full_path))
    _xsd_cache[key] = schema
    return schema

def validate_package_xsd(raw_files: list[tuple[str, bytes]]) -> List[AuditIssue]:
    """Обязательная базовая проверка: соответствие каждого XML/GGE файла XSD-схеме Минстроя."""
    issues: List[AuditIssue] = []
    type_map = {"ЛС": "ЛСР", "ОСР": "ОСР", "ССР": "ССРСС", "КА": "КА", "Ведомость объемов работ": "ВОР"}

    for filename, raw in raw_files:
        if not filename.lower().endswith((".gge", ".xml")):
            continue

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

        meta_type = "".join(root.xpath(".//*[local-name()='Meta']/*[local-name()='File']/*[local-name()='Type']/text()")).strip()
        method = ("БИМ" if root.xpath(".//*[local-name()='IndexType']") else "РИМ") if meta_type == "ЛС" else ""
        doc_type = type_map.get(meta_type, "")

        schema = _get_xsd_validator(meta_type, method)
        if not schema:
            issues.append(AuditIssue(
                rule_code="XSD-001",
                stage="Форматно-логический контроль (XSD)",
                group="Проверка соответствия XSD-схеме Минстроя",
                filename=filename,
                doc_type=doc_type,
                smeta_num=Path(filename).stem,
                check_name="Проверка соответствия XSD-схеме Минстроя",
                description=f"Не найдена XSD-схема для типа документа '{meta_type or 'неизвестен'}' ({method}).",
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
                description=f"Нарушение XSD-схемы: {err.reason}. {err.message[:250]}",
                severity="Ошибка",
            ))

    return issues

def run_package_audit(
    raw_files: list[tuple[str, bytes]],
    package: dict,
    selected_rules: Optional[List[str]] = None,
    is_reexamination: bool = False,
) -> List[AuditIssue]:
    import app.validators.rules  # noqa: F401

    all_issues: List[AuditIssue] = []
    all_issues.extend(validate_package_xsd(raw_files))

    context = {"is_reexamination": is_reexamination}
    rules_to_run = (
        [RULES_CATALOG[code] for code in selected_rules if code in RULES_CATALOG]
        if selected_rules
        else list(RULES_CATALOG.values())
    )

    for rule in rules_to_run:
        try:
            issues = rule["func"](package, context)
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
