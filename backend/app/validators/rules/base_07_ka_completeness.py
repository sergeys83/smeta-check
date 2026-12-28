import re
from pathlib import Path
from typing import List, Set
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 1. Аудит нормативной базы и состава сметных позиций"
GROUP = "Аудит комплектности и шифров конъюнктурного анализа (КАЦ)"

PRICE_TOLERANCE = 0.02

# Код ценового предложения по п. 23 Методики № 421/пр (Приказ Минстроя № 421/пр в ред. № 55/пр):
# ТЦ_<группа КСР (4 группы)>_<код субъекта РФ (2 цифры)>_<ИНН (10 или 12 цифр)>_<дата ДД.ММ.ГГГГ>_<№ позиции КА>_<тип цены>
TC_FULL_CODE_RE = re.compile(
    r"^ТЦ_(?:"
    r"(?:\d{2}\.\d+\.\d{2}\.\d{2}(?:-\d{4})?|\d{3})_"
    r"\d{2}_"
    r"(?:\d{10,12}|[A-Za-z0-9\-]{4,20})_"
    r"\d{2}\.\d{2}\.\d{4}_"
    r"(?:01-1|01|02)_"
    r"\d+(?:[\.\-]\d+)*"
    r"|\d{2}_(?:\d{10,12}|[A-Za-z0-9\-]{4,20})_\d{2}\.\d{2}\.\d{4}_\d+(?:[\.\-]\d+)*"
    r"|ФСБЦ-[\d\.\-]+_\d+(?:[\.\-]\d+)*"
    r")$",
    re.IGNORECASE,
)



def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _collect_attached_names(package: dict) -> Set[str]:
    """Собирает имена всех приложенных файлов из пакета (в нижнем регистре и без пути)."""
    names: Set[str] = set()
    for fn in package.get("attached_files") or []:
        if fn:
            names.add(Path(str(fn)).name.lower())
    for fn in (package.get("attached_files_data") or {}).keys():
        if fn:
            names.add(Path(str(fn)).name.lower())
    return names


@register_rule(
    code="BASE-07-01",
    name="Наличие ссылок и файлов обоснований (КП/прайсов) в КАЦ",
    stage=STAGE,
    group=GROUP,
)
def base_07_01_missing_justification_file(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    attached_names = _collect_attached_names(package)

    for ka in package.get("КА", []):
        ka_fn = ka.get("filename", "")
        ka_num = ka.get("full_num") or ka_fn

        for item in ka.get("items", []):
            if item.get("is_fsbc"):
                continue

            pos = str(item.get("num", ""))
            item_name = str(item.get("name") or "").strip()
            offers = item.get("offers") or []

            for off in offers:
                off_num = str(off.get("offer_num") or "")
                company = str(off.get("company_name") or "").strip()
                link_files = [str(f).strip() for f in (off.get("link_files") or []) if str(f).strip()]

                if not link_files:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-07-01",
                            stage=STAGE,
                            group=GROUP,
                            filename=ka_fn,
                            doc_type="КА",
                            smeta_num=ka_num,
                            position=pos,
                            check_name="Наличие ссылок и файлов обоснований (КП/прайсов) в КАЦ",
                            description=(
                                f"В позиции {pos} («{item_name[:70]}») КА ({ka_num}) для ценового предложения "
                                f"№ {off_num} ({company}) не указан файл обоснования цены (<OfferLinkFile>)."
                            ),
                            expected="Указание файла обоснования (КП / прайс-лист / счет)",
                            actual="Ссылка на файл обоснования отсутствует",
                            severity="Ошибка",
                        )
                    )
                elif attached_names:
                    missing_files = [
                        f for f in link_files if Path(f).name.lower() not in attached_names
                    ]
                    if missing_files:
                        issues.append(
                            AuditIssue(
                                rule_code="BASE-07-01",
                                stage=STAGE,
                                group=GROUP,
                                filename=ka_fn,
                                doc_type="КА",
                                smeta_num=ka_num,
                                position=pos,
                                check_name="Наличие ссылок и файлов обоснований (КП/прайсов) в КАЦ",
                                description=(
                                    f"В позиции {pos} КА ({ka_num}) для предложения № {off_num} указан файл "
                                    f"обоснования «{', '.join(missing_files)}», но он отсутствует в составе загруженного пакета."
                                ),
                                expected=f"Наличие файла {', '.join(missing_files)} в пакете документов",
                                actual="Файл не найден в архиве/пакете",
                                severity="Ошибка",
                            )
                        )
    return issues


# Код ценового предложения по п. 23 Методики № 421/пр (ТЦ + 6 групп цифр, итого 7 сегментов через "_"):
# ТЦ_<1: КСР (4 группы)>_<2: код региона (2 цифры)>_<3: ИНН / 0000000001>_<4: ДД.ММ.ГГГГ>_<5: перевозка (01|01-1|02)>_<6: № п/п>

@register_rule(
    code="BASE-07-02",
    name="Валидация структуры шифра ценового предложения (п. 23 Методики № 421/пр)",
    stage=STAGE,
    group=GROUP,
)
def base_07_02_offer_code_digit_groups(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for ka in package.get("КА", []):
        ka_fn = ka.get("filename", "")
        ka_num = ka.get("full_num") or ka_fn

        for item in ka.get("items", []):
            pos = str(item.get("num", ""))
            for off in item.get("offers") or []:
                off_num = str(off.get("offer_num") or "")
                off_code = str(off.get("offer_code") or "").strip()

                if not off_code:
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-07-02",
                            stage=STAGE,
                            group=GROUP,
                            filename=ka_fn,
                            doc_type="КА",
                            smeta_num=ka_num,
                            position=pos,
                            check_name="Валидация структуры шифра ценового предложения (п. 23 Методики № 421/пр)",
                            description=(
                                f"В позиции {pos} КА ({ka_num}) у ценового предложения № {off_num} "
                                f"не заполнен шифр ценового предложения (<OfferCode>)."
                            ),
                            expected="ТЦ_<КСР>_<регион>_<ИНН>_<ДД.ММ.ГГГГ>_<01|01-1|02>_<№ п/п>",
                            actual="Код отсутствует",
                            severity="Ошибка",
                        )
                    )
                    continue

                parts = off_code.split("_")
                digit_groups_count = len(parts) - 1 if parts[0].upper() == "ТЦ" else 0

                if not TC_FULL_CODE_RE.match(off_code):
                    issues.append(
                        AuditIssue(
                            rule_code="BASE-07-02",
                            stage=STAGE,
                            group=GROUP,
                            filename=ka_fn,
                            doc_type="КА",
                            smeta_num=ka_num,
                            position=pos,
                            check_name="Валидация структуры шифра ценового предложения (п. 23 Методики № 421/пр)",
                            description=(
                                f"В позиции {pos} КА ({ka_num}) код ценового предложения № {off_num} "
                                f"«{off_code}» не соответствует п. 23 Методики № 421/пр "
                                f"(обозначение «ТЦ» и 6 групп цифр, выявлено групп: {digit_groups_count})."
                            ),
                            expected="ТЦ_<КСР (4 группы)>_<регион>_<ИНН>_<ДД.ММ.ГГГГ>_<01|01-1|02>_<№ п/п>",
                            actual=f"{off_code} (групп цифр: {digit_groups_count})",
                            severity="Ошибка",
                        )
                    )
    return issues


@register_rule(
    code="BASE-07-03",
    name="Контроль минимального числа коммерческих предложений (не менее 3)",
    stage=STAGE,
    group=GROUP,
)
def base_07_03_offers_count_min_three(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверка наличия не менее 3 ценовых предложений от разных поставщиков (п. 14 Методики № 421/пр)."""
    issues: List[AuditIssue] = []
    for ka in package.get("КА", []):
        ka_fn = ka.get("filename", "")
        ka_num = ka.get("full_num") or ka_fn

        for item in ka.get("items", []):
            if item.get("is_fsbc"):
                continue

            pos = str(item.get("num", ""))
            item_name = str(item.get("name") or "").strip()
            offers = item.get("offers") or []
            has_letter = bool(item.get("has_client_letter"))

            if len(offers) < 3 and not has_letter:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-07-03",
                        stage=STAGE,
                        group=GROUP,
                        filename=ka_fn,
                        doc_type="КА",
                        smeta_num=ka_num,
                        position=pos,
                        check_name="Контроль минимального числа коммерческих предложений (не менее 3)",
                        description=(
                            f"В позиции {pos} («{item_name[:70]}») КА ({ka_num}) представлено менее 3 "
                            f"ценовых предложений ({len(offers)}) и отсутствует письмо заказчика об отсутствии иных поставщиков."
                        ),
                        expected="Не менее 3 ценовых предложений (либо письмо заказчика)",
                        actual=f"{len(offers)} предлож.",
                        severity="Ошибка",
                    )
                )
    return issues

@register_rule(
    code="BASE-07-04",
    name="Контроль уникальности поставщиков (ИНН) в позиции КАЦ",
    stage=STAGE,
    group=GROUP,
)
def base_07_04_offers_unique_suppliers(package: dict, ctx: dict) -> List[AuditIssue]:
    """Второе правило одноименной проверки: контроль дублирования поставщиков/ИНН в рамках одной позиции КА."""
    issues: List[AuditIssue] = []
    for ka in package.get("КА", []):
        ka_fn = ka.get("filename", "")
        ka_num = ka.get("full_num") or ka_fn

        for item in ka.get("items", []):
            pos = str(item.get("num", ""))
            offers = item.get("offers") or []
            if len(offers) < 2:
                continue

            seen_inns: Set[str] = set()
            duplicates: List[str] = []
            for off in offers:
                inn = str(off.get("inn") or "").strip()
                comp = str(off.get("company_name") or "").strip()
                key = inn if inn else comp.lower()
                if not key:
                    continue
                if key in seen_inns:
                    duplicates.append(f"{comp} (ИНН {inn})" if inn else comp)
                else:
                    seen_inns.add(key)

            if duplicates:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-07-04",
                        stage=STAGE,
                        group=GROUP,
                        filename=ka_fn,
                        doc_type="КА",
                        smeta_num=ka_num,
                        position=pos,
                        check_name="Контроль уникальности поставщиков (ИНН) в позиции КАЦ",
                        description=(
                            f"В позиции {pos} КА ({ka_num}) обнаружены дублирующиеся ценовые предложения "
                            f"от одного и того же поставщика: {', '.join(duplicates)}."
                        ),
                        expected="Ценовые предложения от независимых поставщиков (уникальные ИНН)",
                        actual=f"Повтор поставщика: {', '.join(duplicates)}",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="BASE-07-05",
    name="Контроль единственности признака «Победитель» в позиции КАЦ",
    stage=STAGE,
    group=GROUP,
)
def base_07_05_winner_offers_count(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for ka in package.get("КА", []):
        ka_fn = ka.get("filename", "")
        ka_num = ka.get("full_num") or ka_fn

        for item in ka.get("items", []):
            pos = str(item.get("num", ""))
            item_name = str(item.get("name") or "").strip()
            offers = item.get("offers") or []
            if not offers:
                continue

            winners = [o for o in offers if bool(o.get("is_winner"))]
            if len(winners) != 1:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-07-05",
                        stage=STAGE,
                        group=GROUP,
                        filename=ka_fn,
                        doc_type="КА",
                        smeta_num=ka_num,
                        position=pos,
                        check_name="Контроль единственности признака «Победитель» в позиции КАЦ",
                        description=(
                            f"В позиции {pos} («{item_name[:70]}») КА ({ka_num}) признак минимальной цены "
                            f"(<Winner>true</Winner>) установлен у {len(winners)} предложений вместо ровно 1."
                        ),
                        expected="Ровно 1 ценовое предложение с признаком минимальной цены",
                        actual=f"{len(winners)} предлож. с признаком победителя",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="BASE-07-06",
    name="Сверка выбора предложения с наименьшей сметной ценой",
    stage=STAGE,
    group=GROUP,
)
def base_07_06_winner_is_actual_minimum_price(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for ka in package.get("КА", []):
        ka_fn = ka.get("filename", "")
        ka_num = ka.get("full_num") or ka_fn

        for item in ka.get("items", []):
            pos = str(item.get("num", ""))
            item_name = str(item.get("name") or "").strip()
            offers = item.get("offers") or []
            if len(offers) < 2:
                continue

            winners = [o for o in offers if bool(o.get("is_winner"))]
            if len(winners) != 1:
                continue

            winner = winners[0]
            win_price = _flt(winner.get("estimate_without_vat")) or _flt(winner.get("offer_without_vat"))
            valid_prices = [
                _flt(o.get("estimate_without_vat")) or _flt(o.get("offer_without_vat"))
                for o in offers
                if (_flt(o.get("estimate_without_vat")) or _flt(o.get("offer_without_vat"))) > 0
            ]
            if not valid_prices or win_price <= 0:
                continue

            min_price = min(valid_prices)
            if win_price - min_price > PRICE_TOLERANCE:
                win_comp = str(winner.get("company_name") or "").strip()
                issues.append(
                    AuditIssue(
                        rule_code="BASE-07-06",
                        stage=STAGE,
                        group=GROUP,
                        filename=ka_fn,
                        doc_type="КА",
                        smeta_num=ka_num,
                        position=pos,
                        check_name="Сверка выбора предложения с наименьшей сметной ценой",
                        description=(
                            f"В позиции {pos} («{item_name[:70]}») КА ({ka_num}) ресурсом-победителем выбрано "
                            f"предложение «{win_comp}» с ценой {win_price:.2f} руб., что превышает минимальную цену "
                            f"среди представленных предложений ({min_price:.2f} руб.)."
                        ),
                        expected=f"Выбор предложения с минимальной ценой ({min_price:.2f} руб.)",
                        actual=f"Выбрано предложение с ценой {win_price:.2f} руб.",
                        severity="Ошибка",
                    )
                )
    return issues
