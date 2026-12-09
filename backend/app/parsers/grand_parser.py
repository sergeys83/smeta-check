import re
from pathlib import Path
from lxml import etree


def _flt(val: str | None) -> float:
    if not val:
        return 0.0
    s = str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def _calc_grand_estimate_price(opt_price: float, storage_str: str, transp_pct: float, use_transp: bool) -> float:
    """Рассчитывает сметную цену без НДС по правилам ГРАНД-Сметы (Опт + Транспорт + ЗСР)."""
    if opt_price <= 0:
        return 0.0
    storage_pct = _flt(storage_str)
    # Если UseTransp == False, транспортные затраты начисляются сверху
    t_mult = 1.0 + (transp_pct / 100.0 if not use_transp and transp_pct > 0 else 0.0)
    s_mult = 1.0 + (storage_pct / 100.0 if storage_pct > 0 else 0.0)
    return round(opt_price * t_mult * s_mult, 2)


def is_grandsmeta_xml(xml_bytes: bytes) -> bool:
    """Проверяет, является ли XML внутренним форматом ГРАНД-Сметы (<Document Generator='GrandSmeta'>)."""
    try:
        root = etree.fromstring(xml_bytes)
        return etree.QName(root).localname == "Document" and root.get("Generator") == "GrandSmeta"
    except Exception:
        return False


def parse_grandsmeta_xml(
    archive_filename: str,
    xml_bytes: bytes,
    raw_zip_entries: dict[str, bytes] | None = None,
) -> tuple[dict, dict[str, bytes]]:
    """
    Разбирает Data.xml из .gsfx (ГРАНД-Смета).
    Возвращает:
      1. Словарь документа (doc_type='КА' или 'ЛСР').
      2. Словарь извлеченных вложений {реальное_имя_файла.pdf: bytes}.
    """
    root = etree.fromstring(xml_bytes)
    props = root.find("./Properties")
    loc_num = (props.get("LocNum") if props is not None else "") or Path(archive_filename).stem
    obj_name = (props.get("Object") if props is not None else "") or ""
    const_name = (props.get("Constr") if props is not None else "") or ""

    reg_node = root.find("./RegionInfo")
    region_code = (reg_node.get("AdmRegionCode") if reg_node is not None else "") or "00"

    # 1. Сопоставляем GUID вложений из <Attachments> с байтами внутри .gsfx
    extracted_attachments: dict[str, bytes] = {}
    if raw_zip_entries:
        # Индексируем файлы архива по имени без пути и в нижнем регистре
        zip_by_name = {Path(k).name.lower(): v for k, v in raw_zip_entries.items()}
        for bin_node in root.findall("./Attachments/Binary"):
            guid = (bin_node.get("Guid") or "").strip().lower()
            real_fname = (bin_node.get("Filename") or "").strip()
            if not guid or not real_fname:
                continue
            # В .gsfx файл может лежать как "{GUID}", "GUID" или с расширением
            guid_clean = guid.strip("{}")
            for candidate in (guid, guid_clean, f"{guid}.pdf", f"{guid_clean}.pdf", real_fname.lower()):
                if candidate in zip_by_name:
                    extracted_attachments[real_fname] = zip_by_name[candidate]
                    break

    # 2. Считываем справочник контрагентов (в ГРАНД-Смете Supplier="1" — это 1-based индекс в <Counterparties>)
    counterparties: list[dict] = []
    for cp in root.findall("./Counterparties/Counterparty"):
        counterparties.append({
            "name": (cp.get("Caption") or "").strip(),
            "inn": (cp.get("INN") or "").strip(),
            "region": (cp.get("AdmRegionCode") or region_code).strip(),
            "kind": (cp.get("SupplierKind") or "Supplier").strip(),
        })

    # Определяем тип документа ГРАНД: если есть <Chapters>/<Position>/<Items>/<Item OptPrice="..."> — это КАЦ
    positions = root.findall("./Chapters/Chapter/Position")
    has_ma_items = any(pos.find("./Items/Item") is not None for pos in positions)

    if has_ma_items:
        items = []
        for pos in positions:
            pos_num = (pos.get("Number") or "").strip()
            pos_caption = (pos.get("Caption") or "").strip()
            pos_units = (pos.get("Units") or "").strip()

            offers = []
            for idx, it in enumerate(pos.findall("./Items/Item"), start=1):
                opt_no_vat = _flt(it.get("OptPrice"))
                opt_with_vat = _flt(it.get("OptPriceWithVAT"))
                storage_str = it.get("Storage") or ""
                transp_pct = _flt(it.get("TranspPercent"))
                use_transp = (it.get("UseTransp") or "").lower() == "true"

                est_no_vat = _calc_grand_estimate_price(opt_no_vat, storage_str, transp_pct, use_transp)
                selling_date = (it.get("SellingDate") or "").strip()
                ksr_group = (it.get("KSRGroup") or "").strip()
                unit = (it.get("Units") or pos_units).strip()
                caption = (it.get("Caption") or pos_caption).strip()

                # Поиск контрагента по 1-based индексу Supplier
                sup_idx_str = (it.get("Supplier") or "").strip()
                cp_info = {"name": "", "inn": "", "region": region_code, "kind": "Supplier"}
                if sup_idx_str.isdigit():
                    s_idx = int(sup_idx_str) - 1
                    if 0 <= s_idx < len(counterparties):
                        cp_info = counterparties[s_idx]

                # Собираем прикрепленные файлы КП из <Hyperlinks>
                link_files = []
                for hl in it.findall("./Hyperlinks/Item"):
                    hl_cap = (hl.get("Caption") or "").strip()
                    if hl_cap:
                        link_files.append(hl_cap)

                # Формируем шифр ТЦ_ по Методике № 421/пр для связки с ЛСР
                status_code = "02" if cp_info["kind"].lower() == "producer" else "01"
                offer_code = ""
                if ksr_group and cp_info["inn"] and selling_date:
                    offer_code = f"ТЦ_{ksr_group}_{cp_info['region']}_{cp_info['inn']}_{selling_date}_{status_code}_{pos_num}"

                offers.append({
                    "offer_num": (it.get("Number") or str(idx)).strip(),
                    "offer_code": offer_code,
                    "offer_name": caption,
                    "offer_unit": unit,
                    "offer_date": selling_date,
                    "company_name": cp_info["name"],
                    "inn": cp_info["inn"],
                    "offer_with_vat": opt_with_vat,
                    "offer_without_vat": opt_no_vat,
                    "estimate_without_vat": est_no_vat,
                    "link_files": link_files,
                    "is_winner": False,
                })

            # В ГРАНД-Смете победителем считается предложение с минимальной сметной ценой
            winner_offer = None
            valid_offers = [o for o in offers if o["estimate_without_vat"] > 0]
            if valid_offers:
                winner_offer = min(valid_offers, key=lambda o: o["estimate_without_vat"])
                winner_offer["is_winner"] = True

            items.append({
                "num": pos_num,
                "code": (winner_offer or {}).get("offer_code") or "",
                "name": pos_caption,
                "unit": pos_units or ((offers[0]["offer_unit"]) if offers else ""),
                "res_type": (pos.get("PositionType") or "").strip(),
                "offers_count": len(offers),
                "offers": offers,
                "winner_offer": winner_offer,
                "has_client_letter": False,
            })

        return {
            "doc_type": "КА",
            "source_format": "GrandSmeta",
            "filename": archive_filename,
            "short_num": loc_num,
            "full_num": loc_num,
            "name": obj_name or loc_num,
            "construction_name": const_name,
            "object_name": obj_name,
            "items": items,
        }, extracted_attachments

    return {
        "doc_type": "ЛСР",
        "source_format": "GrandSmeta",
        "filename": archive_filename,
        "short_num": loc_num,
        "full_num": loc_num,
        "name": obj_name or loc_num,
        "construction_name": const_name,
        "object_name": obj_name,
        "items": [],
    }, extracted_attachments
