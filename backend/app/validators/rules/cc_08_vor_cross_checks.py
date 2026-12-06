import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Перекрестные проверки"
GROUP = "Проверка соответствия позиций ЛСР и ВОР"


def _norm_filename(fn: Optional[str]) -> str:
    if not fn:
        return ""
    s = Path(str(fn).strip()).stem
    s = re.sub(r"\s+", " ", s.replace("\xa0", " ")).strip().lower()
    return s


def _norm_pos(pos: Optional[str]) -> str:
    return re.sub(r"\s+", "", str(pos or "")).strip()


def _parse_unit(unit: Optional[str]) -> Tuple[float, str]:
    """
    Разбирает единицу измерения с кратностью, например:
    '100 м' -> (100.0, 'м'), '1000 шт' -> (1000.0, 'шт'), 'м3' -> (1.0, 'м3'), 'шт.' -> (1.0, 'шт').
    """
    if not unit:
        return 1.0, ""
    s = str(unit).strip().lower().replace("\xa0", " ")
    s = re.sub(r"\s+", " ", s).rstrip(".")
    s = s.replace("м³", "м3").replace("м²", "м2").replace("куб.м", "м3").replace("кв.м", "м2")

    m = re.match(r"^(\d+(?:[.,]\d+)?)\s*(.+)$", s)
    if m:
        mult = float(m.group(1).replace(",", "."))
        base = m.group(2).strip().rstrip(".")
        return mult, base
    return 1.0, s


def _build_vor_index(package: dict) -> Tuple[Dict[str, dict], Dict[Tuple[str, str], dict]]:
    """
    Строит два индекса по загруженным файлам ВОР:
    1. vor_by_file: нормализованное имя файла (без расширения) -> словарь документа ВОР.
    2. items_by_file_pos: (norm_filename, pos_num) -> словарь позиции ВОР.
    """
    vor_by_file: Dict[str, dict] = {}
    items_by_file_pos: Dict[Tuple[str, str], dict] = {}

    for vor in package.get("ВОР", []):
        fn_key = _norm_filename(vor.get("filename"))
        if fn_key:
            vor_by_file[fn_key] = vor

        for v_item in vor.get("items", []):
            p_num = _norm_pos(v_item.get("num"))
            if fn_key and p_num:
                items_by_file_pos[(fn_key, p_num)] = v_item

    return vor_by_file, items_by_file_pos


# ==============================================================================
# 1. Проверка возможности сравнения объемов работ в позициях ЛСР и ВОР
# ==============================================================================
@register_rule(
    code="CC-08-01",
    name="Проверка возможности сравнения объемов работ в позициях ЛСР и ВОР",
    stage=STAGE,
    group=GROUP,
)
def cc_08_01_vor_units_comparable(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    vor_by_file, items_by_file_pos = _build_vor_index(package)
    if not vor_by_file:
        return issues

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        lsr_unit_mult, lsr_unit_base = 1.0, ""

        for item in lsr.get("items", []):
            links = item.get("vor_links") or []
            if not links:
                continue

            lsr_unit_raw = str(item.get("unit") or "").strip()
            lsr_unit_mult, lsr_unit_base = _parse_unit(lsr_unit_raw)

            for lnk in links:
                f_key = _norm_filename(lnk.get("file"))
                p_num = _norm_pos(lnk.get("pos"))
                v_item = items_by_file_pos.get((f_key, p_num))
                if not v_item:
                    continue

                vor_unit_raw = str(v_item.get("unit") or "").strip()
                _, vor_unit_base = _parse_unit(vor_unit_raw)

                if lsr_unit_base and vor_unit_base and lsr_unit_base != vor_unit_base:
                    issues.append(
                        AuditIssue(
                            rule_code="CC-08-01",
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=str(item.get("num", "")),
                            check_name="Проверка возможности сравнения объемов работ в позициях ЛСР и ВОР",
                            description=(
                                f"Невозможно сравнить объемы в позиции {item.get('num', '')} ЛСР ({lsr_num}) "
                                f"и позиции {p_num} ВОР ({lnk.get('file', '')}): несопоставимые единицы измерения."
                            ),
                            expected=vor_unit_raw or "Сопоставимая ед. изм.",
                            actual=lsr_unit_raw or "Не указана",
                            severity="Ошибка",
                        )
                    )
    return issues


# ==============================================================================
# 2. Проверка наличия документа ВОР указанного в позиции ЛСР
# ==============================================================================
@register_rule(
    code="CC-08-02",
    name="Проверка наличия документа ВОР указанного в позиции ЛСР",
    stage=STAGE,
    group=GROUP,
)
def cc_08_02_vor_file_exists(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    vor_by_file, _ = _build_vor_index(package)

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        reported_missing = set()

        for item in lsr.get("items", []):
            for lnk in item.get("vor_links") or []:
                ref_file = str(lnk.get("file") or "").strip()
                if not ref_file:
                    continue
                f_key = _norm_filename(ref_file)
                if f_key not in vor_by_file and f_key not in reported_missing:
                    reported_missing.add(f_key)
                    issues.append(
                        AuditIssue(
                            rule_code="CC-08-02",
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=str(item.get("num", "")),
                            check_name="Проверка наличия документа ВОР указанного в позиции ЛСР",
                            description=(
                                f"В позиции {item.get('num', '')} ЛСР ({lsr_num}) указана ссылка на файл ВОР "
                                f"«{ref_file}», который отсутствует в проверяемом пакете документов."
                            ),
                            expected=ref_file,
                            actual="Файл ВОР не загружен",
                            severity="Ошибка",
                        )
                    )
    return issues


# ==============================================================================
# 3. Проверка наличия позиции документа ВОР, указанного в позиции ЛСР
# ==============================================================================
@register_rule(
    code="CC-08-03",
    name="Проверка наличия позиции документа ВОР, указанного в позиции ЛСР",
    stage=STAGE,
    group=GROUP,
)
def cc_08_03_vor_position_exists(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    vor_by_file, items_by_file_pos = _build_vor_index(package)
    if not vor_by_file:
        return issues

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            for lnk in item.get("vor_links") or []:
                ref_file = str(lnk.get("file") or "").strip()
                p_num = _norm_pos(lnk.get("pos"))
                f_key = _norm_filename(ref_file)

                if f_key in vor_by_file and p_num and (f_key, p_num) not in items_by_file_pos:
                    issues.append(
                        AuditIssue(
                            rule_code="CC-08-03",
                            stage=STAGE,
                            group=GROUP,
                            filename=lsr_fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=str(item.get("num", "")),
                            check_name="Проверка наличия позиции документа ВОР, указанного в позиции ЛСР",
                            description=(
                                f"В позиции {item.get('num', '')} ЛСР ({lsr_num}) указана ссылка на позицию №{p_num} "
                                f"в файле ВОР «{ref_file}», но такой позиции в ВОР не существует."
                            ),
                            expected=f"Позиция №{p_num} в {ref_file}",
                            actual="Позиция не найдена",
                            severity="Ошибка",
                        )
                    )
    return issues
# ==============================================================================
# 4. Проверка наличия связей в ЛСР с ВОР
# ==============================================================================
@register_rule(
    code="CC-08-04",
    name="Проверка наличия связей в ЛСР с ВОР",
    stage=STAGE,
    group=GROUP,
)
def cc_08_04_lsr_has_vor_links(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    if not package.get("ВОР"):
        return issues

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        items = lsr.get("items", [])
        if not items:
            continue

        has_any_link = any(bool(it.get("vor_links")) for it in items)
        if not has_any_link:
            issues.append(
                AuditIssue(
                    rule_code="CC-08-04",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    check_name="Проверка наличия связей в ЛСР с ВОР",
                    description=(
                        f"В локальном сметном расчете ({lsr_num}) полностью отсутствуют связи (<QTF>) "
                        f"с ведомостями объемов работ (ВОР), загруженными в пакет."
                    ),
                    expected="Наличие ссылок на ВОР в позициях ЛСР",
                    actual="Связи с ВОР отсутствуют",
                    severity="Ошибка",
                )
            )
    return issues


# ==============================================================================
# 5. Проверка наличия связей в ЛСР с позициями ВОР
# ==============================================================================
@register_rule(
    code="CC-08-05",
    name="Проверка наличия связей в ЛСР с позициями ВОР",
    stage=STAGE,
    group=GROUP,
)
def cc_08_05_lsr_items_have_vor_positions(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    if not package.get("ВОР"):
        return issues

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            links = item.get("vor_links") or []
            if not links:
                issues.append(
                    AuditIssue(
                        rule_code="CC-08-05",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=str(item.get("num", "")),
                        check_name="Проверка наличия связей в ЛСР с позициями ВОР",
                        description=(
                            f"В позиции {item.get('num', '')} ({item.get('code', '')} — {item.get('name', '')}) "
                            f"ЛСР ({lsr_num}) не заполнена ссылка на позицию ВОР (<NumQTF>)."
                        ),
                        expected="Ссылка на файл и номер позиции ВОР",
                        actual="Ссылка отсутствует",
                        severity="Замечание",
                    )
                )
            else:
                for lnk in links:
                    if not _norm_pos(lnk.get("pos")):
                        issues.append(
                            AuditIssue(
                                rule_code="CC-08-05",
                                stage=STAGE,
                                group=GROUP,
                                filename=lsr_fn,
                                doc_type="ЛСР",
                                smeta_num=lsr_num,
                                position=str(item.get("num", "")),
                                check_name="Проверка наличия связей в ЛСР с позициями ВОР",
                                description=(
                                    f"В позиции {item.get('num', '')} ЛСР ({lsr_num}) указан файл ВОР "
                                    f"«{lnk.get('file', '')}», но не указан номер позиции ВОР (<NumQTF>)."
                                ),
                                expected="Номер позиции ВОР",
                                actual="Не указан",
                                severity="Ошибка",
                            )
                        )
    return issues


# ==============================================================================
# 6. Проверка соответствия объемов работ в позициях ЛСР и ВОР
# ==============================================================================
@register_rule(
    code="CC-08-06",
    name="Проверка соответствия объемов работ в позициях ЛСР и ВОР",
    stage=STAGE,
    group=GROUP,
)
def cc_08_06_vor_quantities_match(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Сверяет объемы работ между ЛСР и ВОР с учетом:
    - коэффициентов кратности единиц измерения (например, '100 м' в ЛСР против 'м' в ВОР);
    - ситуации, когда одна позиция ВОР закрывается несколькими расценками ЛСР
      (как в вашем реальном файле: позиция 10 ВОР 23.05 т привязана к поз. 10 и 11 ЛСР по 23.05 т).
    """
    issues: List[AuditIssue] = []
    vor_by_file, items_by_file_pos = _build_vor_index(package)
    if not vor_by_file:
        return issues

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            links = item.get("vor_links") or []
            if not links:
                continue

            lsr_qty = float(item.get("qty") or 0.0)
            lsr_mult, lsr_base = _parse_unit(item.get("unit"))
            lsr_norm_qty = lsr_qty * lsr_mult

            # Суммируем объемы привязанных позиций ВОР (если к одной позиции ЛСР привязано несколько строк ВОР)
            vor_total_norm_qty = 0.0
            comparable = True
            matched_any = False

            for lnk in links:
                f_key = _norm_filename(lnk.get("file"))
                p_num = _norm_pos(lnk.get("pos"))
                v_item = items_by_file_pos.get((f_key, p_num))
                if not v_item:
                    comparable = False
                    break

                vor_mult, vor_base = _parse_unit(v_item.get("unit"))
                if lsr_base and vor_base and lsr_base != vor_base:
                    comparable = False
                    break

                vor_total_norm_qty += float(v_item.get("qty") or 0.0) * vor_mult
                matched_any = True

            if not comparable or not matched_any:
                continue

            # Допуск 0.005 для учета округления
            if abs(lsr_norm_qty - vor_total_norm_qty) > 0.005:
                vor_in_lsr_units = round(vor_total_norm_qty / lsr_mult, 5)
                issues.append(
                    AuditIssue(
                        rule_code="CC-08-06",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=str(item.get("num", "")),
                        check_name="Проверка соответствия объемов работ в позициях ЛСР и ВОР",
                        description=(
                            f"Объем работ в позиции {item.get('num', '')} ЛСР ({lsr_num}) "
                            f"не соответствует объему по связанным позициям ВОР."
                        ),
                        expected=f"{vor_in_lsr_units:g} ({item.get('unit', '')})",
                        actual=f"{lsr_qty:g} ({item.get('unit', '')})",
                        severity="Ошибка",
                    )
                )
    return issues


# ==============================================================================
# 7. Проверка соответствия позиции ЛСР с работой ВОР
# ==============================================================================
@register_rule(
    code="CC-08-07",
    name="Проверка соответствия позиции ЛСР с работой ВОР",
    stage=STAGE,
    group=GROUP,
)
def cc_08_07_lsr_item_matches_vor_work(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Обратная проверка полноты переноса ВОР в смету:
    проверяет, что каждая работа из загруженного ВОР учтена хотя бы в одной позиции ЛСР.
    """
    issues: List[AuditIssue] = []
    vor_list = package.get("ВОР", [])
    lsr_list = package.get("ЛСР", [])
    if not vor_list or not lsr_list:
        return issues

    used_vor_positions = set()
    for lsr in lsr_list:
        for item in lsr.get("items", []):
            for lnk in item.get("vor_links") or []:
                f_key = _norm_filename(lnk.get("file"))
                p_num = _norm_pos(lnk.get("pos"))
                if f_key and p_num:
                    used_vor_positions.add((f_key, p_num))

    for vor in vor_list:
        vor_fn = vor.get("filename", "")
        vor_num = vor.get("full_num") or vor_fn
        f_key = _norm_filename(vor_fn)

        for v_item in vor.get("items", []):
            if v_item.get("is_sub_resource"):
                continue
            p_num = _norm_pos(v_item.get("num"))
            if (f_key, p_num) not in used_vor_positions:
                issues.append(
                    AuditIssue(
                        rule_code="CC-08-07",
                        stage=STAGE,
                        group=GROUP,
                        filename=vor_fn,
                        doc_type="ВОР",
                        smeta_num=vor_num,
                        position=p_num,
                        check_name="Проверка соответствия позиции ЛСР с работой ВОР",
                        description=(f"Работа №{p_num} «{v_item.get('name', '')}» из ВОР ({vor_num}) "
                        f"не привязана ни к одной позиции в локальных сметных расчетах пакета."),
                        expected="Учет работы ВОР в ЛСР",
                        actual="Не привязана в ЛСР",
                        severity="Замечание",
                        )
                )       
    return issues

