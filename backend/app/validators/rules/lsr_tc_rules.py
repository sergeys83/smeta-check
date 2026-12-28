import re
from typing import Dict, List, Optional
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 4. Аудит конъюнктурного анализа (КАЦ) и позиций «ТЦ_»"
GROUP_FORMAT = "Проверка формирования шифров и атрибутов позиций ТЦ_ в ЛСР"
GROUP_SYNC = "Проверка соответствия параметров позиций ТЦ_ в ЛСР и КАЦ"

# Формат п. 23 Методики № 421/пр (включая франко 01-1) и шифры по ФСБЦ из SectionFSBC КА
TC_CODE_PATTERN = re.compile(
    r"^ТЦ_(?:"
    r"(?:(?P<ksr>\d{2}\.\d+\.\d{2}\.\d{2}(?:-\d{4})?)|\d{3})_"
    r"(?P<region>\d{2})_"
    r"(?P<inn>\d{10}|\d{12})_"
    r"(?P<date>\d{2}\.\d{2}\.\d{4})_"
    r"(?P<status>01-1|0[12])_"
    r"(?P<pos>\d+(?:[\.\-]\d+)*)"
    r"|(?P<srv_region>\d{2})_(?P<srv_inn>\d{10}|\d{12})_(?P<srv_date>\d{2}\.\d{2}\.\d{4})_(?P<srv_pos>\d+(?:[\.\-]\d+)*)"
    r"|ФСБЦ-[\d\.\-]+_\d+(?:[\.\-]\d+)*"
    r")$",
    re.IGNORECASE,
)


def _norm_code(code: Optional[str]) -> str:
    return re.sub(r"\s+", "", str(code or "")).strip()


def _norm_unit(u: Optional[str]) -> str:
    return re.sub(r"\s+", " ", str(u or "").lower().replace("\xa0", " ")).strip().rstrip(".")


def _get_kac_offers_map(package: dict) -> Dict[str, dict]:
    """Собирает все предложения (и победителей) из КА по нормализованному шифру OfferCode."""
    offers_map: Dict[str, dict] = {}
    for kac in package.get("КА", []):
        for item in kac.get("items", []):
            item_name = str(item.get("name") or "").strip()
            item_unit = str(item.get("unit") or "").strip()
            for off in item.get("offers") or []:
                code = _norm_code(off.get("offer_code") or item.get("code")).upper()
                if code:
                    offer_name = str(off.get("offer_name") or "").strip()
                    offer_unit = str(off.get("offer_unit") or "").strip()
                    offers_map[code] = {
                        "unit": (item_unit or offer_unit).strip(),
                        "item_unit": item_unit,
                        "offer_unit": offer_unit,
                        "item_name": item_name,
                        "offer_name": offer_name,
                        "name": (item_name or offer_name).strip(),
                        "estimate_without_vat": float(off.get("estimate_without_vat") or 0.0),
                        "inn": (off.get("inn") or "").strip(),
                        "offer_date": (off.get("offer_date") or "").strip(),
                        "pos": str(item.get("num") or "").strip(),
                        "is_winner": bool(off.get("is_winner")),
                    }

    return offers_map



def _iter_tc_entries(lsr: dict):
    """Возвращает кортежи (номер_позиции, шифр, единица_измерения) для всех ТЦ_ в ЛСР (БИМ и РИМ)."""
    for item in lsr.get("items", []):
        pos = str(item.get("num", ""))
        if not item.get("is_work", True):
            code = _norm_code(item.get("code"))
            if code.upper().startswith("ТЦ_"):
                yield pos, code, str(item.get("unit") or "").strip()
        for sub in item.get("resources") or []:
            sub_code = _norm_code(sub.get("code"))
            if sub_code.upper().startswith("ТЦ_"):
                yield pos, sub_code, str(sub.get("unit") or "").strip()


@register_rule(
    code="TC-01",
    name="Валидация структуры шифра «ТЦ_» в ЛСР (п. 23 Методики № 421/пр)",
    stage=STAGE,
    group=GROUP_FORMAT,
)
def tc_01_code_structure_in_lsr(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for pos, code, _ in _iter_tc_entries(lsr):
            if not TC_CODE_PATTERN.match(code):
                issues.append(
                    AuditIssue(
                        rule_code="TC-01",
                        stage=STAGE,
                        group=GROUP_FORMAT,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Валидация структуры шифра «ТЦ_» в ЛСР (п. 23 Методики № 421/пр)",
                        description=(
                            f"Шифр ресурса «{code}» в позиции {pos} ЛСР ({lsr_num}) "
                            f"не соответствует формату ТЦ_<КодКСР>_<КодРегиона>_<ИНН>_<ДД.ММ.ГГГГ>_<01|01-1|02>_<Поз>."
                        ),
                        expected="ТЦ_XX.X.XX.XX_XX_ИНН_ДД.ММ.ГГГГ_01_Поз",
                        actual=code,
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="TC-02",
    name="Сверка ИНН поставщика внутри шифра «ТЦ_» с победителем КАЦ",
    stage=STAGE,
    group=GROUP_FORMAT,
)
def tc_02_code_segments_match_kac(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    offers_map = _get_kac_offers_map(package)
    if not offers_map:
        return issues

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for pos, code, _ in _iter_tc_entries(lsr):
            m = TC_CODE_PATTERN.match(code)
            win = offers_map.get(code.upper())
            if not m or not win:
                continue

            code_inn = m.groupdict().get("inn") or m.groupdict().get("srv_inn") or ""
            if code_inn and win["inn"] and code_inn != win["inn"]:
                issues.append(
                    AuditIssue(
                        rule_code="TC-02",
                        stage=STAGE,
                        group=GROUP_FORMAT,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Сверка ИНН поставщика внутри шифра «ТЦ_» с победителем КАЦ",
                        description=(
                            f"ИНН поставщика в шифре ресурса ({code_inn}) в позиции {pos} ЛСР ({lsr_num}) "
                            f"не совпадает с ИНН победителя в КАЦ ({win['inn']})."
                        ),
                        expected=win["inn"],
                        actual=code_inn,
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="TC-03",
    name="Кросс-сверка единицы измерения «ТЦ_» между ЛСР и КАЦ",
    stage=STAGE,
    group=GROUP_SYNC,
)
def tc_03_unit_match_in_lsr(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    offers_map = _get_kac_offers_map(package)
    if not offers_map:
        return issues

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for pos, code, lsr_u in _iter_tc_entries(lsr):
            win = offers_map.get(code.upper())
            if not win:
                continue

            kac_u = win["unit"]
            if lsr_u and kac_u and _norm_unit(lsr_u) != _norm_unit(kac_u):
                issues.append(
                    AuditIssue(
                        rule_code="TC-03",
                        stage=STAGE,
                        group=GROUP_SYNC,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Кросс-сверка единицы измерения «ТЦ_» между ЛСР и КАЦ",
                        description=(
                            f"Единица измерения ресурса ({code}) в позиции {pos} ЛСР ({lsr_num}) "
                            f"не совпадает с единицей измерения в КАЦ."
                        ),
                        expected=kac_u,
                        actual=lsr_u,
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="TC-04",
    name="Наличие шифра «ТЦ_» из локальной сметы в таблице конъюнктурного анализа (КАЦ)",
    stage=STAGE,
    group=GROUP_SYNC,
)
def tc_04_unlinked_refined_tc_in_lsr(package: dict, ctx: dict) -> List[AuditIssue]:
    """
    Универсальная проверка (БИМ 3.01 и РИМ 3.01):
    По XSD-схемам Минстроя привязка ресурса ТЦ_ к КАЦ осуществляется по шифру
    (<Code> в ЛСР == <OfferCode> в КА), тег <LinkResource> для связи с КА не используется.
    """
    issues: List[AuditIssue] = []
    ka_docs = package.get("КА") or []
    offers_map = _get_kac_offers_map(package)

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for pos, code, _ in _iter_tc_entries(lsr):
            if not ka_docs:
                issues.append(
                    AuditIssue(
                        rule_code="TC-04",
                        stage=STAGE,
                        group=GROUP_SYNC,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Наличие шифра «ТЦ_» из локальной сметы в таблице конъюнктурного анализа (КАЦ)",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) применен ресурс КА, "
                            f"но в проверяемом пакете отсутствует документ конъюнктурного анализа (КАЦ)."
                        ),
                        expected="Наличие файла КАЦ с шифром " + code,
                        actual="Документ КАЦ не загружен",
                        severity="Ошибка",
                    )
                )
            elif offers_map and code.upper() not in offers_map:
                issues.append(
                    AuditIssue(
                        rule_code="TC-04",
                        stage=STAGE,
                        group=GROUP_SYNC,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Наличие шифра «ТЦ_» из локальной сметы в таблице конъюнктурного анализа (КАЦ)",
                        description=(
                            f"Для ресурса КА в позиции {pos} ({code}) ЛСР ({lsr_num}) "
                            f"не найдено ценовое предложение () в приложенном файле КАЦ."
                        ),
                        expected=f"Предложение с кодом {code} в КАЦ",
                        actual="Шифр не найден в КАЦ",
                        severity="Ошибка",
                    )
                )
    return issues
    
# В _get_kac_offers_map добавьте в словарь offers_map[code]:
# "name": str(off.get("offer_name") or item.get("name") or "").strip(),
# "estimate_without_vat": float(off.get("estimate_without_vat") or 0.0),
# "region_code": str(kac.get("region_code") or (kac.get("ka_region") or {}).get("region_code") or "").strip(),

def _iter_tc_full(lsr: dict):
    """Возвращает (поз, шифр, наименование, ед_изм, цена_текущ_ед) для всех ТЦ_ в ЛСР."""
    for item in lsr.get("items", []):
        pos = str(item.get("num", ""))
        if not item.get("is_work", True):
            code = _norm_code(item.get("code"))
            if code.upper().startswith("ТЦ_"):
                yield (
                    pos,
                    code,
                    str(item.get("name") or "").strip(),
                    str(item.get("unit") or "").strip(),
                    float(item.get("price_cur_unit") or 0.0),
                )
        for sub in item.get("resources") or []:
            sub_code = _norm_code(sub.get("code"))
            if sub_code.upper().startswith("ТЦ_"):
                yield (
                    pos,
                    sub_code,
                    str(sub.get("name") or "").strip(),
                    str(sub.get("unit") or "").strip(),
                    float(sub.get("price_cur_unit") or 0.0),
                )


@register_rule(
    code="TC-05",
    name="Кросс-сверка сметной цены без НДС «ТЦ_» между ЛСР и КАЦ",
    stage="Этап 3. Междокументный аудит сметного пакета",
    group=GROUP_SYNC,
)
def tc_05_price_match_in_lsr(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    offers_map = _get_kac_offers_map(package)
    if not offers_map:
        return issues

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for pos, code, _, _, lsr_price in _iter_tc_full(lsr):
            win = offers_map.get(code.upper())
            if not win:
                continue
            kac_price = float(win.get("estimate_without_vat") or 0.0)
            if lsr_price > 0 and kac_price > 0 and abs(lsr_price - kac_price) > 0.02:
                issues.append(
                    AuditIssue(
                        rule_code="TC-05",
                        stage="Этап 3. Междокументный аудит сметного пакета",
                        group=GROUP_SYNC,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Кросс-сверка сметной цены без НДС «ТЦ_» между ЛСР и КАЦ",
                        description=(
                            f"Сметная цена ресурса ({code}) в позиции {pos} ЛСР ({lsr_price:.2f} руб.) "
                            f"не соответствует сметной цене без НДС в КАЦ ({kac_price:.2f} руб.)."
                        ),
                        expected=f"{kac_price:.2f} руб.",
                        actual=f"{lsr_price:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="TC-06",
    name="Кросс-сверка наименования «ТЦ_» между ЛСР и КАЦ",
    stage="Этап 3. Междокументный аудит сметного пакета",
    group=GROUP_SYNC,
)
def tc_06_name_match_in_lsr(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    offers_map = _get_kac_offers_map(package)
    if not offers_map:
        return issues

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for pos, code, lsr_name, _, _ in _iter_tc_full(lsr):
            win = offers_map.get(code.upper())
            if not win:
                continue
            kac_name = str(win.get("name") or "").strip()
            if lsr_name and kac_name and _norm_unit(lsr_name) != _norm_unit(kac_name):
                issues.append(
                    AuditIssue(
                        rule_code="TC-06",
                        stage="Этап 3. Междокументный аудит сметного пакета",
                        group=GROUP_SYNC,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Кросс-сверка наименования «ТЦ_» между ЛСР и КАЦ",
                        description=(
                            f"Наименование ресурса ({code}) в позиции {pos} ЛСР ({lsr_num}) "
                            f"отличается от наименования в КАЦ."
                        ),
                        expected=kac_name[:200],
                        actual=lsr_name[:200],
                        severity="Замечание",
                    )
                )
    return issues


@register_rule(
    code="TC-07",
    name="Сверка даты коммерческого предложения внутри шифра «ТЦ_» с КАЦ",
    stage="Этап 3. Междокументный аудит сметного пакета",
    group=GROUP_FORMAT,
)
def tc_07_region_and_date_in_tc_code(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    offers_map = _get_kac_offers_map(package)
    if not offers_map:
        return issues

    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for pos, code, _, _, _ in _iter_tc_full(lsr):
            m = TC_CODE_PATTERN.match(code)
            if not m:
                continue
            gd = m.groupdict()
            code_date = (gd.get("date") or gd.get("srv_date") or "").strip()

            win = offers_map.get(code.upper())
            if win and code_date and win.get("offer_date") and code_date != win["offer_date"]:
                issues.append(
                    AuditIssue(
                        rule_code="TC-07",
                        stage="Этап 3. Междокументный аудит сметного пакета",
                        group=GROUP_FORMAT,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Сверка даты коммерческого предложения внутри шифра «ТЦ_» с КАЦ",
                        description=(
                            f"Дата обоснования в шифре ресурса ({code_date}) в позиции {pos} ЛСР ({lsr_num}) "
                            f"не совпадает с датой предложения победителя в КАЦ ({win['offer_date']})."
                        ),
                        expected=win["offer_date"],
                        actual=code_date,
                        severity="Ошибка",
                    )
                )
    return issues

def _norm_kac_text(val: str) -> str:
    return re.sub(r"\s+", " ", (val or "").strip().lower().replace("ё", "е"))


@register_rule(
    code="TC-08",
    name="Выявление дублирующихся позиций внутри конъюнктурного анализа (КАЦ)",
    stage="Этап 3. Междокументный аудит сметного пакета",
    group="Кросс-сверка позиций конъюнктурного анализа («ТЦ_») между КАЦ и ЛСР",
)
def tc_08_duplicate_kac_positions(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    seen_by_code: dict[str, tuple[str, str, str]] = {}
    seen_by_signature: dict[tuple[str, str, float], tuple[str, str, str]] = {}

    for kac in package.get("КА", []):
        fn = kac.get("filename", "")
        ka_num = kac.get("full_num") or kac.get("short_num") or fn

        for item in kac.get("items", []):
            pos = str(item.get("num") or "").strip()
            win = item.get("winner_offer") or {}
            raw_code = (win.get("offer_code") or item.get("code") or "").strip()
            raw_name = (win.get("offer_name") or item.get("name") or "").strip()
            raw_unit = (item.get("unit") or win.get("offer_unit") or "").strip()
            est_price = round(float(win.get("estimate_without_vat") or 0.0), 2)

            code_key = raw_code.upper()
            if code_key and code_key.startswith("ТЦ_"):
                if code_key in seen_by_code:
                    prev_ka, prev_pos, _ = seen_by_code[code_key]
                    where = f"в том же КАЦ ({ka_num}), поз. {prev_pos}" if prev_ka == ka_num else f"в КАЦ ({prev_ka}), поз. {prev_pos}"
                    issues.append(
                        AuditIssue(
                            rule_code="TC-08",
                            stage="Этап 3. Междокументный аудит сметного пакета",
                            group="Кросс-сверка позиций конъюнктурного анализа («ТЦ_») между КАЦ и ЛСР",
                            filename=fn,
                            doc_type="КА",
                            smeta_num=ka_num,
                            position=pos,
                            check_name="Выявление дублирующихся позиций внутри конъюнктурного анализа (КАЦ)",
                            description=(
                                f"В поз. {pos} КАЦ ({ka_num}) обнаружен дублирующийся шифр «{raw_code}», "
                                f"который уже заявлен {where}."
                            ),
                            expected="Уникальный шифр позиции КАЦ",
                            actual=f"Повтор шифра {raw_code}",
                            severity="Ошибка",
                        )
                    )
                    continue
                seen_by_code[code_key] = (ka_num, pos, raw_name)

            norm_name = _norm_kac_text(raw_name)
            norm_unit = _norm_kac_text(raw_unit)
            if norm_name and est_price > 0:
                sig = (norm_name, norm_unit, est_price)
                if sig in seen_by_signature:
                    prev_ka, prev_pos, prev_code = seen_by_signature[sig]
                    where = f"в том же КАЦ ({ka_num}), поз. {prev_pos}" if prev_ka == ka_num else f"в КАЦ ({prev_ka}), поз. {prev_pos}"
                    issues.append(
                        AuditIssue(
                            rule_code="TC-08",
                            stage="Этап 3. Междокументный аудит сметного пакета",
                            group="Кросс-сверка позиций конъюнктурного анализа («ТЦ_») между КАЦ и ЛСР",
                            filename=fn,
                            doc_type="КА",
                            smeta_num=ka_num,
                            position=pos,
                            check_name="Выявление дублирующихся позиций внутри конъюнктурного анализа (КАЦ)",
                            description=(
                                f"В поз. {pos} КАЦ ({ka_num}) ресурс «{raw_name}» ({est_price:.2f} руб./{raw_unit}) "
                                f"дублирует позицию {where} (шифр «{prev_code or raw_code}»)."
                            ),
                            expected="Отсутствие дублирующих позиций в КАЦ",
                            actual=f"Дубль поз. {prev_pos} ({ka_num})",
                            severity="Предупреждение",
                        )
                    )
                else:
                    seen_by_signature[sig] = (ka_num, pos, raw_code)

    return issues


@register_rule(
    code="TC-09",
    name="Контроль применения позиций конъюнктурного анализа (КАЦ) в локальных сметах",
    stage="Этап 3. Междокументный аудит сметного пакета",
    group="Кросс-сверка позиций конъюнктурного анализа («ТЦ_») между КАЦ и ЛСР",
)
def tc_09_unused_kac_positions(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    if not package.get("КА") or not package.get("ЛСР"):
        return issues

    used_tc_codes: set[str] = set()
    for lsr in package.get("ЛСР", []):
        for item in lsr.get("items", []):
            c = str(item.get("code") or "").strip().upper()
            if c.startswith("ТЦ_"):
                used_tc_codes.add(c)
            for res in item.get("resources", []):
                rc = str(res.get("code") or res.get("raw_code") or "").strip().upper()
                if rc.startswith("ТЦ_"):
                    used_tc_codes.add(rc)

    for kac in package.get("КА", []):
        fn = kac.get("filename", "")
        ka_num = kac.get("full_num") or kac.get("short_num") or fn

        for item in kac.get("items", []):
            pos = str(item.get("num") or "").strip()
            win = item.get("winner_offer") or {}
            raw_code = (win.get("offer_code") or item.get("code") or "").strip()
            raw_name = (win.get("offer_name") or item.get("name") or "").strip()
            code_key = raw_code.upper()

            if code_key.startswith("ТЦ_") and code_key not in used_tc_codes:
                issues.append(
                    AuditIssue(
                        rule_code="TC-09",
                        stage="Этап 3. Междокументный аудит сметного пакета",
                        group="Кросс-сверка позиций конъюнктурного анализа («ТЦ_») между КАЦ и ЛСР",
                        filename=fn,
                        doc_type="КА",
                        smeta_num=ka_num,
                        position=pos,
                        check_name="Контроль применения позиций конъюнктурного анализа (КАЦ) в локальных сметах",
                        description=(
                            f"Позиция № {pos} КАЦ ({ka_num}) с шифром «{raw_code}» ({raw_name}) "
                            f"не применена ни в одной локальной смете (ЛСР) загруженного пакета."
                        ),
                        expected="Наличие ссылки на шифр в ЛСР пакета",
                        actual="Позиция КАЦ не используется в ЛСР",
                        severity="Предупреждение",
                    )
                )

    return issues
