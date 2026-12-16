import re
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Сверка с Базой"
GROUP = "Проверка заполненности параметров сметных документов"

# Актуальные версии XSD-схем Минстроя России (ФГИС ЦС)
ACTUAL_XSD_VERSIONS: Dict[str, Tuple[str, ...]] = {
    "ЛСР": ("1.01", "1.10", "3.01", "3.02"),
    "ОСР": ("1.01", "3.01", "3.02"),
    "ССРСС": ("1.01", "3.01", "3.02"),
    "КА": ("1.01", "3.01", "3.02"),
    "ВОР": ("1.01", "3.01", "3.02"),
    "ПЗ СД": ("1.01", "1.03", "1.04", "1.05"),
}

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
    "Transport": ("перевозка",),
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
    name="Проверка актуальности используемой схемы XSD",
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
                    check_name="Проверка актуальности используемой схемы XSD",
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
                    check_name="Проверка актуальности используемой схемы XSD",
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
    name="Проверка наличия вида объекта строительства",
    stage=STAGE,
    group=GROUP,
)
def base_08_02_construction_object_type(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for doc_type in ("ОСР", "ССРСС", "ПЗ СД"):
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
                        check_name="Проверка наличия вида объекта строительства",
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
    name="Проверка наличия кода субъекта, ценовой зоны в параметрах КА",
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
                    check_name="Проверка наличия кода субъекта, ценовой зоны в параметрах КА",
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
    name="Проверка наличия кода субъекта, ценовой зоны в параметрах ЛСР",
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
                    check_name="Проверка наличия кода субъекта, ценовой зоны в параметрах ЛСР",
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
    name="Проверка наличия основной расценки, при наличии корректирующей",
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
                        check_name="Проверка наличия основной расценки, при наличии корректирующей",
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
    name="Проверка наличия отрасли народного хозяйства для оборудования",
    stage=STAGE,
    group=GROUP,
)
def base_08_06_equipment_industry_branch(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            is_equip = (
                item.get("res_type") == "Equipment"
                or str(item.get("summary_type") or "").strip() == "Оборудование"
                or str(item.get("work_type") or "").strip() == "Оборудование"
            )
            if not is_equip:
                continue

            industry = str(item.get("industry") or item.get("branch") or "").strip()
            if not industry:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="BASE-08-06",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка наличия отрасли народного хозяйства для оборудования",
                        description=(
                            f"Для позиции оборудования {pos} ({code}) в ЛСР ({lsr_num}) не заполнена "
                            f"отрасль народного хозяйства (необходима для корректной индексации оборудования)."
                        ),
                        expected="Указание отрасли народного хозяйства для оборудования",
                        actual="Отрасль не указана",
                        severity="Замечание",
                    )
                )
    return issues


@register_rule(
    code="BASE-08-07",
    name="Проверка наличия ссылок для уточненных ресурсов в ЛСР",
    stage=STAGE,
    group=GROUP,
)
def base_08_07_refined_resources_links(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items", []):
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()

            if item.get("has_unlinked_refined"):
                issues.append(
                    AuditIssue(
                        rule_code="BASE-08-07",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка наличия ссылок для уточненных ресурсов в ЛСР",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) для уточненного ресурса по конъюнктурному "
                            f"анализу (ТЦ_) отсутствует ссылка на позицию КА (<LinkResource>)."
                        ),
                        expected="Наличие ссылки <LinkResource> на файл и позицию КА",
                        actual="Ссылка <LinkResource> отсутствует",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="BASE-08-08",
    name="Проверка наличия ссылок на открытую позицию норматива ЛСР",
    stage=STAGE,
    group=GROUP,
)

@register_rule(
    code="BASE-08-08",
    name="Проверка наличия ссылок на открытую позицию норматива ЛСР",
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

        # Собираем все IDResourceLink со всех отдельных ресурсных позиций сметы
        global_linked_ids = {
            str(it.get("id_resource_link") or "").strip()
            for it in items
            if not it.get("is_work", True) and str(it.get("id_resource_link") or "").strip()
        }

        for idx, item in enumerate(items):
            if not item.get("is_work", True):
                continue

            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()
            resources = item.get("resources") or []

            # Уточняющие материалы внутри <Item><Resources> (схема 3.01)
            local_refined = [r for r in resources if r.get("is_refined_override")]
            local_linked_ids = {
                str(r.get("id_resource_link") or "").strip()
                for r in local_refined
                if str(r.get("id_resource_link") or "").strip()
            }
            all_linked_ids = global_linked_ids | local_linked_ids

            # Проверяем только неучтенные ресурсы из <Cost><Resources>
            for res in resources:
                if res.get("is_refined_override") or not res.get("is_unaccounted"):
                    continue

                r_code = str(res.get("code") or "").strip()
                r_qty = _flt(res.get("qty_per_unit") or res.get("norm_qty"))
                if r_qty == 0.0:
                    continue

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
                                check_name="Проверка наличия ссылок на открытую позицию норматива ЛСР",
                                description=(
                                    f"Для неучтенного ресурса «{r_code}» (ID={id_res}) в открытой расценке {pos} ({code}) "
                                    f"ЛСР ({lsr_num}) отсутствует привязка уточняющего ресурса (<IDResourceLink>)."
                                ),
                                expected="Привязка уточняющего ресурса по IDResourceLink",
                                actual="Ссылка на позицию ресурса отсутствует",
                                severity="Уведомление",
                            )
                        )
                elif linked_pos:
                    if item_nums and linked_pos not in item_nums:
                        issues.append(
                            AuditIssue(
                                rule_code="BASE-08-08",
                                stage=STAGE,
                                group=GROUP,
                                filename=fn,
                                doc_type="ЛСР",
                                smeta_num=lsr_num,
                                position=pos,
                                check_name="Проверка наличия ссылок на открытую позицию норматива ЛСР",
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
    name="Проверка наличия текущего уровня цен КА",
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
                    check_name="Проверка наличия текущего уровня цен КА",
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
    name="Проверка наличия текущего уровня цен ЛСР",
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
                    check_name="Проверка наличия текущего уровня цен ЛСР",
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
    name="Проверка наличия ФИО подписантов",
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
                        check_name="Проверка наличия ФИО подписантов",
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
    name="Проверка нумерации позиций ЛСР",
    stage=STAGE,
    group=GROUP,
)
def base_08_12_lsr_items_numbering(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn
        items = lsr.get("items", [])
        if not items:
            continue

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
                        check_name="Проверка нумерации позиций ЛСР",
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
                        check_name="Проверка нумерации позиций ЛСР",
                        description=f"В ЛСР ({lsr_num}) обнаружен дублирующийся номер позиции «{raw_num}».",
                        expected="Уникальная сквозная нумерация позиций",
                        actual=f"Дубликат номера {raw_num}",
                        severity="Ошибка",
                    )
                )
            seen_nums.add(raw_num)

            if raw_num.isdigit():
                num_int = int(raw_num)
                if num_int != expected_num:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-08-12",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=raw_num,
                            check_name="Проверка нумерации позиций ЛСР",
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
    name="Проверка соответствия вида работ позиции и расценки позиции",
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
                        check_name="Проверка соответствия вида работ позиции и расценки позиции",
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
    name="Проверка соответствия вида работ позиции и ресурса позиции",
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
                        check_name="Проверка соответствия вида работ позиции и ресурса позиции",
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
    name="Проверка соответствия дата акта приёма-передачи периоду действия выбранной СНБ / цен",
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
                    check_name="Проверка соответствия дата акта приёма-передачи периоду действия выбранной СНБ / цен",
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
    name="Проверка соответствия кода группы уточняющего и неучтенного ресурса",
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

            for res in item.get("resources") or []:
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
                            check_name="Проверка соответствия кода группы уточняющего и неучтенного ресурса",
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
    name="Проверка соответствия параметра признак территории в проекте и в ЛСР",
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
                    check_name="Проверка соответствия параметра признак территории в проекте и в ЛСР",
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
