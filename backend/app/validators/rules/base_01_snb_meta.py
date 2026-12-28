import re
from typing import List
from app.validators.engine import register_rule, AuditIssue
from app.services.fsnb_service import DB_PATH, DB_2020_PATH
import sqlite3

STAGE = "Этап 1. Аудит нормативной базы и состава сметных позиций"
GROUP = "Контроль параметров нормативной базы и уровня цен в XML"


@register_rule(
    code="BASE-01-01",
    name="Контроль корректности индексов пересчета под выбранный метод расчета",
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
                            check_name="Контроль корректности индексов пересчета под выбранный метод расчета",
                            description=(
                                f"В позиции {pos} ({code}) ЛСР ({lsr_num}) указано отрицательное значение "
                                f"индекса «{idx_name}» = {idx_val}."
                            ),
                            expected="Положительное значение индекса",
                            actual=f"{idx_name}: {idx_val}",
                            severity="Ошибка",
                        )
                    )
                elif method == "РИМ" and idx_val not in (0.0, 1.0):
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-01-01",
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Контроль корректности индексов пересчета под выбранный метод расчета",
                            description=(
                                f"В позиции {pos} ({code}) ЛСР ({lsr_num}), составленной ресурсно-индексным методом (РИМ), "
                                f"применен базисно-индексный коэффициент «{idx_name}» = {idx_val}."
                            ),
                            expected="Отсутствие индексов пересчета из базисного уровня в РИМ",
                            actual=f"{idx_name}: {idx_val}",
                            severity="Ошибка",
                        )
                    )



@register_rule(
    code="BASE-01-02",
    name="Идентификация сметно-нормативной базы и дополнений ФСНБ",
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
                    check_name="Идентификация сметно-нормативной базы и дополнений ФСНБ",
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
                    check_name="Идентификация сметно-нормативной базы и дополнений ФСНБ",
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
                            check_name="Идентификация сметно-нормативной базы и дополнений ФСНБ",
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
                    check_name="Идентификация сметно-нормативной базы и дополнений ФСНБ",
                    description=f"ЛСР ({lsr_num}) составлена в базе ФСНБ-2020, но файл fsnb2020.db не проиндексирован.",
                    expected="Проиндексированная база ФСНБ-2020",
                    actual="База fsnb2020.db не найдена",
                    severity="Уведомление",
                )
            )

    return issues
@register_rule(
    code="BASE-01-03",
    name="Соответствие базисного уровня цен выбранной редакции ФСНБ",
    stage=STAGE,
    group=GROUP,
)
def base_01_03_base_price_level_date(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        method = str(lsr.get("method") or "").upper()
        snb_name = str(lsr.get("snb_name") or lsr.get("snb_type") or "").upper()

        codes = [str(it.get("code") or "").strip().upper() for it in lsr.get("items", [])]
        has_gesn = any(c.startswith(("ГЭСН", "ФСБЦ", "ФСЭМ")) for c in codes)
        has_fer = any(c.startswith(("ФЕР", "ТССЦ", "ТСЭМ")) for c in codes)

        is_fsnb_2022 = (
            "РИМ" in method
            or "2022" in snb_name
            or (has_gesn and not has_fer and method != "БИМ")
        )

        raw_base_year = str(lsr.get("base_price_year") or lsr.get("base_year") or "").strip()
        raw_base_date = str(lsr.get("base_price_date") or "").strip()

        if not raw_base_year and len(raw_base_date) >= 4:
            m_y = re.search(r"(19\d{2}|20\d{2})", raw_base_date)
            if m_y:
                raw_base_year = m_y.group(1)

        if is_fsnb_2022:
            expected_year = "2022"
            expected_label = "01.01.2022 (2022 г. для ФСНБ-2022 / РИМ)"
            snb_label = "ФСНБ-2022 (метод РИМ)"
        else:
            expected_year = "2000"
            expected_label = "01.01.2000 (2000 г. для ФСНБ-2020 / БИМ)"
            snb_label = "ФСНБ-2020 (метод БИМ)"

        if not raw_base_year:
            issues.append(
                AuditIssue(
                    rule_code="BASE-01-03",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position="Заголовок ЛСР",
                    check_name="Соответствие базисного уровня цен выбранной редакции ФСНБ",
                    description=(
                        f"В XML-файле ЛСР ({lsr_num}), составленной в {snb_label}, "
                        f"не заполнена дата базисного уровня цен (<PriceLevelBase>)."
                    ),
                    expected=expected_label,
                    actual="Дата базисного уровня цен не указана",
                    severity="Ошибка",
                )
            )
        elif raw_base_year != expected_year:
            issues.append(
                AuditIssue(
                    rule_code="BASE-01-03",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position="Заголовок ЛСР",
                    check_name="Соответствие базисного уровня цен выбранной редакции ФСНБ",
                    description=(
                        f"В ЛСР ({lsr_num}), составленной в {snb_label}, указан некорректный год "
                        f"базисного уровня цен «{raw_base_date or raw_base_year}»."
                    ),
                    expected=expected_label,
                    actual=raw_base_date or f"{raw_base_year} г.",
                    severity="Ошибка",
                )
            )

    return issues
