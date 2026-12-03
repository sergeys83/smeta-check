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


def _get_tag_value(parent: etree._Element | None, tag_name: str) -> float:
    """Извлекает числовое значение из тега <Tag>123</Tag> или <Tag><Total>123</Total></Tag>."""
    if parent is None:
        return 0.0
    nodes = parent.xpath(f".//*[local-name()='{tag_name}']")
    for node in nodes:
        total_child = node.xpath("./*[local-name()='Total']/text()")
        if total_child and total_child[0].strip():
            return _flt(total_child[0])
        if node.text and node.text.strip():
            return _flt(node.text)
    return 0.0


def _extract_lsr_costs(root: etree._Element) -> dict:
    """Извлекает итоги ЛСР (БИМ и РИМ) и переводит рубли в тысячи рублей."""
    price_nodes = root.xpath(".//*[local-name()='EstimatePrice']")
    price_block = price_nodes[0] if price_nodes else root

    total_rub = 0.0
    for xp in (
        "./*[local-name()='Total']/text()",
        "./*[local-name()='Summary']/*[local-name()='Total']/text()",
        ".//*[local-name()='Summary']/*[local-name()='Total']/text()",
    ):
        vals = price_block.xpath(xp)
        if vals and vals[0].strip():
            total_rub = _flt(vals[0])
            if total_rub > 0:
                break

    building_rub = _get_tag_value(price_block, "Building")
    mounting_rub = _get_tag_value(price_block, "Mounting")
    equipment_rub = _get_tag_value(price_block, "Equipment")
    other_rub = _get_tag_value(price_block, "Other")

    # Сумма ПНР "вхолостую" (Idle)
    idle_vals = price_block.xpath(".//*[local-name()='Commissioning']/*[local-name()='Idle']/*[local-name()='Total']/text()")
    if not idle_vals:
        idle_vals = root.xpath(".//*[local-name()='Commissioning']/*[local-name()='Idle']/*[local-name()='Total']/text()")
    idle_rub = _flt(idle_vals[0]) if idle_vals else 0.0

    # Если общий итог в теге Total не заполнен, но есть сумма по видам затрат
    if total_rub == 0.0:
        total_rub = building_rub + mounting_rub + equipment_rub + other_rub

    return {
        "total": round(total_rub / 1000.0, 2),
        "building": round(building_rub / 1000.0, 2),
        "mounting": round(mounting_rub / 1000.0, 2),
        "equipment": round(equipment_rub / 1000.0, 2),
        "other": round(other_rub / 1000.0, 2),
        "idle_total": round(idle_rub / 1000.0, 2),
        "has_idle": idle_rub > 0,
    }


def parse_gge_document(filename: str, xml_bytes: bytes) -> dict:
    """Разбирает любой документ ГГЭ (ЛС, ОСР, ССР, КА, ВОР) по XSD-схемам Минстроя."""
    root = etree.fromstring(xml_bytes)
    meta_type = _txt(root, ".//*[local-name()='Meta']/*[local-name()='File']/*[local-name()='Type']")

    type_map = {
        "ЛС": "ЛСР",
        "ОСР": "ОСР",
        "ССР": "ССРСС",
        "КА": "КА",
        "Ведомость объемов работ": "ВОР",
    }
    doc_type = type_map.get(meta_type, "ЛСР")

    # 1. ЛОКАЛЬНЫЙ СМЕТНЫЙ РАСЧЕТ (БИМ / РИМ)
    if doc_type == "ЛСР":
        method = "БИМ" if root.xpath(".//*[local-name()='IndexType']") else "РИМ"
        full_num = _txt(root, ".//*[local-name()='Estimate']/*[local-name()='Num']") or Path(filename).stem
        s_num = _short_num(full_num, filename)
        name = _txt(root, ".//*[local-name()='Estimate']/*[local-name()='Name']")
        costs = _extract_lsr_costs(root)

        items = []
        for idx, item in enumerate(root.xpath(".//*[local-name()='Section']/*[local-name()='Items']/*[local-name()='Item']"), start=1):
            cost = item.find("Cost")
            qtf_file = _txt(item, "./*[local-name()='QTF']/*[local-name()='FileNameQTF']")
            qtf_nums = [n.text.strip() for n in item.xpath("./*[local-name()='QTF']/*[local-name()='NumQTF']") if n.text]
            vor_links = [{"file": qtf_file, "pos": p} for p in qtf_nums] if qtf_file else []

            has_unlinked_refined = False
            for res in item.xpath(".//*[local-name()='Material' or local-name()='Equipment' or local-name()='Machine']"):
                res_code = _txt(res, "./*[local-name()='Code']")
                if res_code.startswith("ТЦ_") and not res.xpath("./*[local-name()='LinkResource']"):
                    has_unlinked_refined = True

            if cost is not None:
                prefix = _txt(cost, "./*[local-name()='Prefix']")
                code = _txt(cost, "./*[local-name()='Code']")
                items.append({
                    "num": _txt(cost, "./*[local-name()='Num']", str(idx)),
                    "code": f"{prefix} {code}".strip(),
                    "name": _txt(cost, "./*[local-name()='Name']"),
                    "unit": _txt(cost, "./*[local-name()='Unit']"),
                    "qty": _flt(_txt(cost, "./*[local-name()='QuantityTotal']") or _txt(cost, "./*[local-name()='Quantity']")),
                    "total_base": _flt(_txt(item, "./*[local-name()='Totals']/*[local-name()='Base']")),
                    "total_cur": _flt(_txt(item, "./*[local-name()='Totals']/*[local-name()='Current']")),
                    "vor_links": vor_links,
                    "has_unlinked_refined": has_unlinked_refined,
                    "is_work": True,
                })
            else:
                res_node = next((item.find(t) for t in ("Material", "Equipment", "Machine", "Transport", "Other") if item.find(t) is not None), None)
                if res_node is not None:
                    items.append({
                        "num": _txt(res_node, "./*[local-name()='Num']", str(idx)),
                        "code": _txt(res_node, "./*[local-name()='Code']"),
                        "name": _txt(res_node, "./*[local-name()='Name']"),
                        "unit": _txt(res_node, "./*[local-name()='Unit']"),
                        "qty": _flt(_txt(res_node, "./*[local-name()='ConsumptionTotal']") or _txt(res_node, "./*[local-name()='Consumption']")),
                        "total_base": _flt(_txt(item, "./*[local-name()='Totals']/*[local-name()='Base']")),
                        "total_cur": _flt(_txt(item, "./*[local-name()='Totals']/*[local-name()='Current']")),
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
            "price_level": "current",
            "costs": costs,
            "items": items,
        }

    # 2. ВЕДОМОСТЬ ОБЪЕМОВ РАБОТ (ВОР)
    if doc_type == "ВОР":
        full_num = _txt(root, "./*[local-name()='Num']") or Path(filename).stem
        items = []
        for work in root.xpath(".//*[local-name()='Works']/*[local-name()='Work']"):
            items.append({
                "num": _txt(work, "./*[local-name()='Num']"),
                "type": _txt(work, "./*[local-name()='Type']", "работа"),
                "name": _txt(work, "./*[local-name()='Name']"),
                "unit": _txt(work, "./*[local-name()='Unit']"),
                "qty": _flt(_txt(work, "./*[local-name()='Quantity']")),
                "is_sub_resource": False,
            })
            for res in work.xpath("./*[local-name()='Resources']/*[local-name()='Resource']"):
                items.append({
                    "num": _txt(res, "./*[local-name()='Num']"),
                    "type": _txt(res, "./*[local-name()='Type']", "материал"),
                    "name": _txt(res, "./*[local-name()='Name']"),
                    "unit": _txt(res, "./*[local-name()='Unit']"),
                    "qty": _flt(_txt(res, "./*[local-name()='Quantity']")),
                    "is_sub_resource": True,
                })
        return {
            "doc_type": "ВОР",
            "filename": filename,
            "short_num": _short_num(full_num, filename),
            "full_num": Path(filename).stem,
            "name": _txt(root, "./*[local-name()='ObjectName']"),
            "items": items,
        }

    # 3. КОНЪЮНКТУРНЫЙ АНАЛИЗ (КАЦ / КА)
    if doc_type == "КА":
        items = []
        for item in root.xpath(".//*[local-name()='Sections']/*[local-name()='Section']/*[local-name()='Items']/*[local-name()='Item']"):
            offers = item.xpath("./*[local-name()='Offer']")
            has_letter = bool(item.xpath("./*[local-name()='ClientLetter']/*[local-name()='FileName']"))
            items.append({
                "num": _txt(item, "./*[local-name()='Num']"),
                "code": _txt(item, "./*[local-name()='Code']"),
                "name": _txt(item, "./*[local-name()='Name']"),
                "unit": _txt(item, "./*[local-name()='Unit']"),
                "res_type": _txt(item, "./*[local-name()='Type']"),
                "offers_count": len(offers),
                "has_client_letter": has_letter,
            })
        return {
            "doc_type": "КА",
            "filename": filename,
            "short_num": "",
            "full_num": Path(filename).stem,
            "name": _txt(root, "./*[local-name()='ObjectName']"),
            "items": items,
        }

    # 4. ОБЪЕКТНЫЙ (ОСР) И СВОДНЫЙ (ССРСС) СМЕТНЫЕ РАСЧЕТЫ
    if doc_type in ("ОСР", "ССРСС"):
        basic_flag = _txt(root, ".//*[local-name()='PriceLevel']/*[local-name()='BasicPrice']").lower()
        price_level = "base" if basic_flag == "true" else "current"
        full_num = _txt(root, ".//*[local-name()='Object']/*[local-name()='Num']") or _txt(root, "./*[local-name()='Num']") or Path(filename).stem
        reason_doc = _txt(root, ".//*[local-name()='Object']/*[local-name()='Reason']")

        linked_estimates = []
        for est in root.xpath(".//*[local-name()='LocalEstimate' or local-name()='ObjectEstimate']"):
            reason = _txt(est, "./*[local-name()='Reason']")
            link_file = _txt(est, "./*[local-name()='Link']")
            est_tag = etree.QName(est).localname
            linked_estimates.append({
                "num": _txt(est, "./*[local-name()='Num']"),
                "est_type": "ОСР" if est_tag == "ObjectEstimate" else "ЛСР",
                "reason": reason,
                "short_num": _short_num(reason, link_file),
                "name": _txt(est, "./*[local-name()='Name']"),
                "link_file": link_file,
                "costs": {
                    "total": _get_tag_value(est, "Total"),
                    "building": _get_tag_value(est, "Building"),
                    "mounting": _get_tag_value(est, "Mounting"),
                    "equipment": _get_tag_value(est, "Equipment"),
                    "other": _get_tag_value(est, "Other"),
                },
            })

        summary_nodes = root.xpath(".//*[local-name()='Summary']")
        summary_block = summary_nodes[0] if summary_nodes else root

        return {
            "doc_type": doc_type,
            "filename": filename,
            "short_num": _short_num(full_num, filename),
            "full_num": full_num,
            "reason": reason_doc,
            "name": _txt(root, ".//*[local-name()='Object']/*[local-name()='Name']") or _txt(root, "./*[local-name()='Name']"),
            "price_level": price_level,
            "costs": {
                "total": _get_tag_value(summary_block, "Total"),
                "building": _get_tag_value(summary_block, "Building"),
                "mounting": _get_tag_value(summary_block, "Mounting"),
                "equipment": _get_tag_value(summary_block, "Equipment"),
                "other": _get_tag_value(summary_block, "Other"),
            },
            "items": linked_estimates,
        }

    return {"doc_type": doc_type, "filename": filename, "items": []}


def parse_uploaded_package(files_data: list[tuple[str, bytes]]) -> dict:
    """Принимает список (filename, bytes) и формирует структурированный пакет для аудита и фронтенда."""
    package = {"ЛСР": [], "ОСР": [], "ССРСС": [], "ВОР": [], "КА": [], "documents": []}

    for filename, raw in files_data:
        ext = Path(filename).suffix.lower()
        if ext in (".gge", ".xml"):
            doc = parse_gge_document(filename, raw)
            package[doc["doc_type"]].append(doc)
            package["documents"].append(doc)
        elif ext == ".gsfx":
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                xml_names = [n for n in zf.namelist() if n.endswith(".xml")]
                if xml_names:
                    doc = parse_gge_document(filename, zf.read(xml_names[0]))
                    package[doc["doc_type"]].append(doc)
                    package["documents"].append(doc)

    return package
