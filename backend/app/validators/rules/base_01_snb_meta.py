import re
from typing import List
from app.validators.engine import register_rule, AuditIssue
from app.services.fsnb_service import DB_PATH, DB_2020_PATH
import sqlite3

STAGE = "Сверка с Базой"
GROUP = "Проверка типа, номера и даты СНБ в XML-файле"


@register_rule(
    code="BASE-01-01",
    name="В смете использованы недопустимые индексы",
    stage=STAGE,
    group=GROUP,
)
def base_01_01_invalid_indices(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        method = str(lsr.get("method") or "").upper()
        snb_type = str(lsr.get("snb_type") or lsr.get("snb_name") or "").upper()

        for item in lsr.get("items", []):
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()
            indices = item.get("indices") or []

            for idx in indices:
                idx_val = float(idx.get("value") or 0.0)
                idx_name = str(idx.get("name") or idx.get("code") or "")

                if idx_val < 0:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-01-01",
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="В смете использованы недопустимые индексы",
                            description=(
                                f"В позиции {pos} ({code}) ЛСР ({lsr_num}) указано отрицательное значение "
                                f"индекса «{idx_name}» = {idx_val}."
                            ),
                            expected="Положительное значение индекса",
                            actual=f"{idx_name}: {idx_val}",
                            severity="Ошибка",
                        )
                    )
                elif ("РИМ" in method or "2022" in snb_type) and idx_val not in (0.0, 1.0):
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-01-01",
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="В смете использованы недопустимые индексы",
                            description=(
                                f"В позиции {pos} ({code}) ЛСР ({lsr_num}), составленной ресурсно-индексным методом (РИМ), "
                                f"применен базисно-индексный коэффициент «{idx_name}» = {idx_val}."
                            ),
                            expected="Отсутствие индексов пересчета из базисного уровня в РИМ",
                            actual=f"{idx_name}: {idx_val}",
                            severity="Ошибка",
                        )
                    )
    return issues


@register_rule(
    code="BASE-01-02",
    name="Определение редакции СНБ",
    stage=STAGE,
    group=GROUP,
)
def base_01_02_snb_edition(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        snb_name = str(lsr.get("snb_name") or lsr.get("snb_type") or "").strip()
        reg_num = str(lsr.get("snb_reg_num") or "").strip()
        reg_date = str(lsr.get("snb_reg_date") or "").strip()
        addon_num = str(lsr.get("snb_addon") or "").strip()

        if not snb_name and not reg_num and not addon_num:
            issues.append(
                AuditIssue(
                    rule_code="BASE-01-02",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position="",
                    check_name="Определение редакции СНБ",
                    description=(
                        f"В XML-файле ЛСР ({lsr_num}) не заполнены реквизиты сметно-нормативной базы "
                        f"(наименование, номер дополнения/приказа и дата)."
                    ),
                    expected="Заполненные реквизиты СНБ (тип, номер, дата)",
                    actual="Реквизиты СНБ отсутствуют",
                    severity="Ошибка",
                )
            )
            continue

        codes = [str(it.get("code") or "").strip().upper() for it in lsr.get("items", [])]
        has_gesn = any(c.startswith(("ГЭСН", "ФСБЦ", "ФСЭМ")) for c in codes)
        has_fer = any(c.startswith(("ФЕР", "ТССЦ", "ТСЭМ")) for c in codes)

        if has_gesn and has_fer:
            issues.append(
                AuditIssue(
                    rule_code="BASE-01-02",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position="",
                    check_name="Определение редакции СНБ",
                    description=(
                        f"В ЛСР ({lsr_num}) одновременно использованы нормативы разных редакций СНБ (ГЭСН и ФЕР)."
                    ),
                    expected="Единая редакция СНБ (только ГЭСН или только ФЕР)",
                    actual="Смешение ГЭСН и ФЕР",
                    severity="Ошибка",
                )
            )

        # Сверка наличия заявленного дополнения ФСНБ-2022 в проиндексированной базе
        is_2020 = "2020" in snb_name or str(lsr.get("method") or "").upper() == "БИМ" or has_fer
        if not is_2020 and addon_num and DB_PATH.exists():
            with sqlite3.connect(DB_PATH) as conn:
                row = conn.execute(
                    "SELECT 1 FROM fsnb_sources WHERE supplement = ? LIMIT 1",
                    (addon_num,),
                ).fetchone()
                if not row:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-01-02",
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position="",
                            check_name="Определение редакции СНБ",
                            description=(
                                f"В ЛСР ({lsr_num}) указано дополнение №{addon_num} ФСНБ-2022, "
                                f"которое отсутствует среди проиндексированных дополнений базы."
                            ),
                            expected=f"Дополнение №{addon_num} в базе ФСНБ-2022",
                            actual="Дополнение не найдено в БД",
                            severity="Замечание",
                        )
                    )
        elif is_2020 and not DB_2020_PATH.exists():
            issues.append(
                AuditIssue(
                    rule_code="BASE-01-02",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position="",
                    check_name="Определение редакции СНБ",
                    description=f"ЛСР ({lsr_num}) составлена в базе ФСНБ-2020, но файл fsnb2020.db не проиндексирован.",
                    expected="Проиндексированная база ФСНБ-2020",
                    actual="База fsnb2020.db не найдена",
                    severity="Уведомление",
                )
            )

    return issues
