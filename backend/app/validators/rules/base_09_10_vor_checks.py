from pathlib import Path
from typing import List, Set
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 1. Аудит нормативной базы и состава сметных позиций"

GROUP_VOR_LINKS = "Контроль привязки позиций ЛСР к ведомостям объемов работ (ВОР)"
GROUP_VOR_COMPLETENESS = "Контроль идентификаторов обоснований (<FileID>) и сквозной нумерации ВОР"

@register_rule(
    code="BASE-09-01",
    name="Наличие ссылок на позиции ВОР (<QTF>) в строках локальной сметы",
    stage=STAGE,
    group=GROUP_VOR_LINKS,
)
def base_09_01_vor_file_links_presence(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Проверяет наличие ссылок на файл ВОР (<QTF>/<FileNameQTF>) в позициях ЛСР:
    - если ссылок нет ни в одной рабочей позиции ЛСР — 1 Ошибка на весь файл ЛСР;
    - если ссылки заполнены частично в рабочих позициях — 1 Замечание с перечислением позиций;
    - если ссылки не заполнены в ресурсных позициях — 1 Уведомление с перечислением позиций;
    - если в пакете есть ВОР/вложения — проверяет наличие указанного файла ВОР.
    """
    issues: List[AuditIssue] = []

    vor_filenames: Set[str] = {
        Path(str(v.get("filename") or "")).name.lower()
        for v in package.get("ВОР", [])
        if v.get("filename")
    }
    attached_filenames: Set[str] = {
        Path(str(fn)).name.lower()
        for fn in (package.get("attached_files") or [])
        if fn
    }
    all_known_files = vor_filenames | attached_filenames

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        all_items = lsr.get("items") or []
        work_items = [it for it in all_items if it.get("is_work", True)]
        if not work_items:
            continue

        unlinked_work_pos: List[str] = []
        unlinked_res_pos: List[str] = []
        linked_work_count = 0
        missing_by_file: dict[str, List[str]] = {}

        for item in all_items:
            is_work = bool(item.get("is_work", True))
            pos = str(item.get("num") or "").strip()
            vor_links = item.get("vor_links") or []
            valid_links = [
                lnk for lnk in vor_links
                if isinstance(lnk, dict) and str(lnk.get("file") or "").strip()
            ]

            if not valid_links:
                if pos:
                    if is_work:
                        unlinked_work_pos.append(pos)
                    else:
                        unlinked_res_pos.append(pos)
                continue

            if is_work:
                linked_work_count += 1

            for lnk in valid_links:
                ref_file = str(lnk.get("file") or "").strip()
                ref_base = Path(ref_file).name.lower()
                if ref_base and ref_base not in all_known_files and pos:
                    missing_by_file.setdefault(ref_file, []).append(pos)

        if linked_work_count == 0 and unlinked_work_pos:
            issues.append(
                AuditIssue(
                    rule_code="BASE-09-01",
                    stage=STAGE,
                    group=GROUP_VOR_LINKS,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position="Все позиции ЛСР",
                    check_name="Наличие ссылок на позиции ВОР (<QTF>) в строках локальной сметы",
                    description=(
                        f"Во всем файле ЛСР ({lsr_num}) отсутствуют ссылки на файл ведомости "
                        f"объемов работ (<QTF>/<FileNameQTF>)."
                    ),
                    expected="Указание имени файла ВОР и номера позиции в блоке <QTF>",
                    actual="Ссылки на файл ВОР отсутствуют во всём документе",
                    severity="Уведомление",
                )
            )
        else:
            if unlinked_work_pos:
                joined_work = ", ".join(unlinked_work_pos)
                issues.append(
                    AuditIssue(
                        rule_code="BASE-09-01",
                        stage=STAGE,
                        group=GROUP_VOR_LINKS,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=joined_work,
                        check_name="Наличие ссылок на позиции ВОР (<QTF>) в строках локальной сметы",
                        description=(
                            f"В ЛСР ({lsr_num}) частично не заполнены ссылки на файл ведомости объемов работ "
                            f"(<QTF>/<FileNameQTF>) в расценках: {joined_work}."
                        ),
                        expected="Указание имени файла ВОР и номера позиции в блоке <QTF>",
                        actual=f"Отсутствуют ссылки в поз.: {joined_work}",
                        severity="Замечание",
                    )
                )
            if unlinked_res_pos:
                joined_res = ", ".join(unlinked_res_pos)
                issues.append(
                    AuditIssue(
                        rule_code="BASE-09-01",
                        stage=STAGE,
                        group=GROUP_VOR_LINKS,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=joined_res,
                        check_name="Наличие ссылок на позиции ВОР (<QTF>) в строках локальной сметы",
                        description=(
                            f"Для ресурсных позиций ЛСР не заполнены ссылки на ведомость объемов работ (<QTF>) ({joined_res})"
                        ),
                        expected="Указание имени файла ВОР и номера позиции в блоке <QTF>",
                        actual=f"Отсутствуют ссылки в поз.: {joined_res}",
                        severity="Уведомление",
                    )
                )

        for ref_file, pos_list in missing_by_file.items():
            joined_missing = ", ".join(pos_list)
            issues.append(
                AuditIssue(
                    rule_code="BASE-09-01",
                    stage=STAGE,
                    group=GROUP_VOR_LINKS,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position=joined_missing,
                    check_name="Наличие ссылок на позиции ВОР (<QTF>) в строках локальной сметы",
                    description=(
                        f"В ЛСР ({lsr_num}) в поз. {joined_missing} указана ссылка на файл ВОР "
                        f"«{ref_file}», который отсутствует в загруженном пакете документов."
                    ),
                    expected=f"Наличие файла {ref_file} в составе пакета",
                    actual="Указанный файл ВОР не найден в пакете",
                    severity="Ошибка",
                )
            )

    return issues



@register_rule(
    code="BASE-09-02",
    name="Валидация идентификаторов файлов обоснований (<FileID>) в позициях ВОР",
    stage=STAGE,
    group=GROUP_VOR_COMPLETENESS,
)
def base_09_02_vor_justification_file_id(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Проверяет корректность идентификаторов файлов обоснования (<Files>/<File>/<ID>)
    и ссылок на них (<Links>/<Link>/<FileID>) в позициях ВОР.
    """
    issues: List[AuditIssue] = []

    for vor in package.get("ВОР", []):
        vor_fn = vor.get("filename", "")
        vor_num = vor.get("full_num") or vor.get("short_num") or vor_fn

        file_entries = vor.get("file_entries")
        has_detailed_files = isinstance(file_entries, list)
        valid_ids: Set[str] = set()

        if has_detailed_files:
            seen_ids: Set[str] = set()
            for idx, fe in enumerate(file_entries, start=1):
                f_id = str(fe.get("id") or "").strip()
                f_name = str(fe.get("filename") or "").strip()

                if not f_id:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-09-02",
                            stage=STAGE,
                            group=GROUP_VOR_COMPLETENESS,
                            filename=vor_fn,
                            doc_type="ВОР",
                            smeta_num=vor_num,
                            position=f"Файл № {idx}",
                            check_name="Валидация идентификаторов файлов обоснований (<FileID>) в позициях ВОР",
                            description=(
                                f"В разделе <Files> ВОР ({vor_num}) у файла «{f_name or f'№ {idx}'}» "
                                f"не заполнен идентификатор (<ID>)."
                            ),
                            expected="Уникальный непустой идентификатор файла <ID>",
                            actual="Идентификатор <ID> отсутствует",
                            severity="Ошибка",
                        )
                    )
                    continue

                if f_id in seen_ids:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-09-02",
                            stage=STAGE,
                            group=GROUP_VOR_COMPLETENESS,
                            filename=vor_fn,
                            doc_type="ВОР",
                            smeta_num=vor_num,
                            position=f"Файл ID={f_id}",
                            check_name="Валидация идентификаторов файлов обоснований (<FileID>) в позициях ВОР",
                            description=(
                                f"В разделе <Files> ВОР ({vor_num}) обнаружен дублирующийся "
                                f"идентификатор файла обоснования <ID> = «{f_id}»."
                            ),
                            expected="Уникальные идентификаторы файлов обоснования",
                            actual=f"Дубликат ID={f_id}",
                            severity="Ошибка",
                        )
                    )
                seen_ids.add(f_id)
                valid_ids.add(f_id)

        for item in vor.get("items", []):
            if item.get("is_sub_resource"):
                continue

            pos = str(item.get("num", ""))
            name = str(item.get("name") or "").strip()
            raw_links = item.get("raw_links")
            linked_files = item.get("linked_files") or []

            if isinstance(raw_links, list):
                for lnk in raw_links:
                    f_id = str(lnk.get("file_id") or "").strip()
                    f_name = str(lnk.get("file") or "").strip()
                    if not f_id:
                        issues.append(
                            AuditIssue(
                                rule_code="BASE-09-02",
                                stage=STAGE,
                                group=GROUP_VOR_COMPLETENESS,
                                filename=vor_fn,
                                doc_type="ВОР",
                                smeta_num=vor_num,
                                position=pos,
                                check_name="Валидация идентификаторов файлов обоснований (<FileID>) в позициях ВОР",
                                description=(
                                    f"В позиции {pos} («{name[:70]}») ВОР ({vor_num}) ссылка на обоснование "
                                    f"не содержит идентификатор файла (<FileID>)."
                                ),
                                expected="Заполненный идентификатор <FileID>",
                                actual="FileID отсутствует",
                                severity="Ошибка",
                            )
                        )
                    elif (has_detailed_files and f_id not in valid_ids) or (not has_detailed_files and not f_name):
                        issues.append(
                            AuditIssue(
                                rule_code="BASE-09-02",
                                stage=STAGE,
                                group=GROUP_VOR_COMPLETENESS,
                                filename=vor_fn,
                                doc_type="ВОР",
                                smeta_num=vor_num,
                                position=pos,
                                check_name="Валидация идентификаторов файлов обоснований (<FileID>) в позициях ВОР",
                                description=(
                                    f"В позиции {pos} («{name[:70]}») ВОР ({vor_num}) указан несуществующий "
                                    f"идентификатор файла обоснования <FileID> = «{f_id}» (отсутствует в <Files>)."
                                ),
                                expected="Идентификатор файла из раздела <Files>",
                                actual=f"FileID = {f_id} не найден в <Files>",
                                severity="Ошибка",
                            )
                        )
            elif not linked_files:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-09-02",
                        stage=STAGE,
                        group=GROUP_VOR_COMPLETENESS,
                        filename=vor_fn,
                        doc_type="ВОР",
                        smeta_num=vor_num,
                        position=pos,
                        check_name="Валидация идентификаторов файлов обоснований (<FileID>) в позициях ВОР",
                        description=(
                            f"В позиции {pos} («{name[:70]}») ВОР ({vor_num}) отсутствуют корректные "
                            f"ссылки на файлы обоснования объемов работ (<Links>/<Link>/<FileID>)."
                        ),
                        expected="Ссылка с корректным идентификатором файла обоснования",
                        actual="Ссылки на файлы обоснования отсутствуют",
                        severity="Ошибка",
                    )
                )

    return issues

@register_rule(
    code="BASE-09-03",
    name="Контроль уникальности и сквозной нумерации позиций в файле ВОР",
    stage=STAGE,
    group=GROUP_VOR_COMPLETENESS,
)
def base_09_03_vor_items_numbering(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет наличие, уникальность и сквозную последовательность нумерации позиций ВОР."""
    issues: List[AuditIssue] = []

    for vor in package.get("ВОР", []):
        vor_fn = vor.get("filename", "")
        vor_num = vor.get("full_num") or vor.get("short_num") or vor_fn
        items = vor.get("items", [])
        if not items:
            continue

        expected_work_num = 1
        expected_global_num = 1
        seen_work_nums: Set[str] = set()

        for row_idx, item in enumerate(items, start=1):
            is_sub = bool(item.get("is_sub_resource"))
            raw_num = str(item.get("num") or "").strip()

            if not raw_num:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-09-03",
                        stage=STAGE,
                        group=GROUP_VOR_COMPLETENESS,
                        filename=vor_fn,
                        doc_type="ВОР",
                        smeta_num=vor_num,
                        position=f"Строка {row_idx}",
                        check_name="Контроль уникальности и сквозной нумерации позиций в файле ВОР",
                        description=f"В ВОР ({vor_num}) у позиции в строке {row_idx} не заполнен номер (<Num>).",
                        expected=str(expected_work_num) if not is_sub else "Номер ресурса",
                        actual="Пусто",
                        severity="Ошибка",
                    )
                )
                if not is_sub:
                    expected_work_num += 1
                expected_global_num += 1
                continue

            if is_sub:
                if raw_num.isdigit() and int(raw_num) == expected_global_num:
                    expected_global_num += 1
                continue

            if raw_num in seen_work_nums:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-09-03",
                        stage=STAGE,
                        group=GROUP_VOR_COMPLETENESS,
                        filename=vor_fn,
                        doc_type="ВОР",
                        smeta_num=vor_num,
                        position=raw_num,
                        check_name="Контроль уникальности и сквозной нумерации позиций в файле ВОР",
                        description=f"В ВОР ({vor_num}) обнаружен дублирующийся номер позиции «{raw_num}».",
                        expected="Уникальная сквозная нумерация позиций ВОР",
                        actual=f"Дубликат номера {raw_num}",
                        severity="Ошибка",
                    )
                )
            seen_work_nums.add(raw_num)

            if raw_num.isdigit():
                num_int = int(raw_num)
                if num_int not in (expected_work_num, expected_global_num):
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-09-03",
                            stage=STAGE,
                            group=GROUP_VOR_COMPLETENESS,
                            filename=vor_fn,
                            doc_type="ВОР",
                            smeta_num=vor_num,
                            position=raw_num,
                            check_name="Контроль уникальности и сквозной нумерации позиций в файле ВОР",
                            description=(
                                f"В ВОР ({vor_num}) нарушена сквозная нумерация позиций: "
                                f"ожидался номер {expected_work_num}, указан {num_int}."
                            ),
                            expected=str(expected_work_num),
                            actual=str(num_int),
                            severity="Замечание",
                        )
                    )
                expected_work_num = num_int + 1
                expected_global_num = num_int + 1
            else:
                expected_work_num += 1
                expected_global_num += 1

    return issues


