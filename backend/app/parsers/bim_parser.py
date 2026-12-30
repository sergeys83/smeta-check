from pathlib import Path
from lxml import etree

_SAFE_XML_PARSER = etree.XMLParser(
    resolve_entities=False,
    no_network=True,
    dtd_validation=False,
    load_dtd=False,
    huge_tree=False,
)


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


def _flt(val: str | float | int | None) -> float:
    if val is None or val == "":
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def _first(node: etree._Element | None, tag: str) -> etree._Element | None:
    """Возвращает ТОЛЬКО прямой дочерний элемент с указанным local-name."""
    if node is None:
        return None
    res = node.xpath(f"./*[local-name()='{tag}']")
    return res[0] if res and isinstance(res[0], etree._Element) else None


def _extract_tdate(node: etree._Element | None) -> str:
    if node is None:
        return ""
    y = _txt(node, "./*[local-name()='Year']")
    m = _txt(node, "./*[local-name()='Month']")
    d = _txt(node, "./*[local-name()='Day']")
    if y and m and d:
        return f"{int(d):02d}.{int(m):02d}.{y}"
    if y and m:
        return f"{int(m):02d}.{y}"
    return (node.text or "").strip()


def _pair_prices(node: etree._Element | None) -> tuple[float, float]:
    """Читает (PriceBase, PriceCurrent) строго у прямых потомков узла."""
    if node is None:
        return 0.0, 0.0
    base = _flt(
        _txt(node, "./*[local-name()='PriceBase']")
        or _txt(node, "./*[local-name()='Base']")
    )
    cur = _flt(
        _txt(node, "./*[local-name()='PriceCurrent']")
        or _txt(node, "./*[local-name()='PriceCur']")
        or _txt(node, "./*[local-name()='Current']")
    )
    return base, cur


def _extract_coefs_full(node: etree._Element | None) -> tuple[list[dict], dict[str, float]]:
    """Извлекает список <Coefficients><Coefficient> и словарь <Coefficients><Final>."""
    rows: list[dict] = []
    finals: dict[str, float] = {}
    if node is None:
        return rows, finals

    for c in node.xpath("./*[local-name()='Coefficients']/*[local-name()='Coefficient']"):
        vals = []
        for v in c.xpath("./*[local-name()='Values']/*[local-name()='Value']"):
            vals.append({
                "target": _txt(v, "./*[local-name()='Target']"),
                "value": _flt(_txt(v, "./*[local-name()='CoefValue']")),
            })
        rows.append({
            "reason": _txt(c, "./*[local-name()='Reason']"),
            "name": _txt(c, "./*[local-name()='Name']"),
            "values": vals,
        })

    for v in node.xpath("./*[local-name()='Coefficients']/*[local-name()='Final']/*[local-name()='Values']/*[local-name()='Value']"):
        t = _txt(v, "./*[local-name()='Target']").strip()
        val = _flt(_txt(v, "./*[local-name()='CoefValue']"))
        if t and val > 0:
            finals[t] = val

    return rows, finals
def _extract_indices_full(node: etree._Element | None) -> tuple[list[dict], dict[str, float]]:
    """Извлекает применённые индексы из позиции (<Index>) для CALC-05."""
    if node is None:
        return [], {}

    indices_list: list[dict] = []
    indices_map: dict[str, float] = {}

    for idx_el in node.xpath(".//*[local-name()='Index']"):
        for v_el in idx_el.xpath("./*[local-name()='Values']/*[local-name()='Value'] | ./*[local-name()='Value']"):
            val = _flt(_txt(v_el, "./*[local-name()='Final']") or _txt(v_el, "./*[local-name()='Value']") or (v_el.text or "").strip())
            if val <= 0:
                continue
            idx_type = (_txt(v_el, "./*[local-name()='Target']") or _txt(idx_el, "./*[local-name()='Type']") or "").strip()
            indices_list.append({"type": idx_type, "value": val})
            low = idx_type.lower()
            if "оплат" in low or low in ("ot", "salary", "зп"):
                indices_map.setdefault("ot", val)
            elif "машин" in low or low in ("em", "machines", "эмм"):
                indices_map.setdefault("em", val)
            elif "материал" in low or low in ("mat", "materials"):
                indices_map.setdefault("mat", val)
            elif "оборудован" in low or low in ("equip", "equipment"):
                indices_map.setdefault("equip", val)
            elif "перевоз" in low or low in ("trans", "transport"):
                indices_map.setdefault("trans", val)
            else:
                indices_map.setdefault("single", val)

    return indices_list, indices_map


def _parse_bim_price_subblock(block: etree._Element | None) -> dict:
    """Разбирает один подблок итогов (Building / Mounting / Equipment / Other / Summary) без коллизий вложенных тегов."""
    if block is None:
        return {}

    tot_b, tot_c = _pair_prices(_first(block, "Total"))
    price_b, price_c = _pair_prices(_first(block, "Price"))
    dir_b, dir_c = _pair_prices(_first(block, "Direct"))

    ot_b, ot_c = _pair_prices(_first(block, "WorkersSalary"))
    otm_b, otm_c = _pair_prices(_first(block, "MachinistSalary"))
    otm_add_b, otm_add_c = _pair_prices(_first(block, "MachinistSalaryExtra"))
    fot_b, fot_c = _pair_prices(_first(block, "Salary"))

    nr_b, nr_c = _pair_prices(_first(block, "Overhead"))
    sp_b, sp_c = _pair_prices(_first(block, "Profit"))

    mach_node = _first(block, "MachinesTotal") or _first(block, "Machines")
    mach_b, mach_c = _pair_prices(mach_node)
    mach_detail = _first(block, "Machines")
    mach_idx = _flt(
        _txt(mach_detail, "./*[local-name()='PriceIndex']/*[local-name()='Final']")
        or _txt(mach_detail, "./*[local-name()='PriceIndex']/*[local-name()='Value']")
    )

    mat_node = _first(block, "Materials")
    mat_tot_b, mat_tot_c = _pair_prices(_first(mat_node, "Total"))
    if mat_tot_b == 0.0 and mat_tot_c == 0.0:
        mat_tot_b, mat_tot_c = _pair_prices(mat_node)
    mat_price_node = _first(mat_node, "Price")
    mat_only_b, mat_only_c = _pair_prices(mat_price_node)
    mat_tr_b, mat_tr_c = _pair_prices(_first(mat_node, "Transport"))
    mat_idx = _flt(
        _txt(mat_price_node, "./*[local-name()='PriceIndex']/*[local-name()='Final']")
        or _txt(mat_price_node, "./*[local-name()='PriceIndex']/*[local-name()='Value']")
    )

    eq_node = _first(block, "Equipment")
    eq_tot_b, eq_tot_c = _pair_prices(_first(eq_node, "Total"))
    if eq_tot_b == 0.0 and eq_tot_c == 0.0:
        eq_tot_b, eq_tot_c = _pair_prices(eq_node)
    eq_price_node = _first(eq_node, "Price")
    eq_idx = _flt(
        _txt(eq_price_node, "./*[local-name()='PriceIndex']/*[local-name()='Final']")
        or _txt(eq_price_node, "./*[local-name()='PriceIndex']/*[local-name()='Value']")
    )

    trans_node = _first(block, "Transport")
    has_trans_tag = trans_node is not None
    trans_b, trans_c = _pair_prices(trans_node)
    trans_add_b, trans_add_c = _pair_prices(_first(block, "TransportAdd"))

    tc_mat_b, tc_mat_c = _pair_prices(_first(block, "MaterialsTC"))
    tc_eq_b, tc_eq_c = _pair_prices(_first(block, "EquipmentTC"))
    no_tr_b, no_tr_c = _pair_prices(_first(block, "TotalWithoutTransport"))
    other_b, other_c = _pair_prices(_first(block, "OtherTotal") or _first(block, "Other"))

    return {
        "total_base": tot_b, "total_cur": tot_c,
        "price_base": price_b, "price_cur": price_c,
        "direct_base": dir_b, "direct_cur": dir_c,
        "ot_base": ot_b, "ot_cur": ot_c,
        "otm_base": otm_b, "otm_cur": otm_c,
        "otm_surcharge_base": otm_add_b, "otm_surcharge_cur": otm_add_c,
        "fot_base": fot_b, "fot_cur": fot_c,
        "nr_base": nr_b, "nr_cur": nr_c,
        "sp_base": sp_b, "sp_cur": sp_c,
        "mach_base": mach_b, "mach_cur": mach_c, "mach_index": mach_idx,
        "mat_base": mat_tot_b, "mat_cur": mat_tot_c,
        "mat_only_base": mat_only_b, "mat_only_cur": mat_only_c,
        "mat_embedded_trans_base": mat_tr_b, "mat_embedded_trans_cur": mat_tr_c,
        "mat_index": mat_idx,
        "equip_base": eq_tot_b, "equip_cur": eq_tot_c, "equip_index": eq_idx,
        "trans_base": trans_b, "trans_cur": trans_c, "has_trans_tag": has_trans_tag,
        "trans_add_base": trans_add_b, "trans_add_cur": trans_add_c,
        "tc_mat_base": tc_mat_b, "tc_mat_cur": tc_mat_c,
        "tc_equip_base": tc_eq_b, "tc_equip_cur": tc_eq_c,
        "no_trans_base": no_tr_b, "no_trans_cur": no_tr_c,
        "other_base": other_b, "other_cur": other_c,
        "zt": _flt(_txt(block, "./*[local-name()='LaborCosts']")),
        "ztm": _flt(_txt(block, "./*[local-name()='MachinistLaborCosts']")),
    }
def _parse_bim_price_container(container: etree._Element | None) -> dict:
    """Разбирает <EstimatePrice> или <SectionPrice> целиком с разбивкой по видам работ."""
    if container is None:
        return {}

    blocks = {}
    for tag, key in (
        ("Building", "building"),
        ("Mounting", "mounting"),
        ("Equipment", "equipment"),
        ("OtherWorks", "other"),
        ("Summary", "summary"),
    ):
        node = _first(container, tag)
        if node is not None:
            blocks[key] = _parse_bim_price_subblock(node)

    summary = blocks.get("summary") or _parse_bim_price_subblock(container)
    tot_b, tot_c = _pair_prices(_first(container, "Total"))
    if tot_b == 0.0:
        tot_b = summary.get("total_base", 0.0)
    if tot_c == 0.0:
        tot_c = summary.get("total_cur", 0.0)

    bld = blocks.get("building", {})
    mnt = blocks.get("mounting", {})
    eqp = blocks.get("equipment", {})
    oth = blocks.get("other", {})

    mach_idx = summary.get("mach_index") or bld.get("mach_index") or mnt.get("mach_index") or 0.0
    mat_idx = summary.get("mat_index") or bld.get("mat_index") or mnt.get("mat_index") or 0.0
    equip_idx = summary.get("equip_index") or eqp.get("equip_index") or 0.0

    other_b = summary.get("other_base") or oth.get("total_base") or _pair_prices(_first(container, "OtherTotal") or _first(container, "Other"))[0]
    other_c = summary.get("other_cur") or oth.get("total_cur") or _pair_prices(_first(container, "OtherTotal") or _first(container, "Other"))[1]
    idle_b, idle_c = _pair_prices(_first(container, "Idle"))
    load_b, load_c = _pair_prices(_first(container, "UnderLoad") or _first(container, "Load"))

    return {
        **summary,
        "blocks": blocks,
        "total_base": tot_b, "total_cur": tot_c,
        "building_base": bld.get("total_base", 0.0), "building_cur": bld.get("total_cur", 0.0),
        "mounting_base": mnt.get("total_base", 0.0), "mounting_cur": mnt.get("total_cur", 0.0),
        "equip_base": eqp.get("total_base", 0.0) or summary.get("equip_base", 0.0),
        "equip_cur": eqp.get("total_cur", 0.0) or summary.get("equip_cur", 0.0),
        "other_base": other_b, "other_cur": other_c,
        "idle_base": idle_b, "idle_cur": idle_c,
        "load_base": load_b, "load_cur": load_c,
        "mach_index": mach_idx, "mat_index": mat_idx, "equip_index": equip_idx,
    }


def _parse_nested_transports(parent: etree._Element) -> list[dict]:
    """Извлекает вложенные <Transport> внутри материала или оборудования."""
    out = []
    for tr in parent.xpath("./*[local-name()='Transport']"):
        idx_val = _flt(
            _txt(tr, "./*[local-name()='Index']/*[local-name()='Value']/*[local-name()='Final']")
            or _txt(tr, "./*[local-name()='Index']/*[local-name()='Value']/*[local-name()='Value']")
        )
        out.append({
            "num": _txt(tr, "./*[local-name()='Num']"),
            "prefix": _txt(tr, "./*[local-name()='Prefix']"),
            "code": _txt(tr, "./*[local-name()='Code']"),
            "name": _txt(tr, "./*[local-name()='Name']"),
            "unit": _txt(tr, "./*[local-name()='Unit']"),
            "qty": _flt(_txt(tr, "./*[local-name()='ConsumptionTotal']") or _txt(tr, "./*[local-name()='Consumption']")),
            "price_base_unit": _flt(_txt(tr, "./*[local-name()='PricePerUnitBase']")),
            "total_base": _flt(_txt(tr, "./*[local-name()='PriceTotalBase']")),
            "total_cur": _flt(_txt(tr, "./*[local-name()='PriceTotalCur']")),
            "index": idx_val,
        })
    return out


def _parse_bim_item(
    item: etree._Element,
    idx: int,
    sec_num: str,
    sec_name: str,
    parent_work_qty: float = 0.0,
) -> dict | None:
    """Разбирает одну позицию Item сметы БИМ 3.01 с полной совместимостью со всеми правилами."""
    work_type = _txt(item, "./*[local-name()='WorkType']")
    summary_type = _txt(item, "./*[local-name()='SummaryType']")
    industry = _txt(item, "./*[local-name()='Industry']")
    amendments = _flt(_txt(item, "./*[local-name()='Amendments']"))

    vor_links = []
    for qtf in item.xpath("./*[local-name()='QTF']"):
        f_name = _txt(qtf, "./*[local-name()='FileNameQTF']")
        nums = [n.text.strip() for n in qtf.xpath("./*[local-name()='NumQTF']") if n.text and n.text.strip()]
        for p in (nums or [""]):
            vor_links.append({"file": f_name, "pos": p})

    has_unlinked_refined = False
    for res in item.xpath(".//*[local-name()='Material' or local-name()='Equipment' or local-name()='Machine']"):
        if _txt(res, "./*[local-name()='Code']").startswith("ТЦ_") and not res.xpath("./*[local-name()='LinkResource']"):
            has_unlinked_refined = True

    item_tot_b = _flt(_txt(item, "./*[local-name()='Totals']/*[local-name()='Base']"))
    item_tot_c = _flt(_txt(item, "./*[local-name()='Totals']/*[local-name()='Current']"))
    indices_list, indices_map = _extract_indices_full(item)
    single_index = indices_map.get("single", 0.0) or _flt(_txt(item, "./*[local-name()='Index']"))
    # 1. РАСЦЕНКА (Cost)
    cost = _first(item, "Cost")
    if cost is not None:
        prefix = _txt(cost, "./*[local-name()='Prefix']")
        raw_code = _txt(cost, "./*[local-name()='Code']")
        pu_base = _first(_first(cost, "PerUnit"), "Base")
        pu_nat = _first(_first(cost, "PerUnit"), "Natural")
        tot_base_n = _first(_first(cost, "Totals"), "Base")
        tot_cur_n = _first(_first(cost, "Totals"), "Current")
        tot_nat_n = _first(_first(cost, "Totals"), "Natural")

        ovh_n = _first(item, "Overheads")
        if ovh_n is None:
            ovh_n = _first(item, "Overhead")
        prf_n = _first(item, "Profits")
        if prf_n is None:
            prf_n = _first(item, "Profit")

        def _coef_reasons(n: etree._Element | None) -> str:
            if n is None:
                return ""
            return ",".join(
                r for r in (_txt(c, "./*[local-name()='Reason']") for c in n.xpath("./*[local-name()='Coefficients']/*[local-name()='Coefficient']"))
                if r
            )

        nr_b = _flt(_txt(ovh_n, "./*[local-name()='PriceBase']"))
        nr_c = _flt(_txt(ovh_n, "./*[local-name()='PriceCur']"))
        sp_b = _flt(_txt(prf_n, "./*[local-name()='PriceBase']"))
        sp_c = _flt(_txt(prf_n, "./*[local-name()='PriceCur']"))

        dir_b = _flt(_txt(tot_base_n, "./*[local-name()='Direct']"))
        ot_b = _flt(_txt(tot_base_n, "./*[local-name()='WorkersSalary']"))
        ot_c = _flt(_txt(tot_cur_n, "./*[local-name()='WorkersSalary']"))
        otm_b = _flt(_txt(tot_base_n, "./*[local-name()='MachinistSalary']"))
        otm_c = _flt(_txt(tot_cur_n, "./*[local-name()='MachinistSalary']"))
        em_b = _flt(_txt(tot_base_n, "./*[local-name()='Machines']"))
        em_c = _flt(_txt(tot_cur_n, "./*[local-name()='Machines']"))
        mat_b = _flt(_txt(tot_base_n, "./*[local-name()='Materials']"))
        mat_c = _flt(_txt(tot_cur_n, "./*[local-name()='Materials']"))

        cost_coef_rows, cost_final_coefs = _extract_coefs_full(cost)

        all_resources = []
        machinist_surcharges = []
        res_triples = (
            [(n, "internal") for n in cost.xpath("./*[local-name()='ResourcesInternal']/*")]
            + [(n, "open") for n in cost.xpath("./*[local-name()='Resources']/*")]
            + [(n, "item") for n in item.xpath("./*[local-name()='Resources']/*")]
        )
        for res_container, origin in res_triples:
            r_tag = etree.QName(res_container).localname
            if r_tag not in ("Worker", "Machine", "Material", "Equipment", "Transport"):
                continue

            nested_tr = _parse_nested_transports(res_container)
            r_pref = _txt(res_container, "./*[local-name()='Prefix']")
            r_code = _txt(res_container, "./*[local-name()='Code']")
            r_full = f"{r_pref}-{r_code}" if r_pref and r_code and not r_code.startswith(r_pref) else (r_code or r_pref)
            r_tot_b = _flt(_txt(res_container, "./*[local-name()='PriceTotalBase']"))
            r_tot_c = _flt(_txt(res_container, "./*[local-name()='PriceTotalCur']"))
            r_coef_rows, r_final_coefs = _extract_coefs_full(res_container)
            c_price = r_final_coefs.get("Стоимость", 1.0)
            c_qty = r_final_coefs.get("Расход", 1.0)
            is_unacc = origin in ("open", "item")
            is_refined = origin == "item"

            if is_refined and r_tag == "Machine":
                machinist_surcharges.append({
                    "name": _txt(res_container, "./*[local-name()='Name']"),
                    "coeff": c_price if c_price != 1.0 else 0.0,
                    "total_base": r_tot_b,
                    "total_cur": r_tot_c,
                    "total": r_tot_c or r_tot_b,
                })

            all_resources.append({
                "res_type": r_tag,
                "num": _txt(res_container, "./*[local-name()='Num']"),
                "prefix": r_pref,
                "raw_code": r_code,
                "code": r_full,
                "name": _txt(res_container, "./*[local-name()='Name']"),
                "unit": _txt(res_container, "./*[local-name()='Unit']"),
                "qty_per_unit": _flt(_txt(res_container, "./*[local-name()='Consumption']")),
                "norm_qty": _flt(_txt(res_container, "./*[local-name()='Consumption']")),
                "qty": _flt(_txt(res_container, "./*[local-name()='ConsumptionTotal']") or _txt(res_container, "./*[local-name()='Consumption']")),
                "price_base_unit": _flt(_txt(res_container, "./*[local-name()='PricePerUnitBase']")),
                "price_cur_unit": _flt(_txt(res_container, "./*[local-name()='PricePerUnitCur']")),
                "coeff_val": c_price,
                "coeff_price": c_price,
                "coeff_qty": c_qty,
                "total_base": r_tot_b,
                "total_cur": r_tot_c,
                "index": _flt(
                    _txt(res_container, "./*[local-name()='Index']/*[local-name()='Value']/*[local-name()='Final']")
                    or _txt(res_container, "./*[local-name()='Index']/*[local-name()='Value']/*[local-name()='Value']")
                ),
                "transport_base": round(sum(x["total_base"] for x in nested_tr), 2),
                "transport_cur": round(sum(x["total_cur"] for x in nested_tr), 2),
                "is_unaccounted": is_unacc,
                "is_refined_override": is_refined,
                "id_resource": _txt(res_container, "./*[local-name()='IDResource']"),
                "id_resource_link": _txt(res_container, "./*[local-name()='LinkResource']/*[local-name()='IDResourceLink']"),
                "linked_item_num": _txt(res_container, "./*[local-name()='LinkResource']/*[local-name()='Num']"),
                "coef_rows": r_coef_rows,
                "final_coefs": r_final_coefs,
            })

        qty_val = _flt(_txt(cost, "./*[local-name()='QuantityTotal']") or _txt(cost, "./*[local-name()='Quantity']"))
        if item_tot_b == 0.0:
            item_tot_b = round(dir_b + nr_b + sp_b, 2)

        nr_obj = {
            "code": _txt(ovh_n, "./*[local-name()='Code']") or _txt(ovh_n, "./*[local-name()='Reason']"),
            "name": _txt(ovh_n, "./*[local-name()='Name']"),
            "target": _txt(ovh_n, "./*[local-name()='Target']") or "ФОТ",
            "rate": _flt(_txt(ovh_n, "./*[local-name()='ValueTotal']") or _txt(ovh_n, "./*[local-name()='Value']")),
            "base_rate": _flt(_txt(ovh_n, "./*[local-name()='Value']")),
            "value_base": nr_b,
            "value_cur": nr_c,
            "coeff_reasons": _coef_reasons(ovh_n),
        } if ovh_n is not None else None

        sp_obj = {
            "code": _txt(prf_n, "./*[local-name()='Code']") or _txt(prf_n, "./*[local-name()='Reason']"),
            "name": _txt(prf_n, "./*[local-name()='Name']"),
            "target": _txt(prf_n, "./*[local-name()='Target']") or "ФОТ",
            "rate": _flt(_txt(prf_n, "./*[local-name()='ValueTotal']") or _txt(prf_n, "./*[local-name()='Value']")),
            "base_rate": _flt(_txt(prf_n, "./*[local-name()='Value']")),
            "value_base": sp_b,
            "value_cur": sp_c,
            "coeff_reasons": _coef_reasons(prf_n),
        } if prf_n is not None else None

        return {
            "item_kind": "work",
            "is_work": True,
            "res_type": "Work",
            "num": _txt(cost, "./*[local-name()='Num']", str(idx)),
            "section_num": sec_num,
            "section_name": sec_name,
            "prefix": prefix,
            "raw_code": raw_code,
            "code": f"{prefix} {raw_code}".strip(),
            "name": _txt(cost, "./*[local-name()='Name']"),
            "unit": _txt(cost, "./*[local-name()='Unit']"),
            "qty": qty_val,
            "qty_unit": _flt(_txt(cost, "./*[local-name()='Quantity']")),
            "qty_formula": _txt(cost, "./*[local-name()='QuantityFormula']"),
            "work_type": work_type,
            "summary_type": summary_type,
            "industry": industry,
            "amendments": amendments,
            "unit_pz": _flt(_txt(pu_base, "./*[local-name()='Direct']")),
            "unit_ot": _flt(_txt(pu_base, "./*[local-name()='WorkersSalary']")),
            "unit_otm": _flt(_txt(pu_base, "./*[local-name()='MachinistSalary']")),
            "unit_em": _flt(_txt(pu_base, "./*[local-name()='Machines']")),
            "unit_mat": _flt(_txt(pu_base, "./*[local-name()='Materials']")),
            "unit_zt": _flt(_txt(pu_nat, "./*[local-name()='LaborCosts']")),
            "unit_ztm": _flt(_txt(pu_nat, "./*[local-name()='MachinistLaborCosts']")),
            "zt": _flt(_txt(tot_nat_n, "./*[local-name()='LaborCosts']")),
            "ztm": _flt(_txt(tot_nat_n, "./*[local-name()='MachinistLaborCosts']")),
            "direct_base": dir_b,
            "direct_cur": _flt(_txt(tot_cur_n, "./*[local-name()='Direct']")),
            "ot_base": ot_b, "ot_cur": ot_c,
            "otm_base": otm_b, "otm_cur": otm_c,
            "em_base": em_b, "em_cur": em_c,
            "mat_base": mat_b, "mat_cur": mat_c,
            "fot_base": _flt(_txt(tot_base_n, "./*[local-name()='Salary']")),
            "fot_cur": _flt(_txt(tot_cur_n, "./*[local-name()='Salary']")),
            "nr_base": nr_b, "nr_cur": nr_c,
            "sp_base": sp_b, "sp_cur": sp_c,
            "total_base": item_tot_b,
            "total_cur": item_tot_c,
            "indices": indices_list,
            "indices_map": indices_map,
            "index_val": single_index,
            "coef_rows": cost_coef_rows,
            "final_coefs": cost_final_coefs,
            "machinist_surcharges": machinist_surcharges,
            "nr": nr_obj,
            "sp": sp_obj,
            "resources": all_resources,
            "vor_links": vor_links,
            "has_unlinked_refined": has_unlinked_refined,
            "idle_percent": _flt(_txt(item, "./*[local-name()='IdlePercent']")),
            "load_percent": _flt(_txt(item, "./*[local-name()='LoadPercent']")),
        }

       # 2. РЕСУРСНАЯ ПОЗИЦИЯ
    for tag in ("Material", "Equipment", "Transport", "Machine", "Other"):
        res_n = _first(item, tag)
        if res_n is None:
            continue

        prefix = _txt(res_n, "./*[local-name()='Prefix']")
        raw_code = _txt(res_n, "./*[local-name()='Code']")
        full_code = (
            f"{prefix}-{raw_code}"
            if prefix and raw_code and not raw_code.startswith(prefix)
            else (raw_code or prefix)
        )

        price_b = _flt(_txt(res_n, "./*[local-name()='PriceTotalBase']"))
        price_c = _flt(_txt(res_n, "./*[local-name()='PriceTotalCur']"))
        nested_tr = _parse_nested_transports(res_n)
        tr_b = round(sum(x["total_base"] for x in nested_tr), 2)
        tr_c = round(sum(x["total_cur"] for x in nested_tr), 2)

        res_coef_rows, res_final_coefs = _extract_coefs_full(res_n)
        if not res_coef_rows:
            res_coef_rows, res_final_coefs = _extract_coefs_full(item)
        c_price = res_final_coefs.get("Стоимость", 1.0)
        c_qty = res_final_coefs.get("Расход", 1.0)

        idx_val = _flt(
            _txt(res_n, "./*[local-name()='Index']/*[local-name()='Value']/*[local-name()='Final']")
            or _txt(res_n, "./*[local-name()='Index']/*[local-name()='Value']/*[local-name()='Value']")
        ) or single_index

        id_res_link = (
            _txt(res_n, "./*[local-name()='LinkResource']/*[local-name()='IDResourceLink']")
            or _txt(item, "./*[local-name()='LinkResource']/*[local-name()='IDResourceLink']")
        )
        linked_item_num = (
            _txt(res_n, "./*[local-name()='LinkResource']/*[local-name()='Num']")
            or _txt(item, "./*[local-name()='LinkResource']/*[local-name()='Num']")
        )

        return {
            "item_kind": tag.lower(),
            "is_work": False,
            "res_type": tag,
            "num": _txt(res_n, "./*[local-name()='Num']", str(idx)),
            "section_num": sec_num,
            "section_name": sec_name,
            "prefix": prefix,
            "raw_code": raw_code,
            "code": full_code,
            "name": _txt(res_n, "./*[local-name()='Name']"),
            "unit": _txt(res_n, "./*[local-name()='Unit']"),
            "work_qty": parent_work_qty if id_res_link else 0.0,
            "qty": _flt(
                _txt(res_n, "./*[local-name()='ConsumptionTotal']")
                or _txt(res_n, "./*[local-name()='Consumption']")
                or _txt(res_n, "./*[local-name()='Quantity']")
            ),
            "qty_per_unit": _flt(
                _txt(res_n, "./*[local-name()='Consumption']")
                or _txt(res_n, "./*[local-name()='Quantity']")
            ),
            "qty_formula": _txt(item, "./*[local-name()='QuantityFormula']"),
            "price_base_unit": _flt(_txt(res_n, "./*[local-name()='PricePerUnitBase']")),
            "price_cur_unit": _flt(_txt(res_n, "./*[local-name()='PricePerUnitCur']")),
            "coeff_val": c_price,
            "coeff_price": c_price,
            "coeff_qty": c_qty,
            "work_type": work_type,
            "summary_type": summary_type,
            "industry": industry,
            "total_base": price_b,
            "total_cur": price_c,
            "transport_base": tr_b,
            "transport_cur": tr_c,
            "nested_transports": nested_tr,
            "item_total_base": item_tot_b or round(price_b + tr_b, 2),
            "item_total_cur": item_tot_c or round(price_c + tr_c, 2),
            "index": idx_val,
            "index_val": idx_val,
            "indices": indices_list,
            "indices_map": indices_map,
            "id_resource": _txt(res_n, "./*[local-name()='IDResource']"),
            "id_resource_link": id_res_link,
            "linked_item_num": linked_item_num,
            "vor_links": vor_links,
            "has_unlinked_refined": has_unlinked_refined,
            "resources": [],
            "coef_rows": res_coef_rows,
            "final_coefs": res_final_coefs,
        }

    return None


def parse_bim_lsr(filename: str, xml_bytes: bytes) -> dict:
    """Полный специализированный парсер локальной сметы БИМ (LocalEstimateBaseIndexMethod-3_01.xsd)."""
    root = etree.fromstring(xml_bytes, parser=_SAFE_XML_PARSER)
    obj = _first(root, "Object")
    est = _first(obj, "Estimate") if obj is not None else _first(root, "Estimate")

    full_num = (
        _txt(est, "./*[local-name()='Num']")
        or _txt(root, "./*[local-name()='Num']")
        or Path(filename).stem
    )
    est_price = _parse_bim_price_container(_first(est, "EstimatePrice"))

    sections = []
    all_items = []
    global_idx = 0

    sec_container = _first(est, "Sections")
    sec_nodes = (
        sec_container.xpath("./*[local-name()='Section']")
        if sec_container is not None
        else root.xpath(".//*[local-name()='Section']")
    )

    for s_idx, sec_node in enumerate(sec_nodes, start=1):
        sec_num = _txt(sec_node, "./*[local-name()='Code']") or _txt(sec_node, "./*[local-name()='Num']", str(s_idx))
        sec_name = _txt(sec_node, "./*[local-name()='Name']", f"Раздел {sec_num}")
        sec_price = _parse_bim_price_container(_first(sec_node, "SectionPrice"))
        sec_items = []
        last_work_qty = 0.0

        items_container = _first(sec_node, "Items")
        item_nodes = items_container.xpath("./*[local-name()='Item']") if items_container is not None else []
        for item_el in item_nodes:
            global_idx += 1
            parsed = _parse_bim_item(
                item_el,
                global_idx,
                sec_num=sec_num,
                sec_name=sec_name,
                parent_work_qty=last_work_qty,
            )
            if parsed is not None:
                if parsed.get("is_work"):
                    last_work_qty = _flt(parsed.get("qty"))
                sec_items.append(parsed)
                all_items.append(parsed)

        sections.append({
            "num": sec_num,
            "name": sec_name,
            "totals": sec_price,
            **sec_price,
            "items": sec_items,
        })

    costs = {
        "total_rub": est_price.get("total_cur", 0.0),
        "total_base_rub": est_price.get("total_base", 0.0),
        "building_rub": est_price.get("building_cur", 0.0),
        "building_base_rub": est_price.get("building_base", 0.0),
        "mounting_rub": est_price.get("mounting_cur", 0.0),
        "mounting_base_rub": est_price.get("mounting_base", 0.0),
        "equipment_rub": est_price.get("equip_cur", 0.0),
        "equipment_base_rub": est_price.get("equip_base", 0.0),
        "other_rub": est_price.get("other_cur", 0.0),
        "other_base_rub": est_price.get("other_base", 0.0),
        "direct_base_rub": est_price.get("direct_base", 0.0),
        "direct_rub": est_price.get("direct_cur", 0.0),
        "ot_base_rub": est_price.get("ot_base", 0.0),
        "ot_rub": est_price.get("ot_cur", 0.0),
        "otm_base_rub": est_price.get("otm_base", 0.0),
        "otm_rub": est_price.get("otm_cur", 0.0),
        "fot_base_rub": est_price.get("fot_base", 0.0),
        "fot_rub": est_price.get("fot_cur", 0.0),
        "mach_base_rub": est_price.get("mach_base", 0.0),
        "mach_rub": est_price.get("mach_cur", 0.0),
        "mat_base_rub": est_price.get("mat_base", 0.0),
        "mat_rub": est_price.get("mat_cur", 0.0),
        "nr_base_rub": est_price.get("nr_base", 0.0),
        "nr_rub": est_price.get("nr_cur", 0.0),
        "sp_base_rub": est_price.get("sp_base", 0.0),
        "sp_rub": est_price.get("sp_cur", 0.0),
        "trans_base_rub": est_price.get("trans_base", 0.0),
        "transport_rub": est_price.get("trans_cur", 0.0),
        "has_trans_tag": est_price.get("has_trans_tag", False),
        "zt_total": est_price.get("zt", 0.0),
        "ztm_total": est_price.get("ztm", 0.0),
        "mach_index": est_price.get("mach_index", 0.0),
        "mat_index": est_price.get("mat_index", 0.0),
        "equip_index": est_price.get("equip_index", 0.0),
    }

    return {
        "doc_type": "ЛСР",
        "method": "БИМ",
        "filename": filename,
        "full_num": full_num,
        "name": _txt(est, "./*[local-name()='Name']"),
        "construction_name": _txt(root, "./*[local-name()='Name']"),
        "object_name": _txt(obj, "./*[local-name()='Name']"),
        "date": _extract_tdate(_first(est, "Date")),
        "costs": costs,
        **{k: v for k, v in costs.items() if k.endswith("_rub")},
        "estimate_price": est_price,
        "sections": sections,
        "items": all_items,
    }
