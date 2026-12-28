import re
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 1. Аудит нормативной базы и состава сметных позиций"
GROUP = "Контроль реквизитов документов, подписантов и привязки уточненных ресурсов"

# Актуальные версии XSD-схем Минстроя России (ФГИС ЦС)
ACTUAL_SCHEMA_VERSIONS = {
    "ЛСР": {"3.01", "3.02", "1.09", "1.10"},
    "ОСР": {"3.01", "3.02"},
    "ССРСС": {"3.01", "3.02"},
    "ВОР": {"3.01", "3.02"},
    "КА": {"3.01", "3.02", "4.01", "4.02"},
    "ПЗ СД": {"3.01", "3.02", "1.05"},
}
ACTUAL_XSD_VERSIONS = ACTUAL_SCHEMA_VERSIONS

# Префиксы корректирующих (применительных/уточняющих) расценок и коэффициентов
ADJUSTING_PREFIXES = ("ГЭСНМР", "ГЭСНР", "ФЕРМР", "ФЕРР", "КОРР", "ПРИМ")

# Сопоставление префикса расценки (ГЭСН/ФЕР) допустимым значениям WorkType в XML
NORM_PREFIX_TO_WORK_TYPE: Dict[str, Tuple[str, ...]] = {
    "ГЭСНМР": ("монтажные", "ремонтные"),
    "ФЕРМР": ("монтажные", "ремонтные"),
    "ГЭСНП": ("пусконаладочные", "пнр", "прочее"),
    "ФЕРП": ("пусконаладочные", "пнр", "прочее"),
    "ГЭСНМ": ("монтажные",),
    "ФЕРМ": ("монтажные",),
    "ГЭСНР": ("ремонтные", "строительные"),
    "ФЕРР": ("ремонтные", "строительные"),
    "ГЭСН": ("строительные",),
    "ФЕР": ("строительные",),
}

# Сопоставление тега/префикса ресурса допустимым значениям WorkType в XML

RES_TYPE_TO_WORK_TYPE: Dict[str, Tuple[str, ...]] = {
    "Transport": ("перевозка", "строительные", "монтажные", "ремонтные"),
    "Equipment": ("оборудование",),
    "Material": ("строительные", "монтажные", "ремонтные", "пусконаладочные", "прочие"),
    "Machine": ("строительные", "монтажные", "ремонтные", "пусконаладочные", "прочие"),
}

KSR_GROUP_RE = re.compile(r"^(\d{2}\.\d+\.\d{2}\.\d{2})")
DATE_ISO_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
DATE_RU_RE = re.compile(r"^(\d{2})\.(\d{2})\.(\d{4})$")


def _norm_text(s: Optional[str]) -> str:
    return re.sub(r"\s+", " ", str(s or "").lower().replace("\xa0", " ").replace("ё", "е")).strip()


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _parse_date(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    s = str(raw).strip()
    m_iso = DATE_ISO_RE.match(s)
    if m_iso:
        try:
            return datetime(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            return None
    m_ru = DATE_RU_RE.match(s)
    if m_ru:
        try:
            return datetime(int(m_ru.group(3)), int(m_ru.group(2)), int(m_ru.group(1)))
        except ValueError:
            return None
    return None


def _extract_ksr_group(code: str) -> str:
    c = re.sub(r"^(?:ТЦ|КА|ФСБЦ|ФССЦ|ТССЦ|ФСЭМ|ТСЭМ)[_\-\s:]+", "", code.strip(), flags=re.IGNORECASE)
    m = KSR_GROUP_RE.match(c)
    return m.group(1) if m else ""


@register_rule(
    code="BASE-08-01",
    name="Соответствие версии XSD-схемы действующим требованиям Минстроя РФ",
    stage=STAGE,
    group=GROUP,
)
def base_08_01_xsd_schema_actuality(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for doc in package.get("documents", []):
        doc_type = str(doc.get("doc_type") or "").strip()
        fn = doc.get("filename", "")
        doc_num = doc.get("full_num") or doc.get("short_num") or fn
        schema_ver = str(doc.get("schema_version") or "").strip()

        allowed = ACTUAL_XSD_VERSIONS.get(doc_type)
        if not allowed:
            continue

        if not schema_ver:
            issues.append(
                AuditIssue(
                    rule_code="BASE-08-01",
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type=doc_type,
                    smeta_num=doc_num,
                    position="Заголовок файла",
                    check_name="Соответствие версии XSD-схемы действующим требованиям Минстроя РФ",
                    description=(
                        f"В XML-файле {doc_type} ({doc_num}) не указана версия XSD-схемы "
                        f"в блоке <Meta>/<File>/<SchemaVersion>."
                    ),
                    expected=f"Актуальная версия XSD ({', '.join(allowed)})",
                    actual="Версия XSD не указана",
                    severity="Ошибка",
                )
            )
        elif not any(schema_ver == v or schema_ver.startswith(v) for v in allowed):
            issues.append(
                AuditIssue(
                    rule_code="BASE-08-01",
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type=doc_type,
                    smeta_num=doc_num,
                    position="Заголовок файла",
                    check_name="Соответствие версии XSD-схемы действующим требованиям Минстроя РФ",
                    description=(
                        f"В XML-файле {doc_type} ({doc_num}) использована неактуальная версия XSD-схемы «{schema_ver}»."
                    ),
                    expected=f"Актуальная версия XSD ({', '.join(allowed)})",
                    actual=schema_ver,
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(
    code="BASE-08-02",
    name="Указание вида объекта строительства в параметрах ПЗ СД",
    stage=STAGE,
    group=GROUP,
)
def base_08_02_construction_object_type(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    # По XSD-схемам Минстроя вид/назначение объекта строительства передается только в ПЗ СД
    # (в схемах ОСР и ССРСС данное поле отсутствует)
    for doc_type in ("ПЗ СД", "ПЗ сметная"):
        for doc in package.get(doc_type, []):
            fn = doc.get("filename", "")
            doc_num = doc.get("full_num") or doc.get("short_num") or fn
            obj_type = str(doc.get("object_type") or doc.get("construction_type") or "").strip()

            if not obj_type:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-08-02",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type=doc_type,
                        smeta_num=doc_num,
                        position="Общие сведения",
                        check_name="Указание вида объекта строительства в параметрах ПЗ СД",
                        description=(
                            f"В документе {doc_type} ({doc_num}) не заполнен вид объекта строительства "
                            f"(производственного / непроизводственного назначения, линейный объект)."
                        ),
                        expected="Заполненный вид объекта строительства",
                        actual="Параметр не заполнен",
                        severity="Ошибка",
                    )
                )
    return issues




@register_rule(
    code="BASE-08-03",
    name="Заполнение кода субъекта РФ и ценовой зоны в конъюнктурном анализе",
    stage=STAGE,
    group=GROUP,
)
def base_08_03_ka_region_and_price_zone(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for ka in package.get("КА", []):
        fn = ka.get("filename", "")
        ka_num = ka.get("full_num") or fn
        region_code = str(ka.get("region_code") or "").strip()
        price_zone = str(ka.get("price_zone") or "").strip()

        if not region_code:
            issues.append(
                AuditIssue(
                    rule_code="BASE-08-03",
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="КА",
                    smeta_num=ka_num,
                    position="Параметры КА",
                    check_name="Заполнение кода субъекта РФ и ценовой зоны в конъюнктурном анализе",
                    description=(
                        f"В конъюнктурном анализе ({ka_num}) не заполнен код субъекта РФ "
                        f"(<Region>/<RegionCode>) или ценовая зона."
                    ),
                    expected="Заполненный код субъекта РФ (и ценовая зона при наличии)",
                    actual=f"Код субъекта: '{region_code}', ценовая зона: '{price_zone}'",
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(
    code="BASE-08-04",
    name="Заполнение кода субъекта РФ и ценовой зоны в локальной смете",
    stage=STAGE,
    group=GROUP,
)
def base_08_04_lsr_region_and_price_zone(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn
        region_code = str(lsr.get("region_code") or "").strip()
        price_zone = str(lsr.get("price_zone") or "").strip()

        if not region_code:
            issues.append(
                AuditIssue(
                    rule_code="BASE-08-04",
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position="Параметры ЛСР",
                    check_name="Заполнение кода субъекта РФ и ценовой зоны в локальной смете",
                    description=(
                        f"В локальном сметном расчете ({lsr_num}) не заполнен код субъекта РФ "
                        f"(<Region>/<RegionCode>) и/или ценовая зона."
                    ),
                    expected="Заполненный код субъекта РФ (и ценовая зона при наличии)",
                    actual=f"Код субъекта: '{region_code}', ценовая зона: '{price_zone}'",
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(
    code="BASE-08-05",
    name="Контроль наличия базовой расценки при применении корректирующей строки",
    stage=STAGE,
    group=GROUP,
)
def base_08_05_base_norm_for_adjusting(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn
        items = lsr.get("items", [])

        for idx, item in enumerate(items):
            if not item.get("is_work", True):
                continue

            code = str(item.get("code") or "").strip().upper()
            name_low = _norm_text(item.get("name"))
            qty = _flt(item.get("qty"))

            # Признак корректирующей позиции: отрицательный объем при применительной расценке,
            # явный флаг is_adjusting или маркер в наименовании ("исключение из...", "корректировка к...")
            is_adj = (
                bool(item.get("is_adjusting"))
                or (qty < 0 and any(code.startswith(p) for p in ADJUSTING_PREFIXES))
                or name_low.startswith(("исключить ", "исключение ", "корректировка ", "доплата к "))
            )
            if not is_adj:
                continue

            has_main_above = any(
                prev.get("is_work", True) and _flt(prev.get("qty")) > 0
                for prev in items[:idx]
            )
            if not has_main_above:
                pos = str(item.get("num", ""))
                issues.append(
                    AuditIssue(
                        rule_code="BASE-08-05",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Контроль наличия базовой расценки при применении корректирующей строки",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) применена корректирующая/исключающая "
                            f"расценка, но перед ней отсутствует основная базовая расценка."
                        ),
                        expected="Наличие основной расценки перед корректирующей позицией",
                        actual=f"Корректирующая позиция {pos} ({code}) без основной",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="BASE-08-06",
    name="Указание отраслевой принадлежности для позиций оборудования (БИМ)",
    stage=STAGE,
    group=GROUP,
)
def base_08_06_equipment_industry_branch(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        if str(lsr.get("method") or "").upper() == "РИМ":
            continue

        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn
        lsr_industry = str(lsr.get("industry") or lsr.get("branch") or "").strip()
        if lsr_industry:
            continue

        has_equip = any(
            item.get("res_type") == "Equipment"
            or str(item.get("summary_type") or "").strip() == "Оборудование"
            or str(item.get("work_type") or "").strip() == "Оборудование"
            for item in lsr.get("items", [])
        )
        if has_equip:
            issues.append(
                AuditIssue(
                    rule_code="BASE-08-06",
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position="Заголовок ЛСР",
                    check_name="Указание отраслевой принадлежности для позиций оборудования (БИМ)",
                    description=(
                        f"В параметрах ЛСР ({lsr_num}), составленной базисно-индексным методом (БИМ) "
                        f"и содержащей позиции оборудования, не заполнена отрасль народного хозяйства (<Estimate>/<Industry>)."
                    ),
                    expected="Указание отрасли народного хозяйства в параметрах сметы БИМ",
                    actual="Отрасль не указана",
                    severity="Замечание",
                )
            )
    return issues


@register_rule(
    code="BASE-08-07",
    name="Привязка уточняющих ресурсов к неучтенному ресурсу расценки (IDResourceLink)",
    stage=STAGE,
    group=GROUP,
)
def base_08_07_refined_resources_links(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue

            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()
            resources = item.get("resources") or []

            unacc_ids = {
                str(r.get("id_resource") or "").strip()
                for r in resources
                if r.get("is_unaccounted")
                and not r.get("is_refined_override")
                and str(r.get("id_resource") or "").strip()
            }

            for res in resources:
                if not res.get("is_refined_override"):
                    continue

                # По XSD БИМ 3.01 и РИМ 3.01 в <Cost><Resources> бывают только материалы/оборудование,
                # поэтому для Machine (в т.ч. доплата ОТМ в БИМ) и Transport ссылка IDResourceLink не требуется
                if str(res.get("res_type") or "") not in ("Material", "Equipment"):
                    continue

                r_code = str(res.get("code") or "").strip()
                r_code_u = r_code.upper()
                # В РИМ 3.01 вспомогательные материалы по п. 75 (421/пр_2020_п.75_пп.а/б)
                # и ресурсы КА (ТЦ_) не требуют обязательного IDResourceLink на слот расценки
                if not r_code or r_code_u.startswith(("ТЦ_", "КА_", "421/ПР")):
                    continue

                link_id = str(res.get("id_resource_link") or "").strip()
                if not link_id:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-08-07",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Привязка уточняющих ресурсов к неучтенному ресурсу расценки (IDResourceLink)",
                            description=(
                                f"Для уточненного ресурса «{r_code}» в позиции {pos} ({code}) ЛСР ({lsr_num}) "
                                f"не указана ссылка на неучтенный ресурс норматива (<LinkResource>/<IDResourceLink>)."
                            ),
                            expected="Заполненный идентификатор <IDResourceLink>",
                            actual="Ссылка на неучтенный ресурс отсутствует",
                            severity="Замечание",
                        )
                    )
                elif unacc_ids and link_id not in unacc_ids:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-08-07",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Привязка уточняющих ресурсов к неучтенному ресурсу расценки (IDResourceLink)",
                            description=(
                                f"Уточненный ресурс «{r_code}» в позиции {pos} ({code}) ЛСР ({lsr_num}) "
                                f"ссылается на несуществующий IDResource={link_id} в составе расценки."
                            ),
                            expected=f"Один из IDResource расценки: {', '.join(sorted(unacc_ids))}",
                            actual=f"IDResourceLink = {link_id}",
                            severity="Ошибка",
                        )
                    )
    return issues


@register_rule(
    code="BASE-08-08",
    name="Контроль закрытия неучтенных ресурсов открытой расценки уточняющими позициями",
    stage=STAGE,
    group=GROUP,
)
def base_08_08_open_position_links(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn
        items = lsr.get("items", [])
        item_nums = {str(it.get("num") or "").strip() for it in items if str(it.get("num") or "").strip()}

        global_linked_ids = {
            str(it.get("id_resource_link") or "").strip()
            for it in items
            if not it.get("is_work", True) and str(it.get("id_resource_link") or "").strip()
        }

        for item in items:
            if not item.get("is_work", True):
                continue

            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()
            resources = item.get("resources") or []

            local_linked_ids = {
                str(r.get("id_resource_link") or "").strip()
                for r in resources
                if r.get("is_refined_override") and str(r.get("id_resource_link") or "").strip()
            }
            all_linked_ids = global_linked_ids | local_linked_ids

            for res in resources:
                if res.get("is_refined_override") or not res.get("is_unaccounted"):
                    continue
                r_code = str(res.get("code") or "").strip()
                if not r_code or r_code in ("999-9899", "999-9900"):
                    continue

                raw_qty = str(
                    res.get("qty_per_unit") if res.get("qty_per_unit") is not None else res.get("norm_qty") or ""
                ).strip().upper()
                is_zero_or_project = not raw_qty or raw_qty == "П" or _flt(raw_qty) <= 0.0

                id_res = str(res.get("id_resource") or "").strip()
                linked_pos = str(res.get("linked_item_num") or res.get("link_num") or "").strip()

                if id_res:
                    if id_res not in all_linked_ids:
                        issues.append(
                            AuditIssue(
                                rule_code="BASE-08-08",
                                stage=STAGE,
                                group=GROUP,
                                filename=fn,
                                doc_type="ЛСР",
                                smeta_num=lsr_num,
                                position=pos,
                                check_name="Контроль закрытия неучтенных ресурсов открытой расценки уточняющими позициями",
                                description=(
                                    f"Не оформлена ссылка на \"открытую\" позицию норматива ({r_code}) "
                                    f"в уточненных ресурсах в позиции ({pos})."
                                ),
                                expected="Привязка уточняющего ресурса по IDResourceLink",
                                actual="Ссылка на позицию ресурса отсутствует",
                                severity="Уведомление" if is_zero_or_project else "Замечание",
                            )
                        )
                elif linked_pos and item_nums and linked_pos not in item_nums:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-08-08",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Контроль закрытия неучтенных ресурсов открытой расценки уточняющими позициями",
                            description=(
                                f"Неучтенный ресурс «{r_code}» в позиции {pos} ({code}) ЛСР ({lsr_num}) "
                                f"ссылается на несуществующую позицию № {linked_pos}."
                            ),
                            expected="Ссылка на существующую позицию ЛСР",
                            actual=f"Ссылка на поз. {linked_pos} (не найдена)",
                            severity="Ошибка",
                        )
                    )

    return issues


@register_rule(
    code="BASE-08-09",
    name="Указание отчетного периода (уровня текущих цен) в КАЦ",
    stage=STAGE,
    group=GROUP,
)
def base_08_09_ka_current_price_level(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for ka in package.get("КА", []):
        fn = ka.get("filename", "")
        ka_num = ka.get("full_num") or fn
        price_date = str(ka.get("price_date") or ka.get("date") or "").strip()

        has_any_offer_date = any(
            bool(str(off.get("offer_date") or "").strip())
            for it in ka.get("items", [])
            for off in (it.get("offers") or [])
        )
        if not price_date and not has_any_offer_date:
            issues.append(
                AuditIssue(
                    rule_code="BASE-08-09",
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="КА",
                    smeta_num=ka_num,
                    position="Параметры КА",
                    check_name="Указание отчетного периода (уровня текущих цен) в КАЦ",
                    description=(
                        f"В конъюнктурном анализе ({ka_num}) не указан текущий уровень цен "
                        f"(дата уровня цен / даты коммерческих предложений)."
                    ),
                    expected="Заполненный текущий уровень цен КА",
                    actual="Текущий уровень цен не указан",
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(
    code="BASE-08-10",
    name="Указание отчетного периода (уровня текущих цен) в ЛСР",
    stage=STAGE,
    group=GROUP,
)
def base_08_10_lsr_current_price_level(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn
        cur_level = str(lsr.get("current_price_level") or lsr.get("price_level_date") or "").strip()
        costs = lsr.get("costs") or {}
        total_cur = _flt(costs.get("total_rub") or lsr.get("total_rub"))

        if not cur_level and total_cur == 0.0:
            issues.append(
                AuditIssue(
                    rule_code="BASE-08-10",
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position="Параметры ЛСР",
                    check_name="Указание отчетного периода (уровня текущих цен) в ЛСР",
                    description=(
                        f"В локальном сметном расчете ({lsr_num}) не заполнен текущий уровень цен "
                        f"(<PriceLevelCur> / квартал / дата цен) и отсутствуют итоги в текущих ценах."
                    ),
                    expected="Заполненный текущий уровень цен ЛСР",
                    actual="Текущий уровень цен не указан",
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(
    code="BASE-08-11",
    name="Контроль заполнения блока ответственных лиц (подписантов) документа",
    stage=STAGE,
    group=GROUP,
)
def base_08_11_signatories_fio(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for doc_type in ("ЛСР", "ОСР", "ССРСС", "КА", "ВОР"):
        for doc in package.get(doc_type, []):
            fn = doc.get("filename", "")
            doc_num = doc.get("full_num") or doc.get("short_num") or fn
            signatories = doc.get("signatories") or []

            filled_names = [
                str(s.get("fio") or s.get("name") or "").strip()
                for s in signatories
                if isinstance(s, dict) and str(s.get("fio") or s.get("name") or "").strip()
            ]
            if not filled_names:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-08-11",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type=doc_type,
                        smeta_num=doc_num,
                        position="Подписи",
                        check_name="Контроль заполнения блока ответственных лиц (подписантов) документа",
                        description=(
                            f"В документе {doc_type} ({doc_num}) не заполнены ФИО подписантов "
                            f"(составил / проверил / утвердил)."
                        ),
                        expected="Заполненные ФИО ответственных подписантов",
                        actual="ФИО подписантов отсутствуют",
                        severity="Ошибка",
                    )
                )
    return issues

@register_rule(
    code="BASE-08-12",
    name="Контроль сквозной последовательности нумерации позиций в ЛСР",
    stage=STAGE,
    group=GROUP,
)
def base_08_12_lsr_items_numbering(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = list()
    for lsr in package.get("ЛСР", list()):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn
        items = lsr.get("items", list())
        if not items:
            continue

        meta_low = f"{fn} {lsr_num} {lsr.get('name', '')}".lower()
        is_exclude_lsr = bool(
            lsr.get("change_kind") == "exclude"
            or re.search(r"(?:^|[\s(._-])искл(?:[\s)._-]|$)", meta_low)
            or "исключ" in meta_low
        )

        expected_num = 1
        seen_nums = set()
        for item in items:
            raw_num = str(item.get("num") or "").strip()
            if not raw_num:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-08-12",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=f"Строка {expected_num}",
                        check_name="Контроль сквозной последовательности нумерации позиций в ЛСР",
                        description=f"В ЛСР ({lsr_num}) у позиции № {expected_num} не заполнен порядковый номер (<Num>).",
                        expected=str(expected_num),
                        actual="Пусто",
                        severity="Ошибка",
                    )
                )
                expected_num += 1
                continue

            if raw_num in seen_nums:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-08-12",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=raw_num,
                        check_name="Контроль сквозной последовательности нумерации позиций в ЛСР",
                        description=f"В ЛСР ({lsr_num}) обнаружен дублирующийся номер позиции «{raw_num}».",
                        expected="Уникальная сквозная нумерация позиций",
                        actual=f"Дубликат номера {raw_num}",
                        severity="Ошибка",
                    )
                )
            seen_nums.add(raw_num)

            if raw_num.isdigit():
                num_int = int(raw_num)
                if not is_exclude_lsr and num_int != expected_num:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-08-12",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=raw_num,
                            check_name="Контроль сквозной последовательности нумерации позиций в ЛСР",
                            description=(
                                f"В ЛСР ({lsr_num}) нарушена сквозная нумерация позиций: "
                                f"ожидался номер {expected_num}, указан {num_int}."
                            ),
                            expected=str(expected_num),
                            actual=str(num_int),
                            severity="Замечание",
                        )
                    )
                expected_num = num_int + 1
            else:
                expected_num += 1
    return issues


@register_rule(
    code="BASE-08-13",
    name="Соответствие вида работ позиции характеру единичной расценки",
    stage=STAGE,
    group=GROUP,
)
def base_08_13_item_and_norm_work_type(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if not item.get("is_work", True):
                continue

            work_type = _norm_text(item.get("work_type"))
            if not work_type:
                continue

            code_u = str(item.get("code") or "").strip().upper()
            matched_prefix = next((p for p in NORM_PREFIX_TO_WORK_TYPE if code_u.startswith(p)), None)
            if not matched_prefix:
                continue

            allowed_types = NORM_PREFIX_TO_WORK_TYPE[matched_prefix]
            if not any(wt in work_type for wt in allowed_types):
                pos = str(item.get("num", ""))
                issues.append(
                    AuditIssue(
                        rule_code="BASE-08-13",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Соответствие вида работ позиции характеру единичной расценки",
                        description=(
                            f"В позиции {pos} ({item.get('code')}) ЛСР ({lsr_num}) вид работ позиции "
                            f"«{item.get('work_type')}» не соответствует типу сметного норматива ({matched_prefix})."
                        ),
                        expected=f"Вид работ: {' / '.join(allowed_types)}",
                        actual=str(item.get("work_type")),
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="BASE-08-14",
    name="Соответствие вида работ позиции типу ресурсной строки",
    stage=STAGE,
    group=GROUP,
)
def base_08_14_item_and_resource_work_type(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            if item.get("is_work", True):
                continue

            work_type = _norm_text(item.get("work_type"))
            res_type = str(item.get("res_type") or "").strip()
            if not work_type or res_type not in RES_TYPE_TO_WORK_TYPE:
                continue

            allowed_types = RES_TYPE_TO_WORK_TYPE[res_type]
            if not any(wt in work_type for wt in allowed_types):
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="BASE-08-14",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Соответствие вида работ позиции типу ресурсной строки",
                        description=(
                            f"В ресурсной позиции {pos} ({code}, тип {res_type}) ЛСР ({lsr_num}) "
                            f"вид работ позиции «{item.get('work_type')}» не соответствует типу ресурса."
                        ),
                        expected=f"Вид работ: {' / '.join(allowed_types)}",
                        actual=str(item.get("work_type")),
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="BASE-08-15",
    name="Актуальность даты составления сметы относительно даты акта приема-передачи",
    stage=STAGE,
    group=GROUP,
)
def base_08_15_acceptance_act_date_period(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    В XML сметы дата акта приёма-передачи ПД/СД отсутствует и передаётся опционально из карточки проверки:
    ctx['acceptance_act_date'] (строка YYYY-MM-DD или DD.MM.YYYY).
    Если дата не передана в ctx — проверка пропускается без ложных срабатываний.
    """
    raw_act_date = (ctx or {}).get("acceptance_act_date")
    act_dt = _parse_date(raw_act_date)
    if act_dt is None:
        return []

    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn
        smeta_dt = _parse_date(lsr.get("date"))

        if smeta_dt and smeta_dt > act_dt:
            issues.append(
                AuditIssue(
                    rule_code="BASE-08-15",
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position="Параметры ЛСР",
                    check_name="Актуальность даты составления сметы относительно даты акта приема-передачи",
                    description=(
                        f"Дата составления ЛСР ({smeta_dt.strftime('%d.%m.%Y')}) позже даты акта "
                        f"приёма-передачи ПД/СД ({act_dt.strftime('%d.%m.%Y')})."
                    ),
                    expected=f"Период цен/СНБ не позднее {act_dt.strftime('%d.%m.%Y')}",
                    actual=smeta_dt.strftime("%d.%m.%Y"),
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(
    code="BASE-08-16",
    name="Сверка первых 4 групп кода КСР у уточняющего и неучтенного ресурсов",
    stage=STAGE,
    group=GROUP,
)
def base_08_16_refined_and_unaccounted_group_code(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn
        items = lsr.get("items", [])
        items_by_num = {str(it.get("num") or "").strip(): it for it in items if str(it.get("num") or "").strip()}

        for item in items:
            if not item.get("is_work", True):
                continue
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()
            resources = item.get("resources") or []

            # Карта неучтённых ресурсов расценки по IDResource (<Cost>/<Resources>)
            unacc_by_id: Dict[str, dict] = {
                str(r.get("id_resource") or "").strip(): r
                for r in resources
                if r.get("is_unaccounted")
                and not r.get("is_refined_override")
                and str(r.get("id_resource") or "").strip()
            }

            # 1. Проверка внутрипозиционных уточняющих ресурсов (<Item>/<Resources> -> IDResourceLink)
            for res in resources:
                if not res.get("is_refined_override"):
                    continue
                link_id = str(res.get("id_resource_link") or "").strip()
                if not link_id or link_id not in unacc_by_id:
                    continue

                unacc_res = unacc_by_id[link_id]
                unacc_group = _extract_ksr_group(str(unacc_res.get("code") or ""))
                refined_code = str(res.get("code") or "").strip()
                refined_group = _extract_ksr_group(refined_code)

                if unacc_group and refined_group and refined_group != unacc_group:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-08-16",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Сверка первых 4 групп кода КСР у уточняющего и неучтенного ресурсов",
                            description=(
                                f"В позиции {pos} ({code}) ЛСР ({lsr_num}) код группы КСР неучтенного ресурса "
                                f"«{unacc_group}» не совпадает с кодом группы КСР уточняющего ресурса "
                                f"«{refined_group}» ({refined_code})."
                            ),
                            expected=f"Группа КСР {unacc_group}",
                            actual=f"Группа КСР {refined_group} ({refined_code})",
                            severity="Ошибка",
                        )
                    )

            # 2. Проверка связки по номеру отдельной позиции (linked_item_num)
            for res in resources:
                if res.get("is_refined_override") or not res.get("is_unaccounted"):
                    continue
                r_code = str(res.get("code") or "").strip()
                unacc_group = _extract_ksr_group(r_code)
                linked_num = str(res.get("linked_item_num") or res.get("link_num") or "").strip()
                if not unacc_group or not linked_num or linked_num not in items_by_num:
                    continue

                refined_item = items_by_num[linked_num]
                refined_code = str(refined_item.get("code") or "").strip()
                refined_group = _extract_ksr_group(refined_code)

                if refined_group and refined_group != unacc_group:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-08-16",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Сверка первых 4 групп кода КСР у уточняющего и неучтенного ресурсов",
                            description=(
                                f"В позиции {pos} ({code}) ЛСР ({lsr_num}) код группы КСР неучтенного ресурса "
                                f"«{unacc_group}» не совпадает с кодом группы КСР уточняющего ресурса "
                                f"«{refined_group}» в позиции № {linked_num} ({refined_code})."
                            ),
                            expected=f"Группа КСР {unacc_group}",
                            actual=f"Группа КСР {refined_group} (поз. {linked_num})",
                            severity="Ошибка",
                        )
                    )
    return issues

@register_rule(
    code="BASE-08-17",
    name="Единообразие климатического признака территории (РКС / МПРКС) в пакете",
    stage=STAGE,
    group=GROUP,
)
def base_08_17_territory_flag_project_vs_lsr(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    pz_docs = package.get("ПЗ СД") or []
    project_territory = ""
    for pz in pz_docs:
        t = str(pz.get("territory_type") or pz.get("territory_flag") or "").strip()
        if t:
            project_territory = t
            break

    if not project_territory:
        project_territory = str((ctx or {}).get("project_territory") or "").strip()

    if not project_territory:
        return []

    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn
        lsr_territory = str(lsr.get("territory_type") or lsr.get("territory_flag") or "").strip()

        if lsr_territory and _norm_text(lsr_territory) != _norm_text(project_territory):
            issues.append(
                AuditIssue(
                    rule_code="BASE-08-17",
                    stage=STAGE,
                    group=GROUP,
                    filename=fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position="Параметры ЛСР",
                    check_name="Единообразие климатического признака территории (РКС / МПРКС) в пакете",
                    description=(
                        f"Признак территории в ЛСР ({lsr_num}) «{lsr_territory}» не соответствует "
                        f"признаку территории в пояснительной записке / проекте «{project_territory}»."
                    ),
                    expected=project_territory,
                    actual=lsr_territory,
                    severity="Ошибка",
                )
            )
    return issues
