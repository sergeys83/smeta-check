import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 3. Междокументный аудит сметного пакета"
GROUP = "Сверка объемов работ и единиц измерения между ЛСР и ВОР"


def _norm_filename(fn: Optional[str]) -> str:
    if not fn:
        return ""
    s = Path(str(fn).strip()).stem
    s = re.sub(r"\s+", " ", s.replace("\xa0", " ")).strip().lower()
    return s


def _norm_pos(pos: Optional[str]) -> str:
    return re.sub(r"\s+", "", str(pos or "")).strip()


def _parse_unit(unit: Optional[str]) -> Tuple[float, str]:
    if not unit:
        return 1.0, ""
    s = str(unit).strip().lower().replace("\xa0", " ")
    s = re.sub(r"\s+", " ", s).rstrip(".")
    s = s.replace("м³", "м3").replace("м²", "м2").replace("куб.м", "м3").replace("кв.м", "м2")
    s = re.sub(r"\b1\s*т\s*груза\b", "т", s)
    s = re.sub(r"\bт\s*груза\b", "т", s)

    m = re.match(r"^(\d+(?:[.,]\d+)?)\s*(.+)$", s)
    if m:
        mult = float(m.group(1).replace(",", "."))
        base = m.group(2).strip().rstrip(".")
        return mult, base
    return 1.0, s


def _build_vor_index(
    package: dict,
) -> Tuple[Dict[str, dict], Dict[Tuple[str, str], dict], Dict[Tuple[str, str], str]]:
    """
    Строит три индекса по загруженным файлам ВОР:
    1. vor_by_file: нормализованное имя файла (без расширения) -> словарь документа ВОР.
    2. items_by_file_pos: (norm_filename, pos_num) -> словарь позиции ВОР (включая ресурсы со сквозным номером).
    3. sub_to_parent_pos: (norm_filename, sub_pos_num) -> номер родительской работы ВОР.
    """
    vor_by_file: Dict[str, dict] = {}
    items_by_file_pos: Dict[Tuple[str, str], dict] = {}
    sub_to_parent_pos: Dict[Tuple[str, str], str] = {}

    for vor in package.get("ВОР", []):
        fn_key = _norm_filename(vor.get("filename"))
        if fn_key:
            vor_by_file[fn_key] = vor

        current_work_num = ""
        for v_item in vor.get("items", []):
            is_sub = bool(v_item.get("is_sub_resource"))
            p_num = _norm_pos(v_item.get("num"))
            if not is_sub:
                current_work_num = p_num
                if fn_key and p_num:
                    items_by_file_pos[(fn_key, p_num)] = v_item
            else:
                if fn_key and p_num:
                    items_by_file_pos.setdefault((fn_key, p_num), v_item)
                    if current_work_num:
                        sub_to_parent_pos[(fn_key, p_num)] = current_work_num

    return vor_by_file, items_by_file_pos, sub_to_parent_pos


# ==============================================================================
# 1. Проверка возможности сравнения объемов работ в позициях ЛСР и ВОР
# ==============================================================================
@register_rule(
    code="CC-08-01",
    name="Сопоставимость единиц измерения в связанных строках ЛСР и ВОР",
    stage=STAGE,
    group=GROUP,
)
def cc_08_01_vor_units_comparable(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    vor_by_file, items_by_file_pos, _ = _build_vor_index(package)
    if not vor_by_file:
        return issues

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            links = item.get("vor_links") or []
            if not links:
                continue

            lsr_unit_raw = str(item.get("unit") or "").strip()
            _, lsr_unit_base = _parse_unit(lsr_unit_raw)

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
                            check_name="Сопоставимость единиц измерения в связанных строках ЛСР и ВОР",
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
    name="Наличие в архиве файла ВОР, на который ссылается позиция ЛСР",
    stage=STAGE,
    group=GROUP,
)
def cc_08_02_vor_file_exists(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    vor_by_file, _, _ = _build_vor_index(package)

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
                            check_name="Наличие в архиве файла ВОР, на который ссылается позиция ЛСР",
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
    name="Наличие указанного номера строки внутри файла ВОР",
    stage=STAGE,
    group=GROUP,
)
def cc_08_03_vor_position_exists(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    vor_by_file, items_by_file_pos, _ = _build_vor_index(package)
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
                            check_name="Наличие указанного номера строки внутри файла ВОР",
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
# 6. Проверка соответствия объемов работ в позициях ЛСР и ВОР
# ==============================================================================
@register_rule(
    code="CC-08-06",
    name="Сверка физобъемов между позицией ЛСР и строками ВОР (с учетом кратности измерителя)",
    stage=STAGE,
    group=GROUP,
)
def cc_08_06_vor_quantities_match(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Сверяет объемы работ между ЛСР и ВОР с учетом:
    - коэффициентов кратности единиц измерения (например, '100 м' в ЛСР против 'м' в ВОР);
    - ситуации, когда одна позиция ВОР закрывается несколькими расценками ЛСР.
    """
    issues: List[AuditIssue] = list()
    vor_by_file, items_by_file_pos, _ = _build_vor_index(package)
    if not vor_by_file:
        return issues

    for lsr in package.get("ЛСР", list()):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", list()):
            links = item.get("vor_links") or list()
            if not links:
                continue

            lsr_qty = float(item.get("qty") or 0.0)
            lsr_mult, lsr_base = _parse_unit(item.get("unit"))
            lsr_norm_qty = lsr_qty * lsr_mult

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

            if abs(abs(lsr_norm_qty) - abs(vor_total_norm_qty)) > 0.02:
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
                        check_name="Сверка физобъемов между позицией ЛСР и строками ВОР (с учетом кратности измерителя)",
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
    name="Полнота переноса позиций ведомости объемов работ (ВОР) в локальные сметы",
    stage=STAGE,
    group=GROUP,
)
def cc_08_07_lsr_item_matches_vor_work(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Обратная проверка полноты переноса ВОР в смету:
    выдает 1 сводное замечание на файл ВОР (либо что ВОР не привязан вообще,
    либо список непривязанных номеров позиций).
    """
    issues: List[AuditIssue] = list()
    if (ctx or {}).get("is_reexamination"):
        return issues

    vor_list = package.get("ВОР", list())
    lsr_list = package.get("ЛСР", list())
    if not vor_list or not lsr_list:
        return issues

    _, _, sub_to_parent_pos = _build_vor_index(package)

    used_vor_positions = set()
    used_vor_files = set()
    for lsr in lsr_list:
        for item in lsr.get("items", list()):
            for lnk in item.get("vor_links") or list():
                f_key = _norm_filename(lnk.get("file"))
                p_num = _norm_pos(lnk.get("pos"))
                if f_key:
                    used_vor_files.add(f_key)
                if f_key and p_num:
                    used_vor_positions.add((f_key, p_num))
                    parent_num = sub_to_parent_pos.get((f_key, p_num))
                    if parent_num:
                        used_vor_positions.add((f_key, parent_num))

    for vor in vor_list:
        vor_fn = vor.get("filename", "")
        vor_num = vor.get("full_num") or vor_fn
        f_key = _norm_filename(vor_fn)

        work_positions = [
            _norm_pos(v_item.get("num"))
            for v_item in vor.get("items", list())
            if not v_item.get("is_sub_resource") and _norm_pos(v_item.get("num"))
        ]
        if not work_positions:
            continue

        unlinked_nums = [p for p in work_positions if (f_key, p) not in used_vor_positions]
        if not unlinked_nums:
            continue

        if f_key not in used_vor_files or len(unlinked_nums) == len(work_positions):
            issues.append(
                AuditIssue(
                    rule_code="CC-08-07",
                    stage=STAGE,
                    group=GROUP,
                    filename=vor_fn,
                    doc_type="ВОР",
                    smeta_num=vor_num,
                    position="Все позиции ВОР",
                    check_name="Полнота переноса позиций ведомости объемов работ (ВОР) в локальные сметы",
                    description=f"Ведомость объемов работ ({vor_num}) не привязана ни к одной позиции локальных сметных расчетов пакета.",
                    expected="Привязка позиций ВОР в ЛСР",
                    actual=f"Не привязано ни одной позиции (всего {len(work_positions)})",
                    severity="Замечание",
                )
            )
        else:
            shown = ", ".join(unlinked_nums[:30])
            if len(unlinked_nums) > 30:
                shown += f" и ещё {len(unlinked_nums) - 30}"
            issues.append(
                AuditIssue(
                    rule_code="CC-08-07",
                    stage=STAGE,
                    group=GROUP,
                    filename=vor_fn,
                    doc_type="ВОР",
                    smeta_num=vor_num,
                    position=shown,
                    check_name="Полнота переноса позиций ведомости объемов работ (ВОР) в локальные сметы",
                    description=(
                        f"В ведомости объемов работ ({vor_num}) не привязаны к ЛСР "
                        f"{len(unlinked_nums)} из {len(work_positions)} позиций: № {shown}."
                    ),
                    expected="Учет всех работ ВОР в ЛСР",
                    actual=f"Не привязано позиций: {len(unlinked_nums)}",
                    severity="Замечание",
                )
            )

    return issues
