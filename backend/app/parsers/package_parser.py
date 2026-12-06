import io
import re
import zipfile
from pathlib import Path
from lxml import etree


def _txt(node: etree._Element | None, xpath: str, default: str = "") -> str:
    if node is None:
        return default
    res = node.xpath(xpath)
    if not res:
        return default
    first = res[0]
    if isinstance(first, etree._Element):
        return (first.text or "").strip()
    return str(first).strip()


def _flt(val: str | None) -> float:
    if not val:
        return 0.0
    s = str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def _short_num(raw_num: str, filename: str) -> str:
    """Извлекает короткий номер сметы вида 01-02-01 или 01-02."""
    for src in (raw_num, filename):
        m = re.search(r"(\d{2}-\d{2}(?:-\d{2})?)", src)
        if m:
            return m.group(1)
    return raw_num.strip()


def _get_tag_value(parent: etree._Element | None, tag_name: str, price_kind: str = "current") -> float:
    """
    Извлекает числовое значение из тега:
    - РИМ / ОСР / ССР: <Tag>123.45</Tag> или <Tag><Total>123.45</Total></Tag>
    - БИМ: <Tag><Total><PriceBase>10.0</PriceBase><PriceCurrent>123.45</PriceCurrent></Total></Tag>
    """
    if parent is None:
        return 0.0
    price_tag = "PriceBase" if price_kind == "base" else "PriceCurrent"
    nodes = parent.xpath(f".//*[local-name()='{tag_name}']")
    for node in nodes:
        # 1. Вариант БИМ внутри <Total>/<PriceCurrent|PriceBase>
        bim_total = node.xpath(f"./*[local-name()='Total']/*[local-name()='{price_tag}']/text()")
        if bim_total and bim_total[0].strip():
            return _flt(bim_total[0])

        # 2. Вариант БИМ напрямую <Tag><PriceCurrent|PriceBase>
        bim_direct = node.xpath(f"./*[local-name()='{price_tag}']/text()")
        if bim_direct and bim_direct[0].strip():
            return _flt(bim_direct[0])

        # 3. Вариант РИМ/ОСР/ССР <Tag><Total>123.45</Total></Tag>
        total_child = node.xpath("./*[local-name()='Total']/text()")
        if total_child and total_child[0].strip():
            return _flt(total_child[0])

        # 4. Прямое текстовое значение <Tag>123.45</Tag>
        if node.text and node.text.strip():
            return _flt(node.text)
    return 0.0


def _extract_lsr_costs(root: etree._Element) -> dict:
    """Извлекает итоги ЛСР (БИМ и РИМ) в базисном и текущем уровнях цен."""
    price_nodes = root.xpath(".//*[local-name()='EstimatePrice']")
    price_block = price_nodes[0] if price_nodes else root

    def _get_block_total(kind: str) -> float:
        p_tag = "PriceBase" if kind == "base" else "PriceCurrent"
        for xp in (
            f"./*[local-name()='Total']/*[local-name()='{p_tag}']/text()",
            f"./*[local-name()='Summary']/*[local-name()='Total']/*[local-name()='{p_tag}']/text()",
            "./*[local-name()='Total']/text()",
            "./*[local-name()='Summary']/*[local-name()='Total']/text()",
        ):
            vals = price_block.xpath(xp)
            if vals and vals[0].strip():
                val = _flt(vals[0])
                if val > 0:
                    return val
        return 0.0

    total_cur_rub = _get_block_total("current")
    total_base_rub = _get_block_total("base")

    building_cur_rub = _get_tag_value(price_block, "Building", "current")
    mounting_cur_rub = _get_tag_value(price_block, "Mounting", "current")
    equipment_cur_rub = _get_tag_value(price_block, "Equipment", "current")
    other_cur_rub = _get_tag_value(price_block, "Other", "current")

    building_base_rub = _get_tag_value(price_block, "Building", "base")
    mounting_base_rub = _get_tag_value(price_block, "Mounting", "base")
    equipment_base_rub = _get_tag_value(price_block, "Equipment", "base")
    other_base_rub = _get_tag_value(price_block, "Other", "base")

    # Сумма ПНР "вхолостую" (Idle)
    idle_cur_rub = _get_tag_value(price_block, "Idle", "current") or _get_tag_value(root, "Idle", "current")
    idle_base_rub = _get_tag_value(price_block, "Idle", "base") or _get_tag_value(root, "Idle", "base")

    if total_cur_rub == 0.0:
        total_cur_rub = building_cur_rub + mounting_cur_rub + equipment_cur_rub + other_cur_rub
    if total_base_rub == 0.0:
        total_base_rub = building_base_rub + mounting_base_rub + equipment_base_rub + other_base_rub

    return {
        "total": round(total_cur_rub / 1000.0, 2),
        "building": round(building_cur_rub / 1000.0, 2),
        "mounting": round(mounting_cur_rub / 1000.0, 2),
        "equipment": round(equipment_cur_rub / 1000.0, 2),
        "other": round(other_cur_rub / 1000.0, 2),
        "idle_total": round(idle_cur_rub / 1000.0, 2),
        "has_idle": idle_cur_rub > 0 or idle_base_rub > 0,
        # Плоские ключи в рублях для правил CC-04 и CC-05
        "total_rub": round(total_cur_rub, 2),
        "building_rub": round(building_cur_rub, 2),
        "mounting_rub": round(mounting_cur_rub, 2),
        "equipment_rub": round(equipment_cur_rub, 2),
        "other_rub": round(other_cur_rub, 2),
        "idle_total_rub": round(idle_cur_rub, 2),
        "total_base_rub": round(total_base_rub, 2),
        "building_base_rub": round(building_base_rub, 2),
        "mounting_base_rub": round(mounting_base_rub, 2),
        "equipment_base_rub": round(equipment_base_rub, 2),
        "other_base_rub": round(other_base_rub, 2),
        "idle_total_base_rub": round(idle_base_rub, 2),
    }


def _extract_item_totals(item: etree._Element) -> tuple[float, float]:
    """Извлекает (total_base, total_cur) для позиции ЛСР (с учетом структуры БИМ и РИМ)."""
    base_nodes = item.xpath("./*[local-name()='Totals']/*[local-name()='Base']")
    cur_nodes = item.xpath("./*[local-name()='Totals']/*[local-name()='Current']")
    base_node = base_nodes[0] if base_nodes else None
    cur_node = cur_nodes[0] if cur_nodes else None

    total_base = 0.0
    if base_node is not None:
        if base_node.text and base_node.text.strip():
            total_base = _flt(base_node.text)
        else:
            direct = _flt(_txt(base_node, "./*[local-name()='Direct']"))
            ovh = _flt(_txt(item, "./*[local-name()='Overheads']/*[local-name()='PriceBase']"))
            prof = _flt(_txt(item, "./*[local-name()='Profits']/*[local-name()='PriceBase']"))
            total_base = round(direct + ovh + prof, 2)

    total_cur = 0.0
    if cur_node is not None:
        if cur_node.text and cur_node.text.strip():
            total_cur = _flt(cur_node.text)
        else:
            direct_cur = _flt(_txt(cur_node, "./*[local-name()='Direct']"))
            if direct_cur == 0.0:
                direct_cur = (
                    _flt(_txt(cur_node, "./*[local-name()='Salary']"))
                    + _flt(_txt(cur_node, "./*[local-name()='Machines']"))
                    + _flt(_txt(cur_node, "./*[local-name()='Materials']"))
                )
            ovh_cur = _flt(_txt(item, "./*[local-name()='Overheads']/*[local-name()='PriceCur']"))
            prof_cur = _flt(_txt(item, "./*[local-name()='Profits']/*[local-name()='PriceCur']"))
            total_cur = round(direct_cur + ovh_cur + prof_cur, 2)

    return total_base, total_cur


def _extract_construction_and_object(root: etree._Element, doc_type: str) -> tuple[str, str]:
    """Извлекает наименование стройки и наименование объекта по схемам Минстроя."""
    if doc_type in ("ВОР", "КА"):
        obj_name = _txt(root, "./*[local-name()='ObjectName']") or _txt(root, ".//*[local-name()='ObjectName']")
        const_name = (
            _txt(root, "./*[local-name()='ConstructionSite']")
            or _txt(root, "./*[local-name()='ConstructionName']")
            or _txt(root, ".//*[local-name()='Construction']/*[local-name()='Name']")
        )
        return const_name, obj_name



    if doc_type == "ПЗ СД":
        obj_name = (
            _txt(root, ".//*[local-name()='Object']/*[local-name()='Name']")
            or _txt(root, ".//*[local-name()='ObjectName']")
            or _txt(root, "./*[local-name()='Name']")
        )
        const_name = (
            _txt(root, ".//*[local-name()='Construction']/*[local-name()='Name']")
            or _txt(root, "./*[local-name()='Name']")
        )
        return const_name, obj_name

    # Для ЛСР, ОСР, ССРСС: <Construction><Name> — стройка, <Construction><Object><Name> — объект
    const_name = _txt(root, "./*[local-name()='Name']")
    obj_name = _txt(root, "./*[local-name()='Object']/*[local-name()='Name']") or _txt(root, "./*[local-name()='ObjectName']")
    return const_name, obj_name


def parse_gge_document(filename: str, xml_bytes: bytes) -> dict:
    """Разбирает любой документ ГГЭ (ЛС, ОСР, ССР, КА, ВОР, ПЗ СД) по XSD-схемам Минстроя."""
    root = etree.fromstring(xml_bytes)
    meta_type = _txt(root, ".//*[local-name()='Meta']/*[local-name()='File']/*[local-name()='Type']")

    type_map = {
        "ЛС": "ЛСР",
        "ОСР": "ОСР",
        "ССР": "ССРСС",
        "КА": "КА",
        "Ведомость объемов работ": "ВОР",
        "Пояснительная записка": "ПЗ СД",
    }
    doc_type = type_map.get(meta_type, "ЛСР")
    construction_name, object_name = _extract_construction_and_object(root, doc_type)

    # 1. ЛОКАЛЬНЫЙ СМЕТНЫЙ РАСЧЕТ (БИМ / РИМ)
    if doc_type == "ЛСР":
        method = "БИМ" if root.xpath(".//*[local-name()='IndexType']") else "РИМ"
        full_num = _txt(root, ".//*[local-name()='Estimate']/*[local-name()='Num']") or Path(filename).stem
        s_num = _short_num(full_num, filename)
        name = _txt(root, ".//*[local-name()='Estimate']/*[local-name()='Name']")
        costs = _extract_lsr_costs(root)

        items = []
        for idx, item in enumerate(
            root.xpath(".//*[local-name()='Section']/*[local-name()='Items']/*[local-name()='Item']"), start=1
        ):
            cost = item.find("Cost")
            vor_links = []
            for qtf_node in item.xpath(".//*[local-name()='QTF']"):
                qtf_file = _txt(qtf_node, "./*[local-name()='FileNameQTF']")
                qtf_nums = [n.text.strip() for n in qtf_node.xpath("./*[local-name()='NumQTF']") if n.text and n.text.strip()]
                if qtf_file or qtf_nums:
                    for p in (qtf_nums or [""]):
                        vor_links.append({"file": qtf_file, "pos": p})

            vor_links = [{"file": qtf_file, "pos": p} for p in qtf_nums] if qtf_file else []

            has_unlinked_refined = False
            for res in item.xpath(".//*[local-name()='Material' or local-name()='Equipment' or local-name()='Machine']"):
                res_code = _txt(res, "./*[local-name()='Code']")
                if res_code.startswith("ТЦ_") and not res.xpath("./*[local-name()='LinkResource']"):
                    has_unlinked_refined = True

            total_base, total_cur = _extract_item_totals(item)

            if cost is not None:
                prefix = _txt(cost, "./*[local-name()='Prefix']")
                code = _txt(cost, "./*[local-name()='Code']")
                items.append({
                    "num": _txt(cost, "./*[local-name()='Num']", str(idx)),
                    "code": f"{prefix} {code}".strip(),
                    "name": _txt(cost, "./*[local-name()='Name']"),
                    "unit": _txt(cost, "./*[local-name()='Unit']"),
                    "qty": _flt(_txt(cost, "./*[local-name()='QuantityTotal']") or _txt(cost, "./*[local-name()='Quantity']")),
                    "total_base": total_base,
                    "total_cur": total_cur,
                    "vor_links": vor_links,
                    "has_unlinked_refined": has_unlinked_refined,
                    "is_work": True,
                })
            else:
                res_node = next(
                    (item.find(t) for t in ("Material", "Equipment", "Machine", "Transport", "Other") if item.find(t) is not None),
                    None,
                )
                if res_node is not None:
                    items.append({
                        "num": _txt(res_node, "./*[local-name()='Num']", str(idx)),
                        "code": _txt(res_node, "./*[local-name()='Code']"),
                        "name": _txt(res_node, "./*[local-name()='Name']"),
                        "unit": _txt(res_node, "./*[local-name()='Unit']"),
                        "qty": _flt(
                            _txt(res_node, "./*[local-name()='ConsumptionTotal']") or _txt(res_node, "./*[local-name()='Consumption']")
                        ),
                        "total_base": total_base,
                        "total_cur": total_cur,
                        "vor_links": vor_links,
                        "has_unlinked_refined": has_unlinked_refined,
                        "is_work": False,
                    })

        return {
            "doc_type": "ЛСР",
            "method": method,
            "filename": filename,
            "short_num": s_num,
            "full_num": full_num,
            "name": name,
            "construction_name": construction_name,
            "object_name": object_name,
            "price_level": "current",
            "costs": costs,
            **{k: v for k, v in costs.items() if k.endswith("_rub")},
            "items": items,
        }

    # 2. ВЕДОМОСТЬ ОБЪЕМОВ РАБОТ (ВОР)
    if doc_type == "ВОР":
        full_num = _txt(root, "./*[local-name()='Num']") or Path(filename).stem
        reason_doc = _txt(root, "./*[local-name()='Reason']")

        # Словарь приложенных файлов из блока <Files>: {FileID: FileName}
        files_by_id = {}
        for f_node in root.xpath("./*[local-name()='Files']/*[local-name()='File']"):
            f_id = _txt(f_node, "./*[local-name()='ID']")
            f_name = _txt(f_node, "./*[local-name()='FileName']")
            if f_id and f_name:
                files_by_id[f_id] = f_name

        items = []
        for work in root.xpath(".//*[local-name()='Works']/*[local-name()='Work']"):
            work_links = []
            for lnk in work.xpath("./*[local-name()='Links']/*[local-name()='Link']"):
                f_id = _txt(lnk, "./*[local-name()='FileID']")
                page = _txt(lnk, "./*[local-name()='PageNumber']")
                f_name = files_by_id.get(f_id, "")
                if f_name:
                    work_links.append({"file": f_name, "page": page})

            items.append({
                "num": _txt(work, "./*[local-name()='Num']"),
                "type": _txt(work, "./*[local-name()='Type']", "работа"),
                "name": _txt(work, "./*[local-name()='Name']"),
                "unit": _txt(work, "./*[local-name()='Unit']"),
                "qty": _flt(_txt(work, "./*[local-name()='Quantity']")),
                "formula": _txt(work, "./*[local-name()='QuantityFormula']"),
                "linked_files": work_links,
                "is_sub_resource": False,
            })
            for res in work.xpath("./*[local-name()='Resources']/*[local-name()='Resource']"):
                items.append({
                    "num": _txt(res, "./*[local-name()='Num']"),
                    "type": _txt(res, "./*[local-name()='Type']", "материал"),
                    "name": _txt(res, "./*[local-name()='Name']"),
                    "unit": _txt(res, "./*[local-name()='Unit']"),
                    "qty": _flt(_txt(res, "./*[local-name()='Quantity']")),
                    "formula": _txt(res, "./*[local-name()='QuantityFormula']"),
                    "linked_files": [],
                    "is_sub_resource": True,
                })

        return {
            "doc_type": "ВОР",
            "filename": filename,
            "short_num": _short_num(full_num, filename),
            "full_num": full_num,
            "reason": reason_doc,
            "name": object_name,
            "construction_name": construction_name,
            "object_name": object_name,
            "linked_files": list(files_by_id.values()),
            "items": items,
        }



    # 3. КОНЪЮНКТУРНЫЙ АНАЛИЗ (КАЦ / КА)
    if doc_type == "КА":
        items = []
        kac_items = root.xpath("./*[local-name()='Items']/*[local-name()='Item']")
        if not kac_items:
            kac_items = root.xpath(".//*[local-name()='Sections']/*[local-name()='Section']/*[local-name()='Items']/*[local-name()='Item']")

        for item in kac_items:
            offers = []
            for off in item.xpath("./*[local-name()='Offer']"):
                link_files = [
                    (n.text or "").strip()
                    for n in off.xpath(".//*[local-name()='OfferLinkFile']/*[local-name()='FileName']")
                    if (n.text or "").strip()
                ]
                is_win_str = _txt(off, "./*[local-name()='Winner']").lower()
                offers.append({
                    "offer_num": _txt(off, "./*[local-name()='OfferNum']"),
                    "offer_code": _txt(off, "./*[local-name()='OfferCode']"),
                    "offer_name": _txt(off, "./*[local-name()='OfferName']"),
                    "offer_unit": _txt(off, "./*[local-name()='OfferUnit']"),
                    "offer_date": _txt(off, "./*[local-name()='OfferDate']/*[local-name()='Date']"),
                    "company_name": _txt(off, "./*[local-name()='OfferCompany']/*[local-name()='CompanyName']"),
                    "inn": _txt(off, "./*[local-name()='OfferCompany']/*[local-name()='INN']"),
                    "offer_with_vat": _flt(_txt(off, "./*[local-name()='OfferPrice']/*[local-name()='OfferWithVAT']")),
                    "offer_without_vat": _flt(_txt(off, "./*[local-name()='OfferPrice']/*[local-name()='OfferWithoutVAT']")),
                    "estimate_without_vat": _flt(_txt(off, "./*[local-name()='OfferPrice']/*[local-name()='EstimateWithoutVAT']")),
                    "link_files": link_files,
                    "is_winner": is_win_str == "true",
                })

            winner_offer = next((o for o in offers if o["is_winner"]), None)
            if not winner_offer and offers:
                winner_offer = min(offers, key=lambda o: o["estimate_without_vat"] or float("inf"))

            has_letter = bool(item.xpath("./*[local-name()='ClientLetter']/*[local-name()='FileName']"))
            items.append({
                "num": _txt(item, "./*[local-name()='Num']"),
                "code": (winner_offer or {}).get("offer_code") or _txt(item, "./*[local-name()='Code']"),
                "name": _txt(item, "./*[local-name()='Name']"),
                "unit": _txt(item, "./*[local-name()='Unit']"),
                "res_type": _txt(item, "./*[local-name()='Type']"),
                "offers_count": len(offers),
                "offers": offers,
                "winner_offer": winner_offer,
                "has_client_letter": has_letter,
            })

        return {
            "doc_type": "КА",
            "filename": filename,
            "short_num": "",
            "full_num": Path(filename).stem,
            "name": object_name,
            "construction_name": construction_name,
            "object_name": object_name,
            "items": items,
        }


    # 4. ПОЯСНИТЕЛЬНАЯ ЗАПИСКА (ПЗ СД)
    if doc_type == "ПЗ СД":
        full_num = _txt(root, "./*[local-name()='Num']") or Path(filename).stem
        return {
            "doc_type": "ПЗ СД",
            "filename": filename,
            "short_num": _short_num(full_num, filename),
            "full_num": full_num,
            "name": object_name or construction_name,
            "construction_name": construction_name,
            "object_name": object_name,
            "items": [],
        }

    # 5. ОБЪЕКТНЫЙ (ОСР) И СВОДНЫЙ (ССРСС) СМЕТНЫЕ РАСЧЕТЫ
    if doc_type in ("ОСР", "ССРСС"):
        basic_flag = _txt(root, ".//*[local-name()='PriceLevel']/*[local-name()='BasicPrice']").lower()
        price_level = "base" if basic_flag == "true" else "current"
        full_num = (
            _txt(root, ".//*[local-name()='Object']/*[local-name()='Num']")
            or _txt(root, "./*[local-name()='Num']")
            or Path(filename).stem
        )
        reason_doc = _txt(root, ".//*[local-name()='Object']/*[local-name()='Reason']")

        linked_estimates = []
        for est in root.xpath(".//*[local-name()='LocalEstimate' or local-name()='ObjectEstimate']"):
            reason = _txt(est, "./*[local-name()='Reason']")
            link_file = _txt(est, "./*[local-name()='Link']")
            est_tag = etree.QName(est).localname
            est_costs = {
                "total": _get_tag_value(est, "Total"),
                "building": _get_tag_value(est, "Building"),
                "mounting": _get_tag_value(est, "Mounting"),
                "equipment": _get_tag_value(est, "Equipment"),
                "other": _get_tag_value(est, "Other"),
            }
            linked_estimates.append({
                "num": _txt(est, "./*[local-name()='Num']"),
                "est_type": "ОСР" if est_tag == "ObjectEstimate" else "ЛСР",
                "reason": reason,
                "short_num": _short_num(reason, link_file),
                "name": _txt(est, "./*[local-name()='Name']"),
                "link_file": link_file,
                "costs": est_costs,
                **est_costs,
            })

        summary_nodes = root.xpath("./*[local-name()='Summary'] | ./*[local-name()='Object']/*[local-name()='Summary']")
        summary_block = summary_nodes[0] if summary_nodes else root
        sum_costs = {
            "total": _get_tag_value(summary_block, "Total"),
            "building": _get_tag_value(summary_block, "Building"),
            "mounting": _get_tag_value(summary_block, "Mounting"),
            "equipment": _get_tag_value(summary_block, "Equipment"),
            "other": _get_tag_value(summary_block, "Other"),
        }

        return {
            "doc_type": doc_type,
            "filename": filename,
            "short_num": _short_num(full_num, filename),
            "full_num": full_num,
            "reason": reason_doc,
            "name": object_name or construction_name,
            "construction_name": construction_name,
            "object_name": object_name,
            "price_level": price_level,
            "costs": sum_costs,
            **sum_costs,
            "items": linked_estimates,
        }

    return {"doc_type": doc_type, "filename": filename, "items": []}

def parse_uploaded_package(files_data: list[tuple[str, bytes]]) -> dict:
    """Принимает список (filename, bytes) и формирует структурированный пакет для аудита и фронтенда."""
    package = {
        "ЛСР": [],
        "ОСР": [],
        "ССРСС": [],
        "ВОР": [],
        "КА": [],
        "ПЗ СД": [],
        "documents": [],
        "attached_files": [],
    }

    for filename, raw in files_data:
        ext = Path(filename).suffix.lower()
        if ext in (".gge", ".xml"):
            doc = parse_gge_document(filename, raw)
            package[doc["doc_type"]].append(doc)
            package["documents"].append(doc)
        elif ext in (".gsfx", ".zip"):
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    # Исправляем кодировку кириллических имен файлов внутри Windows-архивов
                    inner_name = info.filename
                    if not (info.flag_bits & 0x800):
                        try:
                            inner_name = inner_name.encode("cp437").decode("cp866")
                        except Exception:
                            pass

                    inner_base = Path(inner_name).name
                    inner_ext = Path(inner_base).suffix.lower()

                    if inner_ext in (".gge", ".xml"):
                        doc = parse_gge_document(inner_base, zf.read(info.filename))
                        package[doc["doc_type"]].append(doc)
                        package["documents"].append(doc)
                    else:
                        package["attached_files"].append(inner_base)
        else:
            package["attached_files"].append(Path(filename).name)

    return package
