# -*- coding: utf-8 -*-
"""Перекрестные проверки сметных документов и Пояснительной записки (ПЗ сметная).

Используются карточки ProjectDocumentationContent из ПЗ сметной (файл по схеме
ExplanatoryNoteEstimate-4_01) и фактический состав загруженного пакета.

Проверки:
  PX-01 — соответствие сметных документов ПЗ (документ заявлен в ПЗ? тип совпадает?)
  PX-02 — наличие объектов сметных документов в ПЗ (объект / части объекта)
  PX-03 — комплектность пакета сметных документов (ССРСС/ОСР/ЛСР/ВОР/КАЦ)
  PX-05 — соответствие реквизитов сметных документов ПЗ (шифр, наименование,
          итог стоимости, уровень цен)
  PX-06 — соответствие файлов приложенной описи (описью считается перечень
          File/FileName в карточках ПЗ; фактический состав — загруженные файлы
          и файлы, приложенные к архивам)
  PX-04 (сверка с ТЗ СД) — не реализуется по решению заказчика.
"""
import re
from pathlib import Path
from typing import List, Optional

from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 3. Междокументный аудит сметного пакета"
GROUP = "Сверка состава пакета и реквизитов документов с Пояснительной запиской (ПЗ)"

# Типы сметных документов, участвующих в перекрестных проверках
SMETA_DOC_TYPES = ("ССРСС", "ОСР", "ЛСР", "ВОР", "КА")

# Допуск при сравнении стоимости, тыс. руб. (округление в карточках ПЗ)
COST_TOLERANCE_THOUSANDS = 0.02


def _norm_text(val: Optional[str]) -> str:
    """Нормализация текста: пробелы, кавычки, тире, регистр."""
    if not val:
        return ""
    s = str(val).strip().lower()
    s = re.sub(r"\s+", " ", s)
    s = s.replace("«", '"').replace("»", '"').replace("\u201c", '"').replace("\u201d", '"')
    s = s.replace("\u2014", "-").replace("\u2013", "-").replace("\u2212", "-")
    return s.strip()


def _norm_filename(val: Optional[str]) -> str:
    """Нормализация имени файла: только имя, без пути, нижний регистр."""
    if not val:
        return ""
    return Path(str(val).strip().replace("\\", "/")).name.lower()


def _file_key(val: Optional[str]) -> str:
    """Ключ файла: стебель имени в нижнем регистре (без расширения)."""
    n = _norm_filename(val)
    return Path(n).stem if n else ""


def _card_doc_type(pkg_type: str) -> str:
    """Тип карточки ПЗ, соответствующий doc_type пакета."""
    return {"КА": "КАЦ"}.get(pkg_type, pkg_type)


def _card_total(card: dict) -> float:
    sd = card.get("summary_data") or {}
    try:
        return float(sd.get("total_cost") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _card_price_level(card: dict, key: str) -> str:
    """Уровень цен карточки в виде 'YYYY-QN' (или '')."""
    sd = card.get("summary_data") or {}
    pl = sd.get(key) or {}
    year, quarter = pl.get("year"), pl.get("quarter")
    if year and quarter:
        return f"{year}-Q{quarter}"
    return ""


def _doc_total_thousands(doc: dict) -> Optional[float]:
    """Итоговая текущая стоимость документа в тыс. руб. (или None, если нет данных)."""
    costs = doc.get("costs") or {}
    if doc.get("doc_type") == "ЛСР" and costs.get("total_rub") is not None:
        try:
            return float(costs["total_rub"]) / 1000.0
        except (TypeError, ValueError):
            return None
    total = costs.get("total") or doc.get("total_current")
    if total is None:
        return None
    try:
        return float(total)
    except (TypeError, ValueError):
        return None


def _cost_cost_units(doc_type: str) -> str:
    """Единицы карточки SummaryData по XSD: ОСР/ССРСС — тыс. руб., ЛСР — руб."""
    return "руб." if doc_type == "ЛСР" else "тыс. руб."


def build_pz_card_index(package: dict) -> Optional[dict]:
    """Строит индекс карточек ПЗ сметной и сопоставляет их с загруженными документами.

    Возвращает None, если ПЗ сметная в пакете нет. Иначе dict:
      pz_docs       — список ПЗ сметных
      cards         — все карточки (ProjectDocument)
      by_filename   — _file_key -> [карточка]
      matched       — {ключ документа: карточка}
      unmatched_docs — документы без карточки
      unmatched_cards — карточки без документа
    Приоритет сопоставления: имя файла -> стебель имени файла -> тип+номер.
    """
    pz_docs = package.get("ПЗ сметная") or []
    if not pz_docs:
        return None

    cards = []
    for pz in pz_docs:
        for card in (pz.get("project_documents") or []):
            cards.append(dict(card, _pz_filename=pz.get("filename", "")))

    by_filename: dict = {}
    for card in cards:
        key = _file_key(card.get("filename"))
        if key:
            by_filename.setdefault(key, []).append(card)

    matched: dict = {}
    used_card_ids = set()

    for t in SMETA_DOC_TYPES:
        for doc in package.get(t, []):
            card = None
            # 1. полное имя файла
            key = _file_key(doc.get("filename"))
            candidates = by_filename.get(key, [])
            # 2. стебель без расширения уже совпадает (key = stem), поэтому
            #    дополнительно ищем по точному имени с расширением
            if not candidates:
                fname = _norm_filename(doc.get("filename"))
                candidates = [c for c in cards if _norm_filename(c.get("filename")) == fname]
            # 3. тип + номер (префикс шифра)
            if not candidates:
                expected = _card_doc_type(t)
                num = (doc.get("short_num") or doc.get("full_num") or "").strip().lower()
                if num:
                    candidates = [
                        c for c in cards
                        if str(c.get("doc_type") or "").strip().upper() == expected
                        and num in (str(c.get("doc_code") or "").strip().lower(),
                                    str(c.get("doc_name") or "").strip().lower())
                    ]
            if candidates:
                card = candidates[0]
                used_card_ids.add(id(card))
            matched[f"{t}::{doc.get('filename')}"] = card

    unmatched_cards = [c for c in cards if id(c) not in used_card_ids]
    return {
        "pz_docs": pz_docs,
        "cards": cards,
        "by_filename": by_filename,
        "matched": matched,
        "unmatched_cards": unmatched_cards,
    }


def _pz_object_names(index: dict) -> List[str]:
    """Наименования объекта и частей объекта из всех ПЗ сметных."""
    names: List[str] = []
    for pz in index["pz_docs"]:
        obj = ((pz.get("pz") or {}).get("object")) or {}
        if obj.get("name"):
            names.append(obj["name"])
        for part in obj.get("parts") or []:
            if part.get("name"):
                names.append(part["name"])
    return names


def _doc_object_name(doc: dict) -> str:
    return (doc.get("object_name") or doc.get("name") or "").strip()


def _issue(rule_code: str, check_name: str, filename: str, description: str,
           doc_type: str = "", position: str = "", expected: str = "",
           actual: str = "", severity: str = "Ошибка", smeta_num: str = "") -> AuditIssue:
    return AuditIssue(
        rule_code=rule_code,
        stage=STAGE,
        group=GROUP,
        filename=filename or "",
        doc_type=doc_type or "",
        smeta_num=smeta_num or (Path(filename).stem if filename else ""),
        position=position or "",
        check_name=check_name,
        description=description,
        expected=expected if expected else "-",
        actual=actual if actual else "-",
        severity=severity or "Ошибка",
    )


# ---------------------------------------------------------------------------
# PX-01. Соответствие сметных документов ПЗ
# ---------------------------------------------------------------------------
@register_rule(
    code="PX-01",
    name="Наличие каждого файла пакета в разделе состава документации ПЗ",
    stage=STAGE,
    group=GROUP,
)
def px_01_docs_declared_in_pz(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    index = build_pz_card_index(package)
    if index is None:
        if any(package.get(t) for t in SMETA_DOC_TYPES):
            pz_files = [d.get("filename", "") for d in package.get("documents", [])
                        if d.get("doc_type") == "ПЗ сметная"]
            issues.append(_issue(
                "PX-01", "Проверка соответствия сметных документов пояснительной записке",
                pz_files[0] if pz_files else "",
                "ПЗ сметной документации нет в пакете — проверка соответствия сметных "
                "документов ПЗ не выполнена.",
                severity="Уведомление",
            ))
        return issues

    # Дубли карточек на один файл
    for key, card_list in index["by_filename"].items():
        if len(card_list) > 1:
            issues.append(_issue(
                "PX-01", "Проверка соответствия сметных документов пояснительной записке",
                card_list[0].get("filename") or "",
                f"В ПЗ сметной содержится {len(card_list)} карточек с одинаковым именем "
                f"файла «{card_list[0].get('filename')}».",
                severity="Предупреждение",
            ))

    for t in SMETA_DOC_TYPES:
        for doc in package.get(t, []):
            fn = doc.get("filename", "")
            card = index["matched"].get(f"{t}::{fn}")
            if card is None:
                issues.append(_issue(
                    "PX-01", "Проверка соответствия сметных документов пояснительной записке",
                    fn,
                    f"Сметный документ ({t}) отсутствует в перечне проектной документации "
                    f"ПЗ сметной (ProjectDocumentationContent).",
                    doc_type=t,
                    smeta_num=doc.get("short_num") or "",
                ))
            else:
                expected = _card_doc_type(t)
                actual = str(card.get("doc_type") or "").strip().upper()
                if actual and actual != expected:
                    issues.append(_issue(
                        "PX-01", "Проверка соответствия сметных документов пояснительной записке",
                        fn,
                        f"Тип документа в ПЗ сметной не совпадает с фактическим типом файла.",
                        doc_type=t,
                        position="ProjectDocumentationContent/ProjectDocument/DocumentType",
                        expected=expected,
                        actual=actual,
                        smeta_num=doc.get("short_num") or "",
                    ))
    return issues


# ---------------------------------------------------------------------------
# PX-02. Наличие объектов сметных документов в ПЗ
# ---------------------------------------------------------------------------
@register_rule(
    code="PX-02",
    name="Соответствие наименований объектов в сметах описанию объекта в ПЗ",
    stage=STAGE,
    group=GROUP,
)
def px_02_objects_in_pz(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    index = build_pz_card_index(package)
    if index is None:
        return issues

    pz_names = [_norm_text(n) for n in _pz_object_names(index) if _norm_text(n)]

    for t in SMETA_DOC_TYPES:
        for doc in package.get(t, []):
            obj_name = _norm_text(_doc_object_name(doc))
            if not obj_name or not pz_names:
                continue
            found = any(obj_name == pn or obj_name in pn or pn in obj_name for pn in pz_names)
            if not found:
                issues.append(_issue(
                    "PX-02", "Проверка наличия объектов сметных документов в пояснительной записке",
                    doc.get("filename", ""),
                    "Наименование объекта в сметном документе не найдено в ПЗ сметной "
                    "(ни в наименовании объекта, ни в наименованиях частей объекта).",
                    doc_type=t,
                    position="ObjectDescription/Name",
                    expected="; ".join(_pz_object_names(index))[:250],
                    actual=_doc_object_name(doc),
                    smeta_num=doc.get("short_num") or "",
                ))
    return issues


# ---------------------------------------------------------------------------
# PX-03. Комплектность пакета сметных документов
# ---------------------------------------------------------------------------

@register_rule(
    code="PX-03",
    name="Контроль комплектности пакета документов (ССРСС, ОСР, ЛСР, ВОР, КАЦ)",
    stage=STAGE,
    group=GROUP,
)
def px_03_package_completeness(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = list()
    osr_docs = package.get("ОСР", list())
    lsr_docs = package.get("ЛСР", list())
    ssrss_docs = package.get("ССРСС", list())
    vor_docs = package.get("ВОР", list())
    ka_docs = package.get("КА", list())
    is_reexam = bool((ctx or {}).get("is_reexamination"))

    def _kind(d: dict) -> str:
        if d.get("change_kind"):
            return str(d["change_kind"])
        raw = f"{d.get('filename', '')} {d.get('full_num', '')} {d.get('name', '')}".lower()
        if re.search(r"(?:^|[\s(._-])искл(?:[\s)._-]|$)", raw) or "исключ" in raw:
            return "exclude"
        if re.search(r"(?:^|[\s(._-])(?:доб|доп)(?:[\s)._-]|$)", raw) or "добавл" in raw:
            return "add"
        return "regular"

    def _pref(d: dict) -> str:
        num = (d.get("short_num") or d.get("full_num") or "").strip()
        m = re.match(r"(\d{2})[-.](\d{2})", num)
        return f"{m.group(1)}-{m.group(2)}" if m else ""


    osr_keys = {(_pref(d), _kind(d)) for d in osr_docs if _pref(d)}
    osr_regular_prefs = {p for p, k in osr_keys if k == "regular"}
    vor_prefs = {_pref(d) for d in vor_docs if _pref(d)}

    lsr_by_key: dict = dict()
    for d in lsr_docs:
        p = _pref(d)
        if p:
            lsr_by_key.setdefault((p, _kind(d)), list()).append(d)

    if (osr_docs or lsr_docs) and not ssrss_docs and not is_reexam:
        issues.append(_issue(
            "PX-03", "Проверка наличия сметных документов в пакете сметных документов",
            "",
            "В пакете есть ОСР/ЛСР, но отсутствует сводный сметный расчет стоимости "
            "строительства (ССРСС).",
            doc_type="ССРСС",
        ))

    if ssrss_docs and not osr_docs and len(lsr_docs) > 1:
        issues.append(_issue(
            "PX-03", "Проверка наличия сметных документов в пакете сметных документов",
            "",
            "В пакете есть ССРСС, но отсутствуют объектные сметные расчеты (ОСР).",
            doc_type="ОСР",
        ))

    for p, k in sorted(osr_keys):
        if (p, k) not in lsr_by_key and not any(lp == p for lp, _ in lsr_by_key):
            suffix = " (доб.)" if k == "add" else (" (искл.)" if k == "exclude" else "")
            issues.append(_issue(
                "PX-03", "Проверка наличия сметных документов в пакете сметных документов",
                "",
                f"Для объектного сметного расчета «{p}{suffix}» в пакете нет ни одного "
                f"локального сметного расчета (ЛСР {p}-…).",
                doc_type="ЛСР",
            ))

    for (p, k), group_lsrs in sorted(lsr_by_key.items()):
        has_osr = (p, k) in osr_keys or (k == "regular" and p in osr_regular_prefs)
        # Если на объект внутри контура приходится только 1 ЛСР, ОСР не требуется (включается напрямую в ССРСС)
        if not has_osr and len(group_lsrs) > 1:
            suffix = " (доб.)" if k == "add" else (" (искл.)" if k == "exclude" else "")
            issues.append(_issue(
                "PX-03", "Проверка наличия сметных документов в пакете сметных документов",
                "",
                f"Локальные сметные расчеты «{p}{suffix}» ({len(group_lsrs)} шт.) не привязаны к объектному "
                f"сметному расчету (ОСР {p}{suffix}) — он отсутствует в пакете.",
                doc_type="ОСР",
                severity="Предупреждение",
            ))

    if not is_reexam:
        active_lsr_prefs = {p for (p, k) in lsr_by_key if k != "exclude"}
        for p in sorted(active_lsr_prefs - vor_prefs):
            issues.append(_issue(
                "PX-03", "Проверка наличия сметных документов в пакете сметных документов",
                "",
                f"Для локальных сметных расчетов с префиксом «{p}» в пакете нет ведомости "
                f"объемов работ (ВОР {p}-…).",
                doc_type="ВОР",
                severity="Предупреждение",
            ))

    if (osr_docs or lsr_docs) and not ka_docs:
        issues.append(_issue(
            "PX-03", "Проверка наличия сметных документов в пакете сметных документов",
            "",
            "В пакете отсутствует конъюнктурный анализ цен (КАЦ) при наличии сметных "
            "расчетов в текущем уровне цен.",
            doc_type="КА",
            severity="Предупреждение",
        ))
    return issues


# ---------------------------------------------------------------------------
# PX-05. Соответствие реквизитов сметных документов ПЗ
# ---------------------------------------------------------------------------
@register_rule(
    code="PX-05",
    name="Сверка шифров, наименований, итоговых сумм и уровня цен с карточками ПЗ",
    stage=STAGE,
    group=GROUP,
)
def px_05_requisites_vs_pz(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    index = build_pz_card_index(package)
    if index is None:
        return issues

    for t in SMETA_DOC_TYPES:
        for doc in package.get(t, []):
            fn = doc.get("filename", "")
            card = index["matched"].get(f"{t}::{fn}")
            if card is None:
                continue
            num = doc.get("short_num") or ""

            # 1. Шифр документа
            card_code = str(card.get("doc_code") or "").strip()
            if card_code:
                doc_code = (doc.get("short_num") or doc.get("full_num") or "").strip()
                if _norm_text(doc_code) and _norm_text(card_code) != _norm_text(doc_code):
                    issues.append(_issue(
                        "PX-05", "Проверка соответствия реквизитов сметных документов пояснительной записке",
                        fn, "Шифр документа не совпадает с указанным в ПЗ сметной (DocumentCode).",
                        doc_type=t, position="ProjectDocument/DocumentCode",
                        expected=card_code, actual=doc_code,
                        severity="Предупреждение", smeta_num=num,
                    ))

            # 2. Наименование документа
            card_name = str(card.get("doc_name") or "").strip()
            doc_name = (doc.get("name") or "").strip()
            if card_name and doc_name and _norm_text(card_name) != _norm_text(doc_name):
                issues.append(_issue(
                    "PX-05", "Проверка соответствия реквизитов сметных документов пояснительной записке",
                    fn, "Наименование документа не совпадает с указанным в ПЗ сметной (DocumentName).",
                    doc_type=t, position="ProjectDocument/DocumentName",
                    expected=card_name[:250], actual=doc_name[:250],
                    severity="Предупреждение", smeta_num=num,
                ))

            # 3. Итоговая стоимость (SummaryData/TotalCost)
            card_total = _card_total(card)
            doc_total = _doc_total_thousands(doc)
            if card_total > 0 and doc_total is not None:
                # В карточке ПЗ: для ЛСР — рубли, для ОСР/ССРСС — тыс. руб.
                units = _cost_cost_units(t)
                expected_thousands = card_total / 1000.0 if units == "руб." else card_total
                if abs(expected_thousands - doc_total) > COST_TOLERANCE_THOUSANDS:
                    issues.append(_issue(
                        "PX-05", "Проверка соответствия реквизитов сметных документов пояснительной записке",
                        fn, "Итоговая стоимость документа не совпадает со сводным показателем "
                            "в ПЗ сметной (SummaryData/TotalCost).",
                        doc_type=t, position="ProjectDocument/SummaryData/TotalCost",
                        expected=f"{expected_thousands:,.2f} тыс. руб.".replace(",", " "),
                        actual=f"{doc_total:,.2f} тыс. руб.".replace(",", " "),
                        smeta_num=num,
                    ))

            # 4. Текущий уровень цен (сравниваем для ЛСР, где он reliably извлечен)
            card_level = _card_price_level(card, "curent_price_level")
            doc_level = str(doc.get("current_price_level") or "").strip()
            if card_level and doc_level:
                if card_level != doc_level:
                    issues.append(_issue(
                        "PX-05", "Проверка соответствия реквизитов сметных документов пояснительной записке",
                        fn, "Текущий уровень цен в документе не совпадает с указанным в ПЗ сметной.",
                        doc_type=t, position="ProjectDocument/SummaryData/CurentPriceLevel",
                        expected=card_level, actual=doc_level,
                        severity="Предупреждение", smeta_num=num,
                    ))
    return issues


# ---------------------------------------------------------------------------
# PX-06. Соответствие файлов приложенной описи (описью считается перечень
#        файлов из карточек ПЗ; фактический состав — загруженные файлы и
#        приложения к архивам)
# ---------------------------------------------------------------------------
@register_rule(
    code="PX-06",
    name="Сверка фактического состава загруженных файлов с описью в ПЗ",
    stage=STAGE,
    group=GROUP,
)
def px_06_files_vs_inventory(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    index = build_pz_card_index(package)
    if index is None:
        return issues

    pz_filenames = {_norm_filename(p.get("filename")) for p in index["pz_docs"]}
    pz_filenames |= {_norm_filename(p.get("filename")) for p in package.get("ПЗ проектная", [])}

    declared = {_norm_filename(c.get("filename")) for c in index["cards"] if c.get("filename")}
    declared_keys = {_file_key(c.get("filename")) for c in index["cards"] if c.get("filename")}

    actual = {_norm_filename(d.get("filename")) for d in package.get("documents", []) if d.get("filename")}
    actual |= {_norm_filename(a) for a in package.get("attached_files", [])}
    actual -= pz_filenames  # сами файлы ПЗ в опись не входят

    for name in sorted(declared - actual):
        if not name:
            continue
        issues.append(_issue(
            "PX-06", "Проверка соответствия реквизитов сметных документов приложенной описи",
            name,
            "Файл, заявленный в ПЗ сметной (ProjectDocument/File/FileName), отсутствует "
            "в загруженном пакете.",
            position="ProjectDocument/File/FileName",
            expected=name,
        ))

    for name in sorted(actual - declared):
        # файл считается незаявленным, только если его стебель не совпал ни с одной карточкой
        if _file_key(name) in declared_keys:
            continue
        issues.append(_issue(
            "PX-06", "Проверка соответствия реквизитов сметных документов приложенной описи",
            name,
            "Файл загружен в пакет, но не заявлен в перечне проектной документации "
            "ПЗ сметной.",
            position="ProjectDocumentationContent",
            actual=name,
            severity="Предупреждение",
        ))
    return issues
