import io
import re
import zipfile
from app.parsers.grand_parser import is_grandsmeta_xml, parse_grandsmeta_xml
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


def _find_first(node: etree._Element | None, xpath: str) -> etree._Element | None:
    """Аналог Element.find, но через xpath — поддерживает предикат [local-name()='X'].

    Element.find использует ограниченный ElementPath, который не принимает
    предикаты вида [local-name()='Tag']; единственный надёжный способ —
    полный xpath через Element.xpath().
    """
    if node is None:
        return None
    res = node.xpath(xpath)
    if not res or not isinstance(res[0], etree._Element):
        return None
    return res[0]


def _short_num(raw_num: str, filename: str) -> str:
    """Извлекает короткий номер сметы вида 01-02-01 или 01-02."""
    for src in (raw_num, filename):
        m = re.search(r"(\d{2}-\d{2}(?:-\d{2})?)", src)
        if m:
            return m.group(1)
    return raw_num.strip()


def _get_tag_value(parent: etree._Element | None, tag_name: str, price_kind: str = "current", allow_plain_for_base: bool = False) -> float:
    if parent is None:
        return 0.0
    price_tag = "PriceBase" if price_kind == "base" else "PriceCurrent"
    nodes = parent.xpath(f".//*[local-name()='{tag_name}']")
    for node in nodes:
        bim_total = node.xpath(f"./*[local-name()='Total']/*[local-name()='{price_tag}']/text()")
        if bim_total and bim_total[0].strip():
            return _flt(bim_total[0])

        bim_direct = node.xpath(f"./*[local-name()='{price_tag}']/text()")
        if bim_direct and bim_direct[0].strip():
            return _flt(bim_direct[0])

        if price_kind == "base" and not allow_plain_for_base:
            continue

        total_child = node.xpath("./*[local-name()='Total']/text()")
        if total_child and total_child[0].strip():
            return _flt(total_child[0])

        if node.text and node.text.strip():
            return _flt(node.text)
    return 0.0



def _extract_item_indices(node: etree._Element | None) -> tuple[list[dict], dict[str, float]]:
    """
    Извлекает применённые индексы из позиции (<Indexes>/<Index> или <Index>)
    для проверок CALC-05-01 .. CALC-05-12.
    """
    if node is None:
        return [], {}

    indices_list: list[dict] = []
    indices_map: dict[str, float] = {}

    for idx_el in node.xpath(".//*[local-name()='Index']"):
        val = _flt(
            _txt(idx_el, "./*[local-name()='Value']")
            or _txt(idx_el, "./*[local-name()='IndexValue']")
            or (idx_el.text or "").strip()
        )
        if val <= 0:
            continue

        idx_type = (
            _txt(idx_el, "./*[local-name()='Type']")
            or _txt(idx_el, "./*[local-name()='Target']")
            or _txt(idx_el, "./*[local-name()='Name']")
            or idx_el.get("type")
            or idx_el.get("target")
            or ""
        ).strip()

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
        elif "смр" in low or low in ("smr", "total"):
            indices_map.setdefault("smr", val)
        else:
            indices_map.setdefault("single", val)

    return indices_list, indices_map


def _extract_tdate(node: etree._Element | None) -> str:
    """Извлекает дату из TDate (<Year><Month><Day>) или строкового значения."""
    if node is None:
        return ""
    y = _txt(node, "./*[local-name()='Year']")
    m = _txt(node, "./*[local-name()='Month']")
    d = _txt(node, "./*[local-name()='Day']")
    if y and m and d:
        return f"{int(d):02d}.{int(m):02d}.{y}"
    if y and m:
        return f"{int(m):02d}.{y}"
    if node.text and node.text.strip():
        return node.text.strip()
    return ""


def _extract_lsr_costs(root: etree._Element) -> dict:
    """Извлекает итоги ЛСР (БИМ и РИМ 3.01) в базисном и текущем уровнях цен."""
    price_nodes = root.xpath(".//*[local-name()='EstimatePrice']")
    price_block = price_nodes[0] if price_nodes else root
    summary_nodes = price_block.xpath("./*[local-name()='Summary']")
    summary_block = summary_nodes[0] if summary_nodes else price_block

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

    def _pair_any(tags: tuple[str, ...], kind: str, target: etree._Element | None = None) -> float:
        blk = target if target is not None else summary_block
        alt_tag = "Base" if kind == "base" else "Current"
        for t in tags:
            v = _get_tag_value(blk, t, kind)
            if v != 0.0:
                return v
            for n in blk.xpath(f".//*[local-name()='{t}']"):
                va = _flt(_txt(n, f"./*[local-name()='{alt_tag}']"))
                if va != 0.0:
                    return va
        return 0.0

    total_cur_rub = _get_block_total("current")
    total_base_rub = _get_block_total("base")

    building_cur_rub = _get_tag_value(price_block, "Building", "current")
    mounting_cur_rub = _get_tag_value(price_block, "Mounting", "current")
    equipment_cur_rub = _get_tag_value(price_block, "Equipment", "current")
    other_cur_rub = (
        _get_tag_value(price_block, "OtherTotal", "current")
        or _get_tag_value(price_block, "Other", "current")
    )

    building_base_rub = _get_tag_value(price_block, "Building", "base")
    mounting_base_rub = _get_tag_value(price_block, "Mounting", "base")
    equipment_base_rub = _get_tag_value(price_block, "Equipment", "base")
    other_base_rub = (
        _get_tag_value(price_block, "OtherTotal", "base")
        or _get_tag_value(price_block, "Other", "base")
    )

    idle_cur_rub = _get_tag_value(price_block, "Idle", "current") or _get_tag_value(root, "Idle", "current")
    idle_base_rub = _get_tag_value(price_block, "Idle", "base") or _get_tag_value(root, "Idle", "base")
    load_cur_rub = _get_tag_value(price_block, "UnderLoad", "current") or _get_tag_value(price_block, "Load", "current")

    no_trans_base = _pair_any(("TotalWithoutTransport", "WithoutTransport"), "base")
    no_trans_cur = _pair_any(("TotalWithoutTransport", "WithoutTransport"), "current")

    mat_base = _pair_any(("Materials",), "base")
    mat_cur = _pair_any(("Materials",), "current")

    tc_mat_base = _pair_any(("MaterialsTC", "TCMaterials"), "base")
    tc_mat_cur = _pair_any(("MaterialsTC", "TCMaterials"), "current")

    tc_equip_base = _pair_any(("EquipmentTC", "TCEquipment"), "base")
    tc_equip_cur = _pair_any(("EquipmentTC", "TCEquipment"), "current")

    mach_base = _pair_any(("MachinesTotal", "Machines"), "base")
    mach_cur = _pair_any(("MachinesTotal", "Machines"), "current")

    otm_surcharge_base = _pair_any(("MachinistSalaryExtra", "SalaryMachAdd", "MachinistsSurcharge"), "base")
    otm_surcharge_cur = _pair_any(("MachinistSalaryExtra", "SalaryMachAdd", "MachinistsSurcharge"), "current")

    nr_base = _pair_any(("Overhead", "Overheads"), "base")
    nr_cur = _pair_any(("Overhead", "Overheads"), "current")

    otm_base = _pair_any(("MachinistSalary", "SalaryMach", "MachinistsSalary"), "base")
    otm_cur = _pair_any(("MachinistSalary", "SalaryMach", "MachinistsSalary"), "current")

    ot_base = _pair_any(("WorkersSalary",), "base")
    ot_cur = _pair_any(("WorkersSalary",), "current")

    direct_base = _pair_any(("Direct",), "base")
    direct_cur = _pair_any(("Direct",), "current")

    sp_base = _pair_any(("Profit", "Profits"), "base")
    sp_cur = _pair_any(("Profit", "Profits"), "current")

    trans_base = _pair_any(("TransportTotal", "Transport", "Transportation"), "base")
    trans_cur = _pair_any(("TransportTotal", "Transport", "Transportation"), "current")

    fot_base = _pair_any(("Salary", "FOT", "WageFund"), "base")
    fot_cur = _pair_any(("Salary", "FOT", "WageFund"), "current")

    zt_total = _flt(
        _txt(summary_block, "./*[local-name()='LaborCosts']")
        or _txt(price_block, ".//*[local-name()='Labor']/*[local-name()='Workers']")
    )
    ztm_total = _flt(
        _txt(summary_block, "./*[local-name()='MachinistLaborCosts']")
        or _txt(price_block, ".//*[local-name()='Labor']/*[local-name()='Machinists']")
    )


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
        "total_rub": round(total_cur_rub, 2),
        "building_rub": round(building_cur_rub, 2),
        "mounting_rub": round(mounting_cur_rub, 2),
        "equipment_rub": round(equipment_cur_rub, 2),
        "other_rub": round(other_cur_rub, 2),
        "idle_total_rub": round(idle_cur_rub, 2),
        "load_total_rub": round(load_cur_rub, 2),
        "total_base_rub": round(total_base_rub, 2),
        "building_base_rub": round(building_base_rub, 2),
        "mounting_base_rub": round(mounting_base_rub, 2),
        "equipment_base_rub": round(equipment_base_rub, 2),
        "other_base_rub": round(other_base_rub, 2),
        "idle_total_base_rub": round(idle_base_rub, 2),
        "total_without_transport_base_rub": round(no_trans_base, 2),
        "total_without_transport_rub": round(no_trans_cur, 2),
        "mat_base_rub": round(mat_base, 2),
        "mat_rub": round(mat_cur, 2),
        "tc_mat_base_rub": round(tc_mat_base, 2),
        "tc_mat_rub": round(tc_mat_cur, 2),
        "tc_equip_base_rub": round(tc_equip_base, 2),
        "tc_equip_rub": round(tc_equip_cur, 2),
        "mach_base_rub": round(mach_base, 2),
        "mach_rub": round(mach_cur, 2),
        "otm_surcharge_base_rub": round(otm_surcharge_base, 2),
        "otm_surcharge_rub": round(otm_surcharge_cur, 2),
        "nr_base_rub": round(nr_base, 2),
        "nr_rub": round(nr_cur, 2),
        "otm_base_rub": round(otm_base, 2),
        "otm_rub": round(otm_cur, 2),
        "ot_base_rub": round(ot_base, 2),
        "ot_rub": round(ot_cur, 2),
        "direct_base_rub": round(direct_base, 2),
        "direct_rub": round(direct_cur, 2),
        "sp_base_rub": round(sp_base, 2),
        "sp_rub": round(sp_cur, 2),
        "trans_base_rub": round(trans_base, 2),
        "transport_rub": round(trans_cur, 2),
        "fot_base_rub": round(fot_base, 2),
        "fot_rub": round(fot_cur, 2),
        "zt_total": round(zt_total, 4),
        "ztm_total": round(ztm_total, 4),
    }

def _extract_section_totals(sec_node: etree._Element) -> dict:
    """Извлекает итоги раздела ЛСР (<SectionPrice> / <Summary>) по XSD 3.01 БИМ и РИМ."""
    sp_nodes = sec_node.xpath("./*[local-name()='SectionPrice']")
    price_block = sp_nodes[0] if sp_nodes else sec_node
    sum_nodes = price_block.xpath("./*[local-name()='Summary']")
    block = sum_nodes[0] if sum_nodes else price_block
    bld_nodes = price_block.xpath("./*[local-name()='Building']")
    bld_block = bld_nodes[0] if bld_nodes else block

    def _direct_val(parent: etree._Element, tag_name: str, kind: str) -> float:
        p_tag = "PriceBase" if kind == "base" else "PriceCurrent"
        for node in parent.xpath(f"./*[local-name()='{tag_name}']"):
            v_sub = _flt(_txt(node, f"./*[local-name()='{p_tag}']"))
            if v_sub != 0.0:
                return v_sub
            if kind == "current" and node.text and node.text.strip():
                return _flt(node.text)
        return 0.0

    def _pair_val(tag_names: tuple[str, ...], kind: str) -> float:
        alt_p_tag = "Base" if kind == "base" else "Current"
        for t in tag_names:
            val = _get_tag_value(block, t, kind)
            if val != 0.0:
                return val
            for n in block.xpath(f".//*[local-name()='{t}']"):
                v_alt = _flt(_txt(n, f"./*[local-name()='{alt_p_tag}']"))
                if v_alt != 0.0:
                    return v_alt
        return 0.0

    mach_idx = _flt(
        _txt(bld_block, "./*[local-name()='Machines']/*[local-name()='PriceIndex']/*[local-name()='Final']")
        or _txt(bld_block, "./*[local-name()='Machines']/*[local-name()='PriceIndex']/*[local-name()='Value']")
    )
    mat_idx = _flt(
        _txt(bld_block, "./*[local-name()='Materials']/*[local-name()='Price']/*[local-name()='PriceIndex']/*[local-name()='Final']")
        or _txt(bld_block, "./*[local-name()='Materials']/*[local-name()='Price']/*[local-name()='PriceIndex']/*[local-name()='Value']")
    )

    return {
        "total_base": _direct_val(price_block, "Total", "base") or _pair_val(("Total",), "base"),
        "total_cur": _direct_val(price_block, "Total", "current") or _pair_val(("Total",), "current"),
        "building_base": _direct_val(price_block, "Building", "base") or _get_tag_value(price_block, "Building", "base"),
        "building_cur": _direct_val(price_block, "Building", "current") or _get_tag_value(price_block, "Building", "current"),
        "mounting_base": _direct_val(price_block, "Mounting", "base") or _get_tag_value(price_block, "Mounting", "base"),
        "mounting_cur": _direct_val(price_block, "Mounting", "current") or _get_tag_value(price_block, "Mounting", "current"),
        "equip_base": _direct_val(price_block, "Equipment", "base") or _get_tag_value(price_block, "Equipment", "base"),
        "equip_cur": _direct_val(price_block, "Equipment", "current") or _get_tag_value(price_block, "Equipment", "current"),
        "other_base": _direct_val(price_block, "OtherTotal", "base") or _direct_val(price_block, "Other", "base"),
        "other_cur": _direct_val(price_block, "OtherTotal", "current") or _direct_val(price_block, "Other", "current"),
        "direct_base": _pair_val(("Direct",), "base"),
        "direct_cur": _pair_val(("Direct",), "current"),
        "ot_base": _pair_val(("WorkersSalary",), "base"),
        "ot_cur": _pair_val(("WorkersSalary",), "current"),
        "otm_base": _pair_val(("MachinistSalary", "SalaryMach", "MachinistsSalary"), "base"),
        "otm_cur": _pair_val(("MachinistSalary", "SalaryMach", "MachinistsSalary"), "current"),
        "otm_surcharge_base": _pair_val(("MachinistSalaryExtra", "SalaryMachAdd", "MachinistsSurcharge"), "base"),
        "otm_surcharge_cur": _pair_val(("MachinistSalaryExtra", "SalaryMachAdd", "MachinistsSurcharge"), "current"),
        "fot_base": _pair_val(("Salary", "FOT", "WageFund"), "base"),
        "fot_cur": _pair_val(("Salary", "FOT", "WageFund"), "current"),
        "mach_base": _pair_val(("MachinesTotal", "Machines"), "base"),
        "mach_cur": _pair_val(("MachinesTotal", "Machines"), "current"),
        "mat_base": _pair_val(("Materials",), "base"),
        "mat_cur": _pair_val(("Materials",), "current"),
        "nr_base": _pair_val(("Overhead", "Overheads"), "base"),
        "nr_cur": _pair_val(("Overhead", "Overheads"), "current"),
        "sp_base": _pair_val(("Profit", "Profits"), "base"),
        "sp_cur": _pair_val(("Profit", "Profits"), "current"),
        "trans_base": _pair_val(("TransportTotal", "Transport", "Transportation"), "base"),
        "trans_cur": _pair_val(("TransportTotal", "Transport", "Transportation"), "current"),
        "tc_mat_base": _pair_val(("MaterialsTC", "TCMaterials"), "base"),
        "tc_mat_cur": _pair_val(("MaterialsTC", "TCMaterials"), "current"),
        "tc_equip_base": _pair_val(("EquipmentTC", "TCEquipment"), "base"),
        "tc_equip_cur": _pair_val(("EquipmentTC", "TCEquipment"), "current"),
        "mach_index": mach_idx,
        "mat_index": mat_idx,
    }



def _extract_item_totals(item: etree._Element) -> tuple[float, float]:
    """Извлекает (total_base, total_cur) для позиции ЛСР (с учетом структуры БИМ и РИМ 3.01)."""
    base_node = _find_first(item, "./*[local-name()='Totals']/*[local-name()='Base']")
    cur_node = _find_first(item, "./*[local-name()='Totals']/*[local-name()='Current']")
    cost_base = _find_first(item, "./*[local-name()='Cost']/*[local-name()='Totals']/*[local-name()='Base']")
    cost_cur = _find_first(item, "./*[local-name()='Cost']/*[local-name()='Totals']/*[local-name()='Current']")

    ovh_base = _flt(_txt(item, "./*[local-name()='Overheads']/*[local-name()='PriceBase']"))
    prof_base = _flt(_txt(item, "./*[local-name()='Profits']/*[local-name()='PriceBase']"))
    ovh_cur = _flt(_txt(item, "./*[local-name()='Overheads']/*[local-name()='PriceCur']"))
    prof_cur = _flt(_txt(item, "./*[local-name()='Profits']/*[local-name()='PriceCur']"))

    total_base = 0.0
    if base_node is not None and base_node.text and base_node.text.strip():
        total_base = _flt(base_node.text)
    else:
        b_src = base_node if base_node is not None else cost_base
        if b_src is not None:
            direct_b = _flt(_txt(b_src, "./*[local-name()='Direct']"))
            if direct_b == 0.0:
                direct_b = (
                    _flt(_txt(b_src, "./*[local-name()='WorkersSalary']"))
                    + _flt(_txt(b_src, "./*[local-name()='MachinistSalary']"))
                    + _flt(_txt(b_src, "./*[local-name()='Machines']"))
                    + _flt(_txt(b_src, "./*[local-name()='Materials']"))
                )
            total_base = round(direct_b + ovh_base + prof_base, 2)

    total_cur = 0.0
    if cur_node is not None and cur_node.text and cur_node.text.strip():
        total_cur = _flt(cur_node.text)
    else:
        c_src = cur_node if cur_node is not None else cost_cur
        if c_src is not None:
            direct_c = _flt(_txt(c_src, "./*[local-name()='Direct']"))
            if direct_c == 0.0:
                direct_c = (
                    _flt(_txt(c_src, "./*[local-name()='WorkersSalary']"))
                    + _flt(_txt(c_src, "./*[local-name()='MachinistSalary']"))
                    + _flt(_txt(c_src, "./*[local-name()='Machines']"))
                    + _flt(_txt(c_src, "./*[local-name()='Materials']"))
                )
            total_cur = round(direct_c + ovh_cur + prof_cur, 2)

    return total_base, total_cur

def _extract_res_coeffs(res_node: etree._Element | None, item_node: etree._Element | None = None) -> tuple[float, float]:
    """Возвращает (coeff_price, coeff_qty) из <Coefficients><Final> ресурса по XSD БИМ и РИМ 3.01."""
    coeff_price = 1.0
    coeff_qty = 1.0
    for src in (res_node, item_node):
        if src is None:
            continue
        vals = src.xpath("./*[local-name()='Coefficients']/*[local-name()='Final']/*[local-name()='Values']/*[local-name()='Value']")
        if vals:
            for v in vals:
                target = _txt(v, "./*[local-name()='Target']").lower()
                c_val = _flt(_txt(v, "./*[local-name()='CoefValue']"))
                if c_val <= 0:
                    continue
                if "стоим" in target:
                    coeff_price = c_val
                elif "расход" in target:
                    coeff_qty = c_val
                else:
                    coeff_price = c_val
            break
    return coeff_price, coeff_qty


def _parse_lsr_item(
    item: etree._Element,
    idx: int,
    sec_num: str = "",
    sec_name: str = "",
) -> dict | None:
    """Разбирает одну позицию <Item> ЛСР (расценку или отдельную ресурсную позицию)."""
    cost = item.find("Cost")
    vor_links = []
    for qtf_node in item.xpath(".//*[local-name()='QTF']"):
        qtf_file = _txt(qtf_node, "./*[local-name()='FileNameQTF']")
        qtf_nums = [n.text.strip() for n in qtf_node.xpath("./*[local-name()='NumQTF']") if n.text and n.text.strip()]
        if qtf_file or qtf_nums:
            for p in (qtf_nums or [""]):
                vor_links.append({"file": qtf_file, "pos": p})

    has_unlinked_refined = False
    for res in item.xpath(".//*[local-name()='Material' or local-name()='Equipment' or local-name()='Machine']"):
        res_code = _txt(res, "./*[local-name()='Code']")
        if res_code.startswith("ТЦ_") and not res.xpath("./*[local-name()='LinkResource']"):
            has_unlinked_refined = True

    total_base, total_cur = _extract_item_totals(item)
    industry = _txt(item, "./*[local-name()='Industry']")
    indices_list, indices_map = _extract_item_indices(item)
    single_index = indices_map.get("single", 0.0) or _flt(_txt(item, "./*[local-name()='Index']"))

    base_node = _find_first(item, "./*[local-name()='Totals']/*[local-name()='Base']")
    cur_node = _find_first(item, "./*[local-name()='Totals']/*[local-name()='Current']")

    if cost is not None:
        prefix = _txt(cost, "./*[local-name()='Prefix']")
        code = _txt(cost, "./*[local-name()='Code']")
        per_unit = _find_first(cost, "./*[local-name()='PerUnit']")

        ovh_node = _find_first(item, ".//*[local-name()='Overheads']") or _find_first(item, ".//*[local-name()='Overhead']")
        prf_node = _find_first(item, ".//*[local-name()='Profits']") or _find_first(item, ".//*[local-name()='Profit']")

        nr_info = None
        if ovh_node is not None:
            nr_info = {
                "code": _txt(ovh_node, "./*[local-name()='Code']") or _txt(ovh_node, "./*[local-name()='Reason']"),
                "name": _txt(ovh_node, "./*[local-name()='Name']"),
                "rate": _flt(
                    _txt(ovh_node, "./*[local-name()='ValueTotal']")
                    or _txt(ovh_node, "./*[local-name()='Value']")
                    or _txt(ovh_node, "./*[local-name()='Percent']")
                ),
                "base_rate": _flt(_txt(ovh_node, "./*[local-name()='Value']") or _txt(ovh_node, "./*[local-name()='Percent']")),
                "value_base": _flt(_txt(ovh_node, "./*[local-name()='PriceBase']")),
                "value_cur": _flt(_txt(ovh_node, "./*[local-name()='PriceCur']")),
            }

        sp_info = None
        if prf_node is not None:
            sp_info = {
                "code": _txt(prf_node, "./*[local-name()='Code']") or _txt(prf_node, "./*[local-name()='Reason']"),
                "name": _txt(prf_node, "./*[local-name()='Name']"),
                "rate": _flt(
                    _txt(prf_node, "./*[local-name()='ValueTotal']")
                    or _txt(prf_node, "./*[local-name()='Value']")
                    or _txt(prf_node, "./*[local-name()='Percent']")
                ),
                "base_rate": _flt(_txt(prf_node, "./*[local-name()='Value']") or _txt(prf_node, "./*[local-name()='Percent']")),
                "value_base": _flt(_txt(prf_node, "./*[local-name()='PriceBase']")),
                "value_cur": _flt(_txt(prf_node, "./*[local-name()='PriceCur']")),
            }

        sub_resources = []
        res_nodes = (
            cost.xpath("./*[local-name()='ResourcesInternal']/*")
            + cost.xpath("./*[local-name()='Resources']/*")
            + item.xpath("./*[local-name()='Resources']/*")
        )
        for sub_res in res_nodes:
            sr_tag = etree.QName(sub_res).localname
            if sr_tag not in ("Worker", "Machine", "Material", "Equipment", "Transport"):
                continue
            sr_trans_base = 0.0
            sr_trans_cur = 0.0
            for tr_node in sub_res.xpath("./*[local-name()='Transport']"):
                sr_trans_base += _flt(_txt(tr_node, "./*[local-name()='PriceTotalBase']"))
                sr_trans_cur += _flt(_txt(tr_node, "./*[local-name()='PriceTotalCur']"))

            sr_pref = _txt(sub_res, "./*[local-name()='Prefix']")
            sr_code = _txt(sub_res, "./*[local-name()='Code']")
            sr_full = (
                f"{sr_pref}-{sr_code}"
                if sr_pref and sr_code and not sr_code.startswith(sr_pref)
                else (sr_code or sr_pref)
            )
            parent_el = sub_res.getparent()
            parent_tag = etree.QName(parent_el).localname if parent_el is not None else ""
            grandparent_el = parent_el.getparent() if parent_el is not None else None
            grandparent_tag = etree.QName(grandparent_el).localname if grandparent_el is not None else ""

            is_unacc = parent_tag == "Resources"
            is_refined_override = is_unacc and grandparent_tag == "Item"
            sr_coeff_price, sr_coeff_qty = _extract_res_coeffs(sub_res)

            sub_resources.append({
                "res_type": sr_tag,
                "code": sr_full,
                "raw_code": sr_code,
                "name": _txt(sub_res, "./*[local-name()='Name']"),
                "unit": _txt(sub_res, "./*[local-name()='Unit']"),
                "qty_per_unit": _flt(_txt(sub_res, "./*[local-name()='Consumption']")),
                "norm_qty": _flt(_txt(sub_res, "./*[local-name()='Consumption']")),
                "qty": _flt(_txt(sub_res, "./*[local-name()='ConsumptionTotal']") or _txt(sub_res, "./*[local-name()='Consumption']")),
                "price_base_unit": _flt(_txt(sub_res, "./*[local-name()='PricePerUnitBase']")),
                "price_cur_unit": _flt(_txt(sub_res, "./*[local-name()='PricePerUnitCur']")),
                "coeff_val": sr_coeff_price,
                "coeff_price": sr_coeff_price,
                "coeff_qty": sr_coeff_qty,
                "total_base": _flt(_txt(sub_res, "./*[local-name()='PriceTotalBase']")),
                "total_cur": _flt(_txt(sub_res, "./*[local-name()='PriceTotalCur']")),
                "is_unaccounted": is_unacc,
                "is_refined_override": is_refined_override,
                "id_resource": _txt(sub_res, "./*[local-name()='IDResource']"),
                "id_resource_link": _txt(sub_res, "./*[local-name()='LinkResource']/*[local-name()='IDResourceLink']"),
                "linked_item_num": _txt(sub_res, "./*[local-name()='LinkResource']/*[local-name()='Num']"),
                "transport_base": round(sr_trans_base, 2),
                "transport_cur": round(sr_trans_cur, 2),

            })



        pu_base = _find_first(per_unit, "./*[local-name()='Base']") or per_unit
        pu_nat = _find_first(per_unit, "./*[local-name()='Natural']") or per_unit
        totals_base = _find_first(cost, "./*[local-name()='Totals']/*[local-name()='Base']") or base_node
        totals_cur = _find_first(cost, "./*[local-name()='Totals']/*[local-name()='Current']") or cur_node
        totals_nat = _find_first(cost, "./*[local-name()='Totals']/*[local-name()='Natural']")

        qty_val = _flt(_txt(cost, "./*[local-name()='QuantityTotal']") or _txt(cost, "./*[local-name()='Quantity']"))
        unit_zt_val = _flt(_txt(pu_nat, "./*[local-name()='LaborCosts']"))
        unit_ztm_val = _flt(_txt(pu_nat, "./*[local-name()='MachinistLaborCosts']") or _txt(pu_nat, "./*[local-name()='MachinistsLaborCosts']"))
        zt_val = _flt(_txt(totals_nat, "./*[local-name()='LaborCosts']")) or round(unit_zt_val * qty_val, 4)
        ztm_val = _flt(_txt(totals_nat, "./*[local-name()='MachinistLaborCosts']")) or round(unit_ztm_val * qty_val, 4)

        return {
            "num": _txt(cost, "./*[local-name()='Num']", str(idx)),
            "section_num": sec_num,
            "section_name": sec_name,
            "prefix": prefix,
            "code": f"{prefix} {code}".strip(),
            "name": _txt(cost, "./*[local-name()='Name']"),
            "unit": _txt(cost, "./*[local-name()='Unit']"),
            "qty": qty_val,
            "unit_pz": _flt(_txt(pu_base, "./*[local-name()='Direct']")),
            "unit_ot": _flt(_txt(pu_base, "./*[local-name()='WorkersSalary']")),
            "unit_otm": _flt(_txt(pu_base, "./*[local-name()='MachinistSalary']") or _txt(pu_base, "./*[local-name()='MachinistsSalary']")),
            "unit_em": _flt(_txt(pu_base, "./*[local-name()='Machines']")),
            "unit_mat": _flt(_txt(pu_base, "./*[local-name()='Materials']")),
            "unit_zt": unit_zt_val,
            "unit_ztm": unit_ztm_val,
            "zt": zt_val,
            "ztm": ztm_val,
            "direct_base": _flt(_txt(totals_base, "./*[local-name()='Direct']")),
            "direct_cur": _flt(_txt(totals_cur, "./*[local-name()='Direct']")),
            "ot_base": _flt(_txt(totals_base, "./*[local-name()='WorkersSalary']")),
            "ot_cur": _flt(_txt(totals_cur, "./*[local-name()='WorkersSalary']")),
            "otm_base": _flt(_txt(totals_base, "./*[local-name()='MachinistSalary']") or _txt(totals_base, "./*[local-name()='SalaryMach']")),
            "otm_cur": _flt(_txt(totals_cur, "./*[local-name()='MachinistSalary']") or _txt(totals_cur, "./*[local-name()='SalaryMach']")),
            "em_base": _flt(_txt(totals_base, "./*[local-name()='Machines']")),
            "em_cur": _flt(_txt(totals_cur, "./*[local-name()='Machines']")),
            "mat_base": _flt(_txt(totals_base, "./*[local-name()='Materials']")),
            "mat_cur": _flt(_txt(totals_cur, "./*[local-name()='Materials']")),
            "total_base": total_base,
            "total_cur": total_cur,
            "indices": indices_list,
            "indices_map": indices_map,
            "index_val": single_index,
            "work_type": _txt(item, "./*[local-name()='WorkType']"),
            "summary_type": _txt(item, "./*[local-name()='SummaryType']"),
            "industry": industry,
            "nr": nr_info,
            "sp": sp_info,
            "vor_links": vor_links,
            "has_unlinked_refined": has_unlinked_refined,
            "is_work": True,
            "resources": sub_resources,
        }

   
    res_node = None
    res_tag = ""
    for t in ("Material", "Equipment", "Machine", "Transport", "Other"):
        found = _find_first(item, f"./*[local-name()='{t}']")
        if found is not None:
            res_node = found
            res_tag = t
            break

    if res_node is None:
        return None

    r_pref = _txt(res_node, "./*[local-name()='Prefix']")
    r_code = _txt(res_node, "./*[local-name()='Code']")
    r_full = (
        f"{r_pref}-{r_code}"
        if r_pref and r_code and not r_code.startswith(r_pref)
        else (r_code or r_pref)
    )
    qty_per_unit = _flt(
        _txt(res_node, "./*[local-name()='Consumption']")
        or _txt(res_node, "./*[local-name()='Quantity']")
    )
    qty = _flt(
        _txt(res_node, "./*[local-name()='ConsumptionTotal']")
        or _txt(res_node, "./*[local-name()='Consumption']")
        or _txt(res_node, "./*[local-name()='Quantity']")
    )
  
    price_base_unit = _flt(_txt(res_node, "./*[local-name()='PricePerUnitBase']"))
    price_cur_unit = _flt(_txt(res_node, "./*[local-name()='PricePerUnitCur']"))

    res_trans_base = 0.0
    res_trans_cur = 0.0
    for tr_node in res_node.xpath("./*[local-name()='Transport']"):
        res_trans_base += _flt(_txt(tr_node, "./*[local-name()='PriceTotalBase']"))
        res_trans_cur += _flt(_txt(tr_node, "./*[local-name()='PriceTotalCur']"))

    res_price_total_base = _flt(_txt(res_node, "./*[local-name()='PriceTotalBase']"))
    res_price_total_cur = _flt(_txt(res_node, "./*[local-name()='PriceTotalCur']"))

    t_base = res_price_total_base if res_price_total_base != 0.0 else total_base
    t_cur = res_price_total_cur if res_price_total_cur != 0.0 else total_cur

    res_idx_list, res_idx_map = _extract_item_indices(res_node)
    merged_idx_list = res_idx_list or indices_list
    merged_idx_map = {**indices_map, **res_idx_map}
    res_single_idx = (
        merged_idx_map.get("single", 0.0)
        or single_index
        or _flt(_txt(res_node, "./*[local-name()='Index']"))
    )
    gosr_code = _txt(res_node, "./*[local-name()='GroupCode']") or _txt(res_node, "./*[local-name()='GOSRCode']")
    gosr_index = _flt(_txt(res_node, "./*[local-name()='GOSRIndex']")) or res_single_idx

    mach_node = _find_first(res_node, "./*[local-name()='Machinist']")
    machinist_info = None
    if mach_node is not None:
        m_pref = _txt(mach_node, "./*[local-name()='Prefix']")
        m_code = _txt(mach_node, "./*[local-name()='Code']")
        m_full = (
            f"{m_pref}-{m_code}"
            if m_pref and m_code and not m_code.startswith(m_pref)
            else (m_code or m_pref)
        )
        m_coeff_price, m_coeff_qty = _extract_res_coeffs(mach_node)
        machinist_info = {
            "code": m_full,
            "name": _txt(mach_node, "./*[local-name()='Name']"),
            "grade": _flt(_txt(mach_node, "./*[local-name()='Grade']")),
            "count": _flt(_txt(mach_node, "./*[local-name()='Count']")),
            "qty_per_unit": _flt(_txt(mach_node, "./*[local-name()='Consumption']")),
            "qty_total": _flt(_txt(mach_node, "./*[local-name()='ConsumptionTotal']")),
            "unit": _txt(mach_node, "./*[local-name()='Unit']"),
            "price_base_unit": _flt(_txt(mach_node, "./*[local-name()='PricePerUnitBase']")),
            "price_cur_unit": _flt(_txt(mach_node, "./*[local-name()='PricePerUnitCur']")),
            "total_base": _flt(_txt(mach_node, "./*[local-name()='PriceTotalBase']")),
            "total_cur": _flt(_txt(mach_node, "./*[local-name()='PriceTotalCur']")),
            "coeff_price": m_coeff_price,
            "coeff_qty": m_coeff_qty,
        }


    res_coeff_price, res_coeff_qty = _extract_res_coeffs(res_node, item)

    id_res_link = (
        _txt(res_node, "./*[local-name()='LinkResource']/*[local-name()='IDResourceLink']")
        or _txt(item, "./*[local-name()='LinkResource']/*[local-name()='IDResourceLink']")
    )
    linked_item_num = (
        _txt(res_node, "./*[local-name()='LinkResource']/*[local-name()='Num']")
        or _txt(item, "./*[local-name()='LinkResource']/*[local-name()='Num']")
    )

    return {
        "num": _txt(res_node, "./*[local-name()='Num']", str(idx)),
        "section_num": sec_num,
        "section_name": sec_name,
        "prefix": r_pref,
        "code": r_full,
        "name": _txt(res_node, "./*[local-name()='Name']"),
        "unit": _txt(res_node, "./*[local-name()='Unit']"),
        "qty": qty,
        "qty_per_unit": qty_per_unit,
        "price_base_unit": price_base_unit,
        "price_cur_unit": price_cur_unit,
        "coeff_val": res_coeff_price,
        "coeff_price": res_coeff_price,
        "coeff_qty": res_coeff_qty,
        "total_base": t_base,
        "total_cur": t_cur,
        "item_total_base": total_base,
        "item_total_cur": total_cur,
        "transport_base": round(res_trans_base, 2),
        "transport_cur": round(res_trans_cur, 2),
        "indices": merged_idx_list,
        "indices_map": merged_idx_map,
        "index_val": res_single_idx,
        "gosr_code": gosr_code,
        "gosr_index": gosr_index,
        "id_resource": _txt(res_node, "./*[local-name()='IDResource']"),
        "id_resource_link": id_res_link,
        "linked_item_num": linked_item_num,
        "vor_links": vor_links,
        "has_unlinked_refined": has_unlinked_refined,
        "is_work": False,
        "res_type": res_tag,
        "work_type": _txt(item, "./*[local-name()='WorkType']"),
        "summary_type": _txt(item, "./*[local-name()='SummaryType']"),
        "industry": industry or _txt(res_node, "./*[local-name()='Industry']"),
        "machinist": machinist_info,
        "resources": [],
    }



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

    if doc_type in ("ПЗ СД", "ПЗ сметная", "ПЗ проектная"):
        obj_name = (
            _txt(root, "./*[local-name()='ObjectDescription']/*/*[local-name()='Name']")
            or _txt(root, ".//*[local-name()='Object']/*[local-name()='Name']")
            or _txt(root, ".//*[local-name()='ObjectName']")
        )
        const_name = (
            _txt(root, ".//*[local-name()='Construction']/*[local-name()='Name']")
            or obj_name
        )
        return const_name, obj_name

    const_name = _txt(root, "./*[local-name()='Name']")
    obj_name = _txt(root, "./*[local-name()='Object']/*[local-name()='Name']") or _txt(root, "./*[local-name()='ObjectName']")
    return const_name, obj_name


def _extract_common_header_meta(root: etree._Element) -> dict:
    """Извлекает общие реквизиты документа для проверок BASE-08-01..BASE-08-17."""
    schema_version = (
        _txt(root, ".//*[local-name()='Meta']/*[local-name()='File']/*[local-name()='SchemaVersion']")
        or _txt(root, ".//*[local-name()='Meta']/*[local-name()='File']/*[local-name()='Version']")
    )
    region_code = (
        _txt(root, ".//*[local-name()='Region']/*[local-name()='RegionCode']")
        or _txt(root, ".//*[local-name()='RegionCode']")
    )
    price_zone = (
        _txt(root, ".//*[local-name()='Region']/*[local-name()='PriceZone']")
        or _txt(root, ".//*[local-name()='PriceZone']")
    )
    municipality = (
        _txt(root, ".//*[local-name()='Region']/*[local-name()='Municipality']")
        or _txt(root, ".//*[local-name()='Municipality']")
    )
    center_name = (
        _txt(root, ".//*[local-name()='Region']/*[local-name()='Center']")
        or _txt(root, ".//*[local-name()='CenterName']")
    )
    object_type = (
        _txt(root, ".//*[local-name()='Object']/*[local-name()='Type']")
        or _txt(root, ".//*[local-name()='ObjectType']")
        or _txt(root, ".//*[local-name()='IndexObjectType']")
        or _txt(root, ".//*[local-name()='ConstructionType']")
    )
    territory_type = (
        _txt(root, ".//*[local-name()='TerritoryType']")
        or _txt(root, ".//*[local-name()='ТerritoryТype']")
        or _txt(root, ".//*[local-name()='Territory']")
        or _txt(root, ".//*[local-name()='Region']/*[local-name()='Territory']")
    )

    signatories = []
    for sig_node in root.xpath(".//*[local-name()='Signatures']/* | .//*[local-name()='Signatory']"):
        fio = (
            _txt(sig_node, "./*[local-name()='FIO']")
            or _txt(sig_node, "./*[local-name()='Name']")
            or (sig_node.text or "").strip()
        )
        if fio:
            signatories.append({"role": etree.QName(sig_node).localname, "fio": fio})

    return {
        "schema_version": schema_version,
        "region_code": region_code,
        "price_zone": price_zone,
        "municipality": municipality,
        "center_name": center_name,
        "object_type": object_type,
        "territory_type": territory_type,
        "signatories": signatories,
    }




# ============ ПЗ ПРОЕКТНОЙ ДОКУМЕНТАЦИИ (схема ExplanatoryNote 01.07) ============
# Только разбор для отображения формы и содержимого; в проверки документ не включается.

PZP_OBJECT_KIND_MAP = {
    "NonIndustrialObject": "Объект непроизводственного назначения",
    "IndustrialObject": "Объект производственного назначения",
    "LinearObject": "Линейный объект",
}

PZP_SECTION_NAMES = {
    # нелинейный объект: разделы 2-13 (ПП РФ №87)
    "nl": {
        "2": "Схема планировочной организации земельного участка",
        "3": "Объемно-планировочные и архитектурные решения",
        "4": "Конструктивные решения",
        "5": "Сведения об инженерном оборудовании, о сетях и системах инженерно-технического обеспечения",
        "6": "Технологические решения",
        "7": "Проект организации строительства (в том числе проект организации работ по сносу объекта)",
        "8": "Мероприятия по охране окружающей среды",
        "9": "Мероприятия по обеспечению пожарной безопасности",
        "10": "Требования к обеспечению безопасной эксплуатации объектов капитального строительства",
        "11": "Мероприятия по обеспечению доступа инвалидов к объекту капитального строительства",
        "12": "Смета на строительство, реконструкцию, капитальный ремонт, снос объекта капитального строительства",
        "13": "Иная документация в случаях, предусмотренных законодательными и иными нормативными правовыми актами",
    },
    # линейный объект: разделы 2-10
    "lin": {
        "2": "Проект полосы отвода",
        "3": "Технологические и конструктивные решения линейного объекта. Искусственные сооружения",
        "4": "Здания, строения и сооружения, входящие в инфраструктуру линейного объекта",
        "5": "Проект организации строительства",
        "6": "Мероприятия по охране окружающей среды",
        "7": "Мероприятия по обеспечению пожарной безопасности",
        "8": "Требования к обеспечению безопасной эксплуатации линейного объекта",
        "9": "Смета на строительство, реконструкцию, капитальный ремонт, снос объекта капитального строительства",
        "10": "Иная документация в случаях, предусмотренных законодательными и иными нормативными правовыми актами",
    },
}

PZP_SECTION5_BLOCKS = {
    "ElectricitySupply": "Электроснабжение",
    "WaterSupply": "Водоснабжение",
    "WaterRemoval": "Водоотведение",
    "HeatingVentilation": "Отопление, вентиляция и кондиционирование воздуха",
    "Communication": "Связь",
    "GasSupply": "Газоснабжение",
}

PZP_ESTIMATE_BLOCKS = {
    "EstimateExplanatoryNote": "Пояснительная записка к сметной документации",
    "SummaryEstimate": "Сводный сметный расчет",
    "ObjectEstimates": "Объектные сметные расчеты",
    "LocalEstimates": "Локальные сметные расчеты",
    "CostsEstimates": "Сметные расчеты на отдельные виды затрат",
}

PZP_OTHER_BLOCKS = {
    "IndustrialSafetyDeclaration": "Декларация промышленной безопасности",
    "HydraulicStructuresSafetyDeclaration": "Декларация безопасности гидротехнических сооружений",
    "CivilDefense": "Мероприятия по гражданской обороне",
    "CounteringTerrorism": "Мероприятия по противодействию терроризму",
    "RadiationNuclearSafety": "Мероприятия по радиационной и ядерной безопасности",
    "SanitarySafety": "Санитарно-эпидемиологические требования",
    "CulturalHeritageSites": "Объекты культурного наследия",
    "LandsReclamation": "Рекультивация земель",
    "BiologicalResourcesImpact": "Воздействие на биологические ресурсы",
    "OtherDocuments": "Иные документы",
}

PZP_SIGNER_ROLES = {
    "ChiefProjectEngineer": "Главный инженер проекта",
    "ChiefProjectArchitect": "Главный архитектор проекта",
    "ChiefProjectEngineerSurvey": "Главный инженер проекта изысканий",
    "Signer": "Подписант",
}


def _pzp_localname(el) -> str:
    try:
        return etree.QName(el).localname
    except ValueError:
        return el.tag


def _pzp_fio(node) -> str:
    """ФИО из элементов Surname/Name/Patronymic."""
    if node is None:
        return ""
    parts = [_txt(node, f"./*[local-name()='{t}']") for t in ("Surname", "Name", "Patronymic")]
    return " ".join(p for p in parts if p)


def _pzp_org_or_person(node) -> dict:
    """Организация / ИП / физическое лицо (tAuthor, tTechnicalCustomer, Developer...)."""
    if node is None:
        return {}
    org = _find_first(node, "./*[local-name()='Organization']")
    ip = _find_first(node, "./*[local-name()='IP']")
    if org is not None:
        return {
            "kind": "Организация",
            "name": _txt(org, "./*[local-name()='FullName']") or _txt(org, "./*[local-name()='AbbreviatedName']"),
            "abbreviated": _txt(org, "./*[local-name()='AbbreviatedName']"),
            "ogrn": _txt(org, "./*[local-name()='OGRN']"),
            "inn": _txt(org, "./*[local-name()='INN']"),
            "kpp": _txt(org, "./*[local-name()='KPP']"),
            "email": _txt(org, "./*[local-name()='Email']"),
        }
    if ip is not None:
        return {
            "kind": "ИП",
            "name": _txt(ip, "./*[local-name()='FullName']") or _pzp_fio(ip),
            "abbreviated": _txt(ip, "./*[local-name()='AbbreviatedName']"),
            "ogrn": _txt(ip, "./*[local-name()='OGRNIP']") or _txt(ip, "./*[local-name()='OGRN']"),
            "inn": _txt(ip, "./*[local-name()='INN']"),
            "kpp": "",
            "email": _txt(ip, "./*[local-name()='Email']"),
        }
    fio = _pzp_fio(node)
    if fio or _txt(node, "./*[local-name()='Email']"):
        return {
            "kind": "Физическое лицо",
            "name": fio,
            "abbreviated": "",
            "ogrn": "",
            "inn": "",
            "kpp": "",
            "email": _txt(node, "./*[local-name()='Email']"),
        }
    return {}


def _pzp_file_list(node, tag: str) -> list[str]:
    """Список 'FileName (FileFormat)' из прямых дочерних элементов tag (File / SignFile)."""
    out = []
    for f in node.xpath(f"./*[local-name()='{tag}']"):
        name = _txt(f, "./*[local-name()='FileName']")
        if not name:
            continue
        fmt = _txt(f, "./*[local-name()='FileFormat']")
        out.append(f"{name} ({fmt})" if fmt else name)
    return out


def _pzp_project_doc(node) -> dict:
    """Документ проектной документации (tProjectDocument): DocName, DocNumber, участники, файлы."""
    participants = []
    for p in node.xpath("./*[local-name()='ProjectDocParticipants']/*[local-name()='DocParticipant']"):
        fio = _pzp_fio(p)
        nopriz = _txt(p, "./*[local-name()='NOPRIZNumber']")
        participants.append(f"{fio} (НОПРИЗ: {nopriz})" if nopriz else fio)
    return {
        "name": _txt(node, "./*[local-name()='DocName']"),
        "code": _txt(node, "./*[local-name()='DocNumber']"),
        "files": _pzp_file_list(node, "File"),
        "sign_files": _pzp_file_list(node, "SignFile"),
        "participants": participants,
    }


def _pzp_doc_list(root, block_tag: str) -> list[dict]:
    """Список tDocument из блока ProjectDecisionDocuments / ProjectInitialDocuments / EngineeringSurveyDocuments."""
    out = []
    for d in root.xpath(f"./*[local-name()='{block_tag}']/*[local-name()='Document']"):
        out.append({
            "type": _txt(d, "./*[local-name()='DocType']"),
            "name": _txt(d, "./*[local-name()='DocName']"),
            "num": _txt(d, "./*[local-name()='DocNumber']"),
            "date": _txt(d, "./*[local-name()='DocDate']"),
            "author": _txt(d, "./*[local-name()='DocIssueAuthor']"),
            "files": _pzp_file_list(d, "File"),
        })
    return out


def _pzp_text_block(node) -> list[str]:
    """Текст из tTextBlock (SubTitle/Text), без изображений и таблиц."""
    if node is None:
        return []
    parts = []
    subtitle = _txt(node, "./*[local-name()='SubTitle']")
    if subtitle:
        parts.append(subtitle)
    for t in node.xpath("./*[local-name()='Text']"):
        text = (t.text or "").strip()
        if text:
            parts.append(text)
    return parts


def _parse_pzp_object(root) -> dict:
    """Блок объекта капитального строительства (NonIndustrialObject / IndustrialObject / LinearObject)."""
    obj = None
    kind = ""
    for kind_tag, kind_name in PZP_OBJECT_KIND_MAP.items():
        obj = _find_first(root, f"./*[local-name()='{kind_tag}']")
        if obj is not None:
            kind = kind_name
            break
    if obj is None:
        return {}

    tei = []
    for tag in ("PowerIndicator", "TEI"):
        for t in obj.xpath(f"./*[local-name()='{tag}']"):
            tei.append({
                "name": _txt(t, "./*[local-name()='Name']"),
                "measure": _txt(t, "./*[local-name()='Measure']"),
                "value": _txt(t, "./*[local-name()='Value']"),
            })

    resources = []
    for r in obj.xpath("./*[local-name()='Resources']/*[local-name()='Resource']"):
        resources.append({
            "name": _txt(r, "./*[local-name()='Name']"),
            "measure": _txt(r, "./*[local-name()='Measure']"),
            "value": _txt(r, "./*[local-name()='Value']"),
        })

    addr_node = _find_first(obj, "./*[local-name()='Address']/*[local-name()='RussianAddress']")
    if addr_node is None:
        addr_node = _find_first(obj, "./*[local-name()='Address']/*[local-name()='ForeignAddress']")
    address = {}
    if addr_node is not None:
        address = {
            "region": _txt(addr_node, "./*[local-name()='RegionCode']"),
            "oktmo_code": _txt(addr_node, "./*[local-name()='OKTMOCode']"),
            "oktmo_name": _txt(addr_node, "./*[local-name()='OKTMOName']"),
            "note": _txt(addr_node, "./*[local-name()='Note']"),
        }

    return {
        "kind": kind,
        "name": _txt(obj, "./*[local-name()='Name']"),
        "construction_type": CONSTRUCTION_TYPE_MAP.get(_txt(obj, "./*[local-name()='ConstructionType']"), _txt(obj, "./*[local-name()='ConstructionType']")),
        "address": address,
        "functions_note": _txt(obj, "./*[local-name()='Functions']/*[local-name()='FunctionsNote']"),
        "functions_class": _txt(obj, "./*[local-name()='Functions']/*[local-name()='FunctionsClass']"),
        "fire_danger": _txt(obj, "./*[local-name()='FireDangerCategory']"),
        "responsibility_level": _txt(obj, "./*[local-name()='ResponsibilityLevel']"),
        "people_note": _txt(obj, "./*[local-name()='PeoplePermanentStay']/*[local-name()='Text']"),
        "renewable_note": _txt(obj, "./*[local-name()='RenewableSourceInfo']/*[local-name()='Text']"),
        "tei": tei,
        "resources": resources,
    }


def _parse_pzp_sections(proj_node) -> list[dict]:
    """Разделы проектной документации: SectionN -> NotDeveloped / SectionContent (Document, SubSection, блоки)."""
    sections = []
    for sec in proj_node:
        tag = _pzp_localname(sec)
        m = re.match(r"Section(\d+)$", tag)
        if not m:
            continue
        num = m.group(1)

        not_dev = _txt(sec, "./*[local-name()='NotDeveloped']")
        if not_dev:
            sections.append({"num": num, "name": "", "not_developed": True, "groups": []})
            continue

        content = _find_first(sec, "./*[local-name()='SectionContent']")
        if content is None:
            continue

        groups = []
        for block in content:
            bname = _pzp_localname(block)
            if bname == "Document":
                groups.append({"label": "", "docs": [_pzp_project_doc(block)]})
            elif bname == "SubSection":
                groups.append({
                    "label": block.get("Name") or "Подраздел",
                    "docs": [_pzp_project_doc(d) for d in block.xpath("./*[local-name()='Document']")],
                })
            else:
                label = (
                    PZP_SECTION5_BLOCKS.get(bname)
                    or PZP_ESTIMATE_BLOCKS.get(bname)
                    or PZP_OTHER_BLOCKS.get(bname)
                    or bname
                )
                docs = [_pzp_project_doc(d) for d in block.xpath("./*[local-name()='Document']")]
                for sub in block.xpath("./*[local-name()='SubSection']"):
                    docs.extend(_pzp_project_doc(d) for d in sub.xpath("./*[local-name()='Document']"))
                if docs:
                    groups.append({"label": label, "docs": docs})
        sections.append({"num": num, "name": "", "not_developed": False, "groups": groups})
    return sections


def _parse_pz_project(root, filename: str, construction_name: str, object_name: str, header_meta: dict) -> dict:
    """Полный разбор ПЗ проектной документации (корень ExplanatoryNote, схема 01.07).

    Только вывод формы и содержимого; в перекрестные проверки и XSD-валидацию документ не включается.
    """
    full_num = _txt(root, "./*[local-name()='ExplanatoryNoteNumber']") or Path(filename).stem

    obj = _parse_pzp_object(root)

    participants = []
    for el in root:
        tag = _pzp_localname(el)
        if tag in ("Developer", "TechnicalCustomer"):
            info = _pzp_org_or_person(el)
            if info:
                info["role"] = "Застройщик" if tag == "Developer" else "Технический заказчик"
                participants.append(info)

    signers = []
    for s in root.xpath("./*[local-name()='Signers']/*"):
        role = PZP_SIGNER_ROLES.get(_pzp_localname(s), "Подписант")
        signers.append({
            "role": role,
            "fio": _pzp_fio(s),
            "nopriz": _txt(s, "./*[local-name()='NOPRIZNumber']"),
            "email": _txt(s, "./*[local-name()='Email']"),
        })

    # Разделы ПД: имена берём по типу объекта
    proj_node = _find_first(root, ".//*[local-name()='ProjectDocumentation']")
    names_map = PZP_SECTION_NAMES["lin"] if obj.get("kind") == "Линейный объект" else PZP_SECTION_NAMES["nl"]
    sections = _parse_pzp_sections(proj_node) if proj_node is not None else []
    for s in sections:
        s["name"] = names_map.get(s["num"], f"Раздел {s['num']}")

    designer_notes = []
    for dn in root.xpath("./*[local-name()='DesignerNote']"):
        designer_notes.extend(_pzp_text_block(dn))
    assurance_parts = _pzp_text_block(_find_first(root, "./*[local-name()='DesignerAssurance']"))

    return {
        "doc_type": "ПЗ проектная",
        "filename": filename,
        "short_num": _short_num(full_num, filename),
        "full_num": full_num,
        "name": obj.get("name") or object_name or construction_name or "Пояснительная записка (проектная документация)",
        "construction_name": construction_name,
        "object_name": object_name,
        **header_meta,
        "pzp": {
            "schema_version": root.get("SchemaVersion") or "",
            "note_num": full_num,
            "note_year": _txt(root, "./*[local-name()='ExplanatoryNoteYear']"),
            "issue_author": _pzp_org_or_person(_find_first(root, "./*[local-name()='IssueAuthor']")),
            "participants": participants,
            "signers": signers,
            "object": obj,
            "used_norms": [
                (n.text or "").strip()
                for n in root.xpath("./*[local-name()='UsedNorms']/*[local-name()='UsedNorm']")
                if (n.text or "").strip()
            ],
            "decision_docs": _pzp_doc_list(root, "ProjectDecisionDocuments"),
            "initial_docs": _pzp_doc_list(root, "ProjectInitialDocuments"),
            "survey_docs": _pzp_doc_list(root, "EngineeringSurveyDocuments"),
            "sections": sections,
            "designer_notes": designer_notes,
            "assurance": " ".join(assurance_parts),
        },
        "items": [],
    }


CONSTRUCTION_TYPE_MAP = {
    "1": "Строительство",
    "2": "Реконструкция",
    "3": "Капитальный ремонт",
    "4": "Снос",
    "5": "Сохранение объекта культурного наследия",
}

LEGAL_GROUP_MAP = {
    "Main": "Основные нормативы",
    "Metodology": "Методики",
    "Overheads": "Накладные расходы",
    "Profits": "Сметная прибыль",
    "Indexes": "Индексы",
    "Industry": "Отраслевые нормативы",
    "Other": "Прочие нормативы",
}


def _price_level_str(node):
    """TPriceLevel -> строка вида '01.04.2026' или 'II кв. 2026'."""
    if node is None:
        return ""
    y = _txt(node, "./*[local-name()='Year']")
    if not y:
        return ""
    m = _txt(node, "./*[local-name()='Month']")
    q = _txt(node, "./*[local-name()='Quarter']")
    d = _txt(node, "./*[local-name()='Day']")
    if d and m:
        return "%02d.%02d.%s" % (int(d), int(m), y)
    if q:
        romans = {"1": "I", "2": "II", "3": "III", "4": "IV"}
        return "%s кв. %s" % (romans.get(q, q), y)
    if m:
        return "%02d.%s" % (int(m), y)
    return y


def _extract_pz_object(root):
    """Извлекает ObjectDescription ПЗ (NonIndustrialObject / IndustrialObject / LinearObject)."""
    obj_nodes = root.xpath(
        ".//*[local-name()='ObjectDescription']/*[local-name()='NonIndustrialObject' "
        "or local-name()='IndustrialObject' or local-name()='LinearObject']"
    )
    obj = obj_nodes[0] if obj_nodes else None
    if obj is None:
        return {}

    tei_list = []
    for is_main, xp in ((True, "MainTEI"), (False, "AdditionalTEI")):
        for t in obj.xpath("./*[local-name()='%s']" % xp):
            tei_list.append({
                "name": _txt(t, "./*[local-name()='Name']"),
                "measure": _txt(t, "./*[local-name()='Measure']"),
                "value": _txt(t, "./*[local-name()='Value']"),
                "old_value": _txt(t, "./*[local-name()='OldValue']"),
                "unit_cost": _flt(_txt(t, "./*[local-name()='UnitCost']")),
                "main": is_main,
            })

    addr = obj.xpath("./*[local-name()='Address'] | ./*[local-name()='ObjectAddress']")
    addr_node = addr[0] if addr else None

    def _a(xp):
        return _txt(addr_node, xp) if addr_node is not None else ""

    resources = [
        {
            "name": _txt(rs, "./*[local-name()='Name']"),
            "measure": _txt(rs, "./*[local-name()='Measure']"),
            "value": _txt(rs, "./*[local-name()='Value']"),
        }
        for rs in obj.xpath(".//*[local-name()='Resources']/*[local-name()='Resource']")
    ]

    # Части сложного объекта (ObjectParts/ObjectPart) — для перекрестных проверок PX-02
    parts = [
        {
            "name": _txt(p, "./*[local-name()='Name']"),
            "measure": _txt(p, "./*[local-name()='Measure']"),
            "value": _txt(p, "./*[local-name()='Value']"),
        }
        for p in obj.xpath("./*[local-name()='ObjectParts']/*[local-name()='ObjectPart']")
    ]

    construction_type_raw = _txt(obj, "./*[local-name()='ConstructionType']")
    obj_kind = etree.QName(obj).localname
    kind_label = {
        "NonIndustrialObject": "Объект непроизводственного назначения",
        "IndustrialObject": "Объект производственного назначения",
        "LinearObject": "Линейный объект",
    }.get(obj_kind, "")

    return {
        "kind": kind_label,
        "name": _txt(obj, "./*[local-name()='Name']"),
        "construction_type": CONSTRUCTION_TYPE_MAP.get(construction_type_raw, construction_type_raw),
        "address": {
            "region": _a("./*[local-name()='Region']"),
            "district": _a("./*[local-name()='District']"),
            "city": _a("./*[local-name()='City']"),
            "settlement": _a("./*[local-name()='Settlement']"),
            "street": _a("./*[local-name()='Street']"),
            "building": _a("./*[local-name()='Building']"),
            "price_zone": _a(".//*[local-name()='PriceZone']/*[local-name()='SubRegionName']"),
            "territory_sign": _a("./*[local-name()='TerritorySign']"),
            "note": _a("./*[local-name()='Note']"),
        },
        "functions_note": _txt(obj, ".//*[local-name()='Functions']/*[local-name()='FunctionsNote']"),
        "functions_class": _txt(obj, ".//*[local-name()='Functions']/*[local-name()='FunctionsClass']"),
        "tei": tei_list,
        "resources": resources,
        "parts": parts,
    }


def _extract_pz_finance(root):
    """Источники финансирования (FinanceSource)."""
    out = []
    fs = root.xpath(".//*[local-name()='ExplanatoryNoteEstimate']/*[local-name()='FinanceSource']")
    fs = fs[0] if fs else None
    if fs is None:
        return out
    for bs in fs.xpath("./*[local-name()='BudgetSource']"):
        out.append({
            "kind": "Бюджетные средства",
            "level": _txt(bs, "./*[local-name()='BudgetLevel']"),
            "ratio": _flt(_txt(bs, "./*[local-name()='SourceRatio']")),
        })
    for sc in fs.xpath("./*[local-name()='StateCustomerSource']"):
        out.append({
            "kind": "Средства государственного заказчика",
            "level": _txt(sc, "./*[local-name()='Owner']"),
            "ratio": _flt(_txt(sc, "./*[local-name()='SourceRatio']")),
        })
    for ps in fs.xpath("./*[local-name()='PrivateSource']"):
        out.append({
            "kind": "Частные средства",
            "level": "",
            "ratio": _flt(_txt(ps, "./*[local-name()='SourceRatio']")),
        })
    comment = _txt(fs, "./*[local-name()='FinanceComment']")
    if comment:
        out.append({"kind": "Примечание", "level": comment, "ratio": 0.0})
    return out


def _extract_pz_legal(root):
    """Применённые сметные нормативы (Legal/*: Main, Metodology, Overheads, Profits, Indexes, ...)."""
    out = []
    legal = root.xpath(".//*[local-name()='ExplanatoryNoteEstimate']/*[local-name()='Legal']")
    legal = legal[0] if legal else None
    if legal is None:
        return out
    for lg in legal:
        tag = etree.QName(lg).localname
        date_nodes = lg.xpath("./*[local-name()='Date']")
        out.append({
            "group": LEGAL_GROUP_MAP.get(tag, tag),
            "name": _txt(lg, "./*[local-name()='Name']"),
            "norm_type": _txt(lg, "./*[local-name()='Type']"),
            "num": _txt(lg, "./*[local-name()='Num']"),
            "date": _extract_tdate(date_nodes[0] if date_nodes else None),
            "orders": _txt(lg, "./*[local-name()='Orders']"),
            "rate": _txt(lg, "./*[local-name()='Rate']"),
            "item_number": _txt(lg, "./*[local-name()='ItemNumber']"),
        })
    return out


def _extract_pz_coefficients(root):
    """Поправочные коэффициенты (Coefficients/Coefficient)."""
    out = []
    for co in root.xpath(".//*[local-name()='Coefficients']/*[local-name()='Coefficient']"):
        values = {}
        for v in co.xpath("./*[local-name()='Values']/*[local-name()='Value']"):
            target = _txt(v, "./*[local-name()='Target']")
            if target:
                values[target] = _txt(v, "./*[local-name()='CoefValue']")
        out.append({
            "name": _txt(co, "./*[local-name()='Name']"),
            "reason": _txt(co, "./*[local-name()='Reason']"),
            "values": values,
        })
    return out


def _extract_pz_cost_summary(root):
    """Сводка сметной стоимости (CostSummary) в текущем и базисном уровнях цен."""
    cs = root.xpath(".//*[local-name()='ExplanatoryNoteEstimate']/*[local-name()='CostSummary']")
    cs = cs[0] if cs else None
    result = {}
    if cs is None:
        return result
    field_map = {
        "Total": "total",
        "ConstructionWorks": "construction_works",
        "Equipment": "equipment",
        "OtherCosts": "other_costs",
        "DesignAndSurveyWorks": "design_survey_works",
        "Vat": "vat",
    }
    for tag, key in field_map.items():
        nodes = cs.xpath("./*[local-name()='%s']" % tag)
        if not nodes:
            continue
        cur = _flt(_txt(nodes[0], "./*[local-name()='CurrentLevelPrice']"))
        base = _flt(_txt(nodes[0], "./*[local-name()='BasicLevelPrice']"))
        if cur:
            result[key] = cur
        if base:
            result["%s_base" % key] = base
    return result


def _extract_pz_signatures(root):
    sig = root.xpath(".//*[local-name()='Signatures']")
    sig = sig[0] if sig else None
    if sig is None:
        return {}

    def _ext(xp):
        node = sig.xpath(xp)
        node = node[0] if node else None
        if node is None:
            return {}
        return {
            "name": _txt(node, "./*[local-name()='Name']"),
            "position": _txt(node, "./*[local-name()='Position']"),
        }

    return {
        "compose": _ext("./*[local-name()='ComposeFIO']"),
        "verify": _ext("./*[local-name()='VerifyFIO']"),
    }


def _extract_pz_extras(root):
    """Полный разбор содержательной части ПЗ к сметной документации (ExplanatoryNoteEstimate-4_01)."""
    enote = root.xpath(".//*[local-name()='ExplanatoryNoteEstimate']")
    enote = enote[0] if enote else None
    is_correction = _txt(enote, "./*[local-name()='IsCorrection']").lower() == "true" if enote is not None else False

    designer_note = []
    for tb in root.xpath(".//*[local-name()='DesignerNote']"):
        if tb.text and tb.text.strip():
            designer_note.append(tb.text.strip())

    finance = _extract_pz_finance(root)

    basic_node = enote.xpath("./*[local-name()='BasicPriceLevel']")[0] if enote is not None and enote.xpath("./*[local-name()='BasicPriceLevel']") else None
    cur_node = enote.xpath("./*[local-name()='CurrentPriceLevel']")[0] if enote is not None and enote.xpath("./*[local-name()='CurrentPriceLevel']") else None

    pz = {
        "object": _extract_pz_object(root),
        "finance_sources": finance,
        "legal": _extract_pz_legal(root),
        "coefficients": _extract_pz_coefficients(root),
        "basic_price_level": _price_level_str(basic_node),
        "current_price_level": _price_level_str(cur_node),
        "calculation_method": _txt(cur_node, "./*[local-name()='CalculationMethod']") if cur_node is not None else "",
        "cost_summary": _extract_pz_cost_summary(root),
        "signatures": _extract_pz_signatures(root),
        "is_correction": is_correction,
        "designer_note": designer_note,
    }
    return pz


def parse_gge_document(filename: str, xml_bytes: bytes) -> dict:
    """Разбирает любой документ ГГЭ (ЛС, ОСР, ССР, КА, ВОР, ПЗ сметная, ПЗ проектная) по XSD-схемам Минстроя."""
    root = etree.fromstring(xml_bytes)
    meta_type = _txt(root, ".//*[local-name()='Meta']/*[local-name()='File']/*[local-name()='Type']")

    type_map = {
        "ЛС": "ЛСР",
        "ОСР": "ОСР",
        "ССР": "ССРСС",
        "КА": "КА",
        "Ведомость объемов работ": "ВОР",
        "Пояснительная записка": "ПЗ",
        "ПЗ": "ПЗ",
    }
    if etree.QName(root).localname == "ExplanatoryNote":
        # ПЗ проектной документации: корень ExplanatoryNote, блока Meta/File/Type нет
        doc_type = "ПЗ проектная"
    else:
        doc_type = type_map.get(meta_type, "ЛСР")

    if doc_type == "ПЗ":
        # ПЗ двух видов: сметная (содержит блок ExplanatoryNoteEstimate — парсим полностью)
        # и проектная (не парсим и в обработчик не включаем). Различаем по наличию сметной части.
        schema_loc = " ".join(str(v) for v in root.attrib.values())
        if root.xpath("./*[local-name()='ExplanatoryNoteEstimate']") or "ExplanatoryNoteEstimate" in schema_loc:
            doc_type = "ПЗ сметная"
        else:
            doc_type = "ПЗ проектная"
    construction_name, object_name = _extract_construction_and_object(root, doc_type)
    header_meta = _extract_common_header_meta(root)

    # 1. ЛОКАЛЬНЫЙ СМЕТНЫЙ РАСЧЕТ (БИМ / РИМ)
    if doc_type == "ЛСР":
        schema_loc = " ".join(str(v) for v in root.attrib.values())
        if "ResourceIndexMethod" in schema_loc:
            method = "РИМ"
        elif "BaseIndexMethod" in schema_loc:
            method = "БИМ"
        else:
            method = "БИМ" if root.xpath(".//*[local-name()='IndexType']") else "РИМ"
        full_num = _txt(root, ".//*[local-name()='Estimate']/*[local-name()='Num']") or Path(filename).stem
        s_num = _short_num(full_num, filename)
        name = _txt(root, ".//*[local-name()='Estimate']/*[local-name()='Name']")
        costs = _extract_lsr_costs(root)

        snb_name = (
            _txt(root, ".//*[local-name()='Legal']/*[local-name()='Main']/*[local-name()='Name']")
            or _txt(root, ".//*[local-name()='SNB']/*[local-name()='Name']")
        )
        snb_reg_num = (
            _txt(root, ".//*[local-name()='Legal']/*[local-name()='Main']/*[local-name()='Num']")
            or _txt(root, ".//*[local-name()='SNB']/*[local-name()='Num']")
        )
        snb_reg_date = (
            _extract_tdate(_find_first(root, ".//*[local-name()='Legal']/*[local-name()='Main']/*[local-name()='Date']"))
            or _extract_tdate(_find_first(root, ".//*[local-name()='SNB']/*[local-name()='Date']"))
        )
        snb_addon = (
            _txt(root, ".//*[local-name()='Legal']/*[local-name()='Main']/*[local-name()='Orders']")
            or _txt(root, ".//*[local-name()='Legal']/*[local-name()='Changes']/*[last()]/*[local-name()='Num']")
            or _txt(root, ".//*[local-name()='SNB']/*[local-name()='Addon']")
        )

        cur_year = _txt(root, ".//*[local-name()='PriceLevelCur']/*[local-name()='Year']")
        base_year = _txt(root, ".//*[local-name()='PriceLevelBase']/*[local-name()='Year']")

        base_price_date = (
                _extract_tdate(_find_first(root, ".//*[local-name()='PriceLevelBase']/*[local-name()='Date']"))
                or _extract_tdate(_find_first(root, ".//*[local-name()='PriceLevelBase']"))
        )

        cur_quarter = _txt(root, ".//*[local-name()='PriceLevelCur']/*[local-name()='Quarter']")
        cur_date = _extract_tdate(_find_first(root, ".//*[local-name()='PriceLevelCur']/*[local-name()='Date']"))
        if cur_year and cur_quarter:
            cur_price_level = f"{cur_year}-Q{cur_quarter}"
        else:
            cur_price_level = (
                cur_quarter
                or cur_date
                or _txt(root, ".//*[local-name()='CurrentPriceLevel']")
            )

        items = []
        sections = []
        global_idx = 0

        sec_nodes = root.xpath(".//*[local-name()='Section']")
        if sec_nodes:
            for s_idx, sec_node in enumerate(sec_nodes, start=1):
                sec_num = _txt(sec_node, "./*[local-name()='Code']") or _txt(sec_node, "./*[local-name()='Num']", str(s_idx))
                sec_name = _txt(sec_node, "./*[local-name()='Name']", f"Раздел {sec_num}")
                sec_totals = _extract_section_totals(sec_node)
                sec_items = []

                for item_el in sec_node.xpath("./*[local-name()='Items']/*[local-name()='Item']"):
                    global_idx += 1
                    parsed_it = _parse_lsr_item(item_el, global_idx, sec_num=sec_num, sec_name=sec_name)
                    if parsed_it is not None:
                        items.append(parsed_it)
                        sec_items.append(parsed_it)

                sections.append({
                    "num": sec_num,
                    "name": sec_name,
                    "totals": sec_totals,
                    **sec_totals,
                    "items": sec_items,
                })
        else:
            for idx, item_el in enumerate(
                root.xpath(".//*[local-name()='Items']/*[local-name()='Item']"), start=1
            ):
                parsed_it = _parse_lsr_item(item_el, idx)
                if parsed_it is not None:
                    items.append(parsed_it)

        export_dt = _txt(root, "./*[local-name()='ExportDateTime']")
        smeta_date = (
            _extract_tdate(_find_first(root, ".//*[local-name()='Estimate']/*[local-name()='Date']"))
            or _extract_tdate(_find_first(root, ".//*[local-name()='Date']"))
            or (export_dt[:10] if len(export_dt) >= 10 else "")
        )


        return {
            "doc_type": "ЛСР",
            "method": method,
            "date": smeta_date,
            "current_price_level": cur_price_level,
            "snb_name": snb_name,
            "snb_reg_num": snb_reg_num,
            "snb_reg_date": snb_reg_date,
            "snb_addon": snb_addon,
            "filename": filename,
            "short_num": s_num,
            "full_num": full_num,
            "name": name,
            "construction_name": construction_name,
            "object_name": object_name,
            "price_level": "current",
            **header_meta,
            "costs": costs,
            **{k: v for k, v in costs.items() if k.endswith("_rub")},
            "sections": sections,
            "items": items,
            "base_year": base_year,
            "base_price_year": base_year,
            "base_price_date": base_price_date,
        }

    # 2. ВЕДОМОСТЬ ОБЪЕМОВ РАБОТ (ВОР)
    if doc_type == "ВОР":
        full_num = _txt(root, "./*[local-name()='Num']") or Path(filename).stem
        reason_doc = _txt(root, "./*[local-name()='Reason']")

        files_by_id = {}
        file_entries = []
        for f_node in root.xpath("./*[local-name()='Files']/*[local-name()='File']"):
            f_id = _txt(f_node, "./*[local-name()='ID']")
            f_name = _txt(f_node, "./*[local-name()='FileName']")
            file_entries.append({"id": f_id, "filename": f_name})
            if f_id and f_name:
                files_by_id[f_id] = f_name

        items = []
        for work in root.xpath(".//*[local-name()='Works']/*[local-name()='Work']"):
            work_links = []
            raw_links = []
            for lnk in work.xpath("./*[local-name()='Links']/*[local-name()='Link']"):
                f_id = _txt(lnk, "./*[local-name()='FileID']")
                page = _txt(lnk, "./*[local-name()='PageNumber']")
                f_name = files_by_id.get(f_id, "")
                raw_links.append({"file_id": f_id, "file": f_name, "page": page})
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
                "raw_links": raw_links,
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
                    "raw_links": [],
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
            **header_meta,
            "file_entries": file_entries,
            "linked_files": list(files_by_id.values()),
            "items": items,
        }

    # 3. КОНЪЮНКТУРНЫЙ АНАЛИЗ (КАЦ / КА)
    # 3. КОНЪЮНКТУРНЫЙ АНАЛИЗ (КАЦ / КА)
    if doc_type == "КА":
        ka_price_date = (
            _txt(root, ".//*[local-name()='PriceDate']")
            or _txt(root, ".//*[local-name()='PriceLevelCur']/*[local-name()='Date']")
            or _txt(root, "./*[local-name()='Date']")
        )
        items = []
        kac_items = (
            root.xpath("./*[local-name()='Items']/*[local-name()='Item' or local-name()='ItemFSBC']")
            or root.xpath(".//*[local-name()='Sections']/*[local-name()='Section' or local-name()='SectionFSBC']/*[local-name()='Items']/*[local-name()='Item' or local-name()='ItemFSBC']")
        )

        for item in kac_items:
            is_fsbc = etree.QName(item).localname == "ItemFSBC"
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
                    "is_winner": True if is_fsbc else (is_win_str == "true"),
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
                "is_fsbc": is_fsbc,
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
            "price_date": ka_price_date,
            "name": object_name,
            "construction_name": construction_name,
            "object_name": object_name,
            **header_meta,
            "items": items,
        }


    # 4a. ПОЯСНИТЕЛЬНАЯ ЗАПИСКА ПРОЕКТНОЙ ДОКУМЕНТАЦИИ (ExplanatoryNote 01.07) —
    #     парсим форму и содержимое для отображения; в проверки не включаем
    if doc_type == "ПЗ проектная":
        return _parse_pz_project(root, filename, construction_name, object_name, header_meta)

    # 4b. ПОЯСНИТЕЛЬНАЯ ЗАПИСКА К СМЕТНОЙ ДОКУМЕНТАЦИИ (ПЗ сметная)
    if doc_type == "ПЗ сметная":
        full_num = _txt(root, "./*[local-name()='Num']") or Path(filename).stem
        proj_docs = []
        for pd in root.xpath(".//*[local-name()='ProjectDocumentationContent']/*[local-name()='ProjectDocument']"):
            sd_node = _find_first(pd, "./*[local-name()='SummaryData']")

            def _pl(xp):
                """Уровень цен карточки: {'year': 2026, 'quarter': 4}."""
                node = _find_first(sd_node, xp) if sd_node is not None else None
                if node is None:
                    return {}
                return {
                    "year": _txt(node, "./*[local-name()='Year']"),
                    "quarter": _txt(node, "./*[local-name()='Quarter']"),
                }

            proj_docs.append({
                "guid": _txt(pd, "./*[local-name()='GUID']"),
                "doc_type": _txt(pd, "./*[local-name()='DocumentType']"),
                "doc_code": _txt(pd, "./*[local-name()='DocumentCode']"),
                "doc_name": _txt(pd, "./*[local-name()='DocumentName']"),
                "filename": _txt(pd, "./*[local-name()='File']/*[local-name()='FileName']"),
                "total_cost": _flt(_txt(pd, "./*[local-name()='SummaryData']/*[local-name()='TotalCost']")),
                "summary_data": {
                    "total_cost": _flt(_txt(pd, "./*[local-name()='SummaryData']/*[local-name()='TotalCost']")),
                    "basic_price_level": _pl("./*[local-name()='BasicPriceLevel']"),
                    "curent_price_level": _pl("./*[local-name()='CurentPriceLevel']"),
                },
            })

        pz_extras = _extract_pz_extras(root)
        return {
            "doc_type": "ПЗ сметная",
            "filename": filename,
            "short_num": _short_num(full_num, filename),
            "full_num": full_num,
            "name": object_name or construction_name,
            "construction_name": construction_name,
            "object_name": object_name,
            **header_meta,
            "project_documents": proj_docs,
            "pz": pz_extras,
            "total_current": _flt(_txt(root, ".//*[local-name()='CostSummary']/*[local-name()='Total']/*[local-name()='CurrentLevelPrice']")),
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
            **header_meta,
            "costs": sum_costs,
            **sum_costs,
            "items": linked_estimates,
        }

    return {"doc_type": doc_type, "filename": filename, **header_meta, "items": []}


def parse_uploaded_package(files_data: list[tuple[str, bytes]]) -> dict:
    """Принимает список (filename, bytes) и формирует структурированный пакет для аудита и фронтенда."""
    package = {
        "ЛСР": [],
        "ОСР": [],
        "ССРСС": [],
        "ВОР": [],
        "КА": [],
        "ПЗ сметная": [],
        "ПЗ проектная": [],
        "documents": [],
        "attached_files": [],
        "attached_files_data": {},
    }

    for filename, raw in files_data:
        ext = Path(filename).suffix.lower()
        if ext in (".gge", ".xml"):
            doc = parse_gge_document(filename, raw)
            package[doc["doc_type"]].append(doc)
            package["documents"].append(doc)
        elif ext in (".gsfx", ".zip"):
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                zip_entries: dict[str, bytes] = {}
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    inner_name = info.filename
                    if not (info.flag_bits & 0x800):
                        try:
                            inner_name = inner_name.encode("cp437").decode("cp866")
                        except Exception:
                            pass
                    zip_entries[inner_name] = zf.read(info.filename)

                data_xml_key = next((k for k in zip_entries if Path(k).name.lower() == "data.xml"), None)
                if data_xml_key and is_grandsmeta_xml(zip_entries[data_xml_key]):
                    doc, gs_attachments = parse_grandsmeta_xml(
                        Path(filename).name, zip_entries[data_xml_key], zip_entries
                    )
                    package[doc["doc_type"]].append(doc)
                    package["documents"].append(doc)
                    for att_name, att_bytes in gs_attachments.items():
                        package["attached_files"].append(att_name)
                        package["attached_files_data"][att_name] = att_bytes
                    continue

                for inner_name, file_bytes in zip_entries.items():
                    inner_base = Path(inner_name).name
                    inner_ext = Path(inner_base).suffix.lower()
                    if inner_ext in (".gge", ".xml"):
                        doc = parse_gge_document(inner_base, file_bytes)
                        doc["archive_filename"] = Path(filename).name
                        package[doc["doc_type"]].append(doc)
                        package["documents"].append(doc)
                    else:
                        package["attached_files"].append(inner_base)
                        package["attached_files_data"][inner_base] = file_bytes
        else:
            package["attached_files"].append(Path(filename).name)

    return package
import io
import re
import zipfile
from app.parsers.grand_parser import is_grandsmeta_xml, parse_grandsmeta_xml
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


def _find_first(node: etree._Element | None, xpath: str) -> etree._Element | None:
    """Аналог Element.find, но через xpath — поддерживает предикат [local-name()='X'].

    Element.find использует ограниченный ElementPath, который не принимает
    предикаты вида [local-name()='Tag']; единственный надёжный способ —
    полный xpath через Element.xpath().
    """
    if node is None:
        return None
    res = node.xpath(xpath)
    if not res or not isinstance(res[0], etree._Element):
        return None
    return res[0]


def _short_num(raw_num: str, filename: str) -> str:
    """Извлекает короткий номер сметы вида 01-02-01 или 01-02."""
    for src in (raw_num, filename):
        m = re.search(r"(\d{2}-\d{2}(?:-\d{2})?)", src)
        if m:
            return m.group(1)
    return raw_num.strip()


def _get_tag_value(parent: etree._Element | None, tag_name: str, price_kind: str = "current", allow_plain_for_base: bool = False) -> float:
    if parent is None:
        return 0.0
    price_tag = "PriceBase" if price_kind == "base" else "PriceCurrent"
    nodes = parent.xpath(f".//*[local-name()='{tag_name}']")
    for node in nodes:
        bim_total = node.xpath(f"./*[local-name()='Total']/*[local-name()='{price_tag}']/text()")
        if bim_total and bim_total[0].strip():
            return _flt(bim_total[0])

        bim_direct = node.xpath(f"./*[local-name()='{price_tag}']/text()")
        if bim_direct and bim_direct[0].strip():
            return _flt(bim_direct[0])

        if price_kind == "base" and not allow_plain_for_base:
            continue

        total_child = node.xpath("./*[local-name()='Total']/text()")
        if total_child and total_child[0].strip():
            return _flt(total_child[0])

        if node.text and node.text.strip():
            return _flt(node.text)
    return 0.0



def _extract_item_indices(node: etree._Element | None) -> tuple[list[dict], dict[str, float]]:
    """
    Извлекает применённые индексы из позиции (<Indexes>/<Index> или <Index>)
    для проверок CALC-05-01 .. CALC-05-12.
    """
    if node is None:
        return [], {}

    indices_list: list[dict] = []
    indices_map: dict[str, float] = {}

    for idx_el in node.xpath(".//*[local-name()='Index']"):
        val = _flt(
            _txt(idx_el, "./*[local-name()='Value']")
            or _txt(idx_el, "./*[local-name()='IndexValue']")
            or (idx_el.text or "").strip()
        )
        if val <= 0:
            continue

        idx_type = (
            _txt(idx_el, "./*[local-name()='Type']")
            or _txt(idx_el, "./*[local-name()='Target']")
            or _txt(idx_el, "./*[local-name()='Name']")
            or idx_el.get("type")
            or idx_el.get("target")
            or ""
        ).strip()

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
        elif "смр" in low or low in ("smr", "total"):
            indices_map.setdefault("smr", val)
        else:
            indices_map.setdefault("single", val)

    return indices_list, indices_map


def _extract_tdate(node: etree._Element | None) -> str:
    """Извлекает дату из TDate (<Year><Month><Day>) или строкового значения."""
    if node is None:
        return ""
    y = _txt(node, "./*[local-name()='Year']")
    m = _txt(node, "./*[local-name()='Month']")
    d = _txt(node, "./*[local-name()='Day']")
    if y and m and d:
        return f"{int(d):02d}.{int(m):02d}.{y}"
    if y and m:
        return f"{int(m):02d}.{y}"
    if node.text and node.text.strip():
        return node.text.strip()
    return ""


def _extract_lsr_costs(root: etree._Element) -> dict:
    """Извлекает итоги ЛСР (БИМ и РИМ 3.01) в базисном и текущем уровнях цен."""
    price_nodes = root.xpath(".//*[local-name()='EstimatePrice']")
    price_block = price_nodes[0] if price_nodes else root
    summary_nodes = price_block.xpath("./*[local-name()='Summary']")
    summary_block = summary_nodes[0] if summary_nodes else price_block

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

    def _pair_any(tags: tuple[str, ...], kind: str, target: etree._Element | None = None) -> float:
        blk = target if target is not None else summary_block
        alt_tag = "Base" if kind == "base" else "Current"
        for t in tags:
            v = _get_tag_value(blk, t, kind)
            if v != 0.0:
                return v
            for n in blk.xpath(f".//*[local-name()='{t}']"):
                va = _flt(_txt(n, f"./*[local-name()='{alt_tag}']"))
                if va != 0.0:
                    return va
        return 0.0

    total_cur_rub = _get_block_total("current")
    total_base_rub = _get_block_total("base")

    building_cur_rub = _get_tag_value(price_block, "Building", "current")
    mounting_cur_rub = _get_tag_value(price_block, "Mounting", "current")
    equipment_cur_rub = _get_tag_value(price_block, "Equipment", "current")
    other_cur_rub = (
        _get_tag_value(price_block, "OtherTotal", "current")
        or _get_tag_value(price_block, "Other", "current")
    )

    building_base_rub = _get_tag_value(price_block, "Building", "base")
    mounting_base_rub = _get_tag_value(price_block, "Mounting", "base")
    equipment_base_rub = _get_tag_value(price_block, "Equipment", "base")
    other_base_rub = (
        _get_tag_value(price_block, "OtherTotal", "base")
        or _get_tag_value(price_block, "Other", "base")
    )

    idle_cur_rub = _get_tag_value(price_block, "Idle", "current") or _get_tag_value(root, "Idle", "current")
    idle_base_rub = _get_tag_value(price_block, "Idle", "base") or _get_tag_value(root, "Idle", "base")
    load_cur_rub = _get_tag_value(price_block, "UnderLoad", "current") or _get_tag_value(price_block, "Load", "current")

    no_trans_base = _pair_any(("TotalWithoutTransport", "WithoutTransport"), "base")
    no_trans_cur = _pair_any(("TotalWithoutTransport", "WithoutTransport"), "current")

    mat_base = _pair_any(("Materials",), "base")
    mat_cur = _pair_any(("Materials",), "current")

    tc_mat_base = _pair_any(("MaterialsTC", "TCMaterials"), "base")
    tc_mat_cur = _pair_any(("MaterialsTC", "TCMaterials"), "current")

    tc_equip_base = _pair_any(("EquipmentTC", "TCEquipment"), "base")
    tc_equip_cur = _pair_any(("EquipmentTC", "TCEquipment"), "current")

    mach_base = _pair_any(("MachinesTotal", "Machines"), "base")
    mach_cur = _pair_any(("MachinesTotal", "Machines"), "current")

    otm_surcharge_base = _pair_any(("MachinistSalaryExtra", "SalaryMachAdd", "MachinistsSurcharge"), "base")
    otm_surcharge_cur = _pair_any(("MachinistSalaryExtra", "SalaryMachAdd", "MachinistsSurcharge"), "current")

    nr_base = _pair_any(("Overhead", "Overheads"), "base")
    nr_cur = _pair_any(("Overhead", "Overheads"), "current")

    otm_base = _pair_any(("MachinistSalary", "SalaryMach", "MachinistsSalary"), "base")
    otm_cur = _pair_any(("MachinistSalary", "SalaryMach", "MachinistsSalary"), "current")

    ot_base = _pair_any(("WorkersSalary",), "base")
    ot_cur = _pair_any(("WorkersSalary",), "current")

    direct_base = _pair_any(("Direct",), "base")
    direct_cur = _pair_any(("Direct",), "current")

    sp_base = _pair_any(("Profit", "Profits"), "base")
    sp_cur = _pair_any(("Profit", "Profits"), "current")

    trans_base = _pair_any(("TransportTotal", "Transport", "Transportation"), "base")
    trans_cur = _pair_any(("TransportTotal", "Transport", "Transportation"), "current")

    fot_base = _pair_any(("Salary", "FOT", "WageFund"), "base")
    fot_cur = _pair_any(("Salary", "FOT", "WageFund"), "current")

    zt_total = _flt(
        _txt(summary_block, "./*[local-name()='LaborCosts']")
        or _txt(price_block, ".//*[local-name()='Labor']/*[local-name()='Workers']")
    )
    ztm_total = _flt(
        _txt(summary_block, "./*[local-name()='MachinistLaborCosts']")
        or _txt(price_block, ".//*[local-name()='Labor']/*[local-name()='Machinists']")
    )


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
        "total_rub": round(total_cur_rub, 2),
        "building_rub": round(building_cur_rub, 2),
        "mounting_rub": round(mounting_cur_rub, 2),
        "equipment_rub": round(equipment_cur_rub, 2),
        "other_rub": round(other_cur_rub, 2),
        "idle_total_rub": round(idle_cur_rub, 2),
        "load_total_rub": round(load_cur_rub, 2),
        "total_base_rub": round(total_base_rub, 2),
        "building_base_rub": round(building_base_rub, 2),
        "mounting_base_rub": round(mounting_base_rub, 2),
        "equipment_base_rub": round(equipment_base_rub, 2),
        "other_base_rub": round(other_base_rub, 2),
        "idle_total_base_rub": round(idle_base_rub, 2),
        "total_without_transport_base_rub": round(no_trans_base, 2),
        "total_without_transport_rub": round(no_trans_cur, 2),
        "mat_base_rub": round(mat_base, 2),
        "mat_rub": round(mat_cur, 2),
        "tc_mat_base_rub": round(tc_mat_base, 2),
        "tc_mat_rub": round(tc_mat_cur, 2),
        "tc_equip_base_rub": round(tc_equip_base, 2),
        "tc_equip_rub": round(tc_equip_cur, 2),
        "mach_base_rub": round(mach_base, 2),
        "mach_rub": round(mach_cur, 2),
        "otm_surcharge_base_rub": round(otm_surcharge_base, 2),
        "otm_surcharge_rub": round(otm_surcharge_cur, 2),
        "nr_base_rub": round(nr_base, 2),
        "nr_rub": round(nr_cur, 2),
        "otm_base_rub": round(otm_base, 2),
        "otm_rub": round(otm_cur, 2),
        "ot_base_rub": round(ot_base, 2),
        "ot_rub": round(ot_cur, 2),
        "direct_base_rub": round(direct_base, 2),
        "direct_rub": round(direct_cur, 2),
        "sp_base_rub": round(sp_base, 2),
        "sp_rub": round(sp_cur, 2),
        "trans_base_rub": round(trans_base, 2),
        "transport_rub": round(trans_cur, 2),
        "fot_base_rub": round(fot_base, 2),
        "fot_rub": round(fot_cur, 2),
        "zt_total": round(zt_total, 4),
        "ztm_total": round(ztm_total, 4),
    }

def _extract_section_totals(sec_node: etree._Element) -> dict:
    """Извлекает итоги раздела ЛСР (<SectionPrice> / <Summary>) по XSD 3.01 БИМ и РИМ."""
    sp_nodes = sec_node.xpath("./*[local-name()='SectionPrice']")
    price_block = sp_nodes[0] if sp_nodes else sec_node
    sum_nodes = price_block.xpath("./*[local-name()='Summary']")
    block = sum_nodes[0] if sum_nodes else price_block
    bld_nodes = price_block.xpath("./*[local-name()='Building']")
    bld_block = bld_nodes[0] if bld_nodes else block

    def _direct_val(parent: etree._Element, tag_name: str, kind: str) -> float:
        p_tag = "PriceBase" if kind == "base" else "PriceCurrent"
        for node in parent.xpath(f"./*[local-name()='{tag_name}']"):
            v_sub = _flt(_txt(node, f"./*[local-name()='{p_tag}']"))
            if v_sub != 0.0:
                return v_sub
            if kind == "current" and node.text and node.text.strip():
                return _flt(node.text)
        return 0.0

    def _pair_val(tag_names: tuple[str, ...], kind: str) -> float:
        alt_p_tag = "Base" if kind == "base" else "Current"
        for t in tag_names:
            val = _get_tag_value(block, t, kind)
            if val != 0.0:
                return val
            for n in block.xpath(f".//*[local-name()='{t}']"):
                v_alt = _flt(_txt(n, f"./*[local-name()='{alt_p_tag}']"))
                if v_alt != 0.0:
                    return v_alt
        return 0.0

    mach_idx = _flt(
        _txt(bld_block, "./*[local-name()='Machines']/*[local-name()='PriceIndex']/*[local-name()='Final']")
        or _txt(bld_block, "./*[local-name()='Machines']/*[local-name()='PriceIndex']/*[local-name()='Value']")
    )
    mat_idx = _flt(
        _txt(bld_block, "./*[local-name()='Materials']/*[local-name()='Price']/*[local-name()='PriceIndex']/*[local-name()='Final']")
        or _txt(bld_block, "./*[local-name()='Materials']/*[local-name()='Price']/*[local-name()='PriceIndex']/*[local-name()='Value']")
    )

    return {
        "total_base": _direct_val(price_block, "Total", "base") or _pair_val(("Total",), "base"),
        "total_cur": _direct_val(price_block, "Total", "current") or _pair_val(("Total",), "current"),
        "building_base": _direct_val(price_block, "Building", "base") or _get_tag_value(price_block, "Building", "base"),
        "building_cur": _direct_val(price_block, "Building", "current") or _get_tag_value(price_block, "Building", "current"),
        "mounting_base": _direct_val(price_block, "Mounting", "base") or _get_tag_value(price_block, "Mounting", "base"),
        "mounting_cur": _direct_val(price_block, "Mounting", "current") or _get_tag_value(price_block, "Mounting", "current"),
        "equip_base": _direct_val(price_block, "Equipment", "base") or _get_tag_value(price_block, "Equipment", "base"),
        "equip_cur": _direct_val(price_block, "Equipment", "current") or _get_tag_value(price_block, "Equipment", "current"),
        "other_base": _direct_val(price_block, "OtherTotal", "base") or _direct_val(price_block, "Other", "base"),
        "other_cur": _direct_val(price_block, "OtherTotal", "current") or _direct_val(price_block, "Other", "current"),
        "direct_base": _pair_val(("Direct",), "base"),
        "direct_cur": _pair_val(("Direct",), "current"),
        "ot_base": _pair_val(("WorkersSalary",), "base"),
        "ot_cur": _pair_val(("WorkersSalary",), "current"),
        "otm_base": _pair_val(("MachinistSalary", "SalaryMach", "MachinistsSalary"), "base"),
        "otm_cur": _pair_val(("MachinistSalary", "SalaryMach", "MachinistsSalary"), "current"),
        "otm_surcharge_base": _pair_val(("MachinistSalaryExtra", "SalaryMachAdd", "MachinistsSurcharge"), "base"),
        "otm_surcharge_cur": _pair_val(("MachinistSalaryExtra", "SalaryMachAdd", "MachinistsSurcharge"), "current"),
        "fot_base": _pair_val(("Salary", "FOT", "WageFund"), "base"),
        "fot_cur": _pair_val(("Salary", "FOT", "WageFund"), "current"),
        "mach_base": _pair_val(("MachinesTotal", "Machines"), "base"),
        "mach_cur": _pair_val(("MachinesTotal", "Machines"), "current"),
        "mat_base": _pair_val(("Materials",), "base"),
        "mat_cur": _pair_val(("Materials",), "current"),
        "nr_base": _pair_val(("Overhead", "Overheads"), "base"),
        "nr_cur": _pair_val(("Overhead", "Overheads"), "current"),
        "sp_base": _pair_val(("Profit", "Profits"), "base"),
        "sp_cur": _pair_val(("Profit", "Profits"), "current"),
        "trans_base": _pair_val(("TransportTotal", "Transport", "Transportation"), "base"),
        "trans_cur": _pair_val(("TransportTotal", "Transport", "Transportation"), "current"),
        "tc_mat_base": _pair_val(("MaterialsTC", "TCMaterials"), "base"),
        "tc_mat_cur": _pair_val(("MaterialsTC", "TCMaterials"), "current"),
        "tc_equip_base": _pair_val(("EquipmentTC", "TCEquipment"), "base"),
        "tc_equip_cur": _pair_val(("EquipmentTC", "TCEquipment"), "current"),
        "mach_index": mach_idx,
        "mat_index": mat_idx,
    }



def _extract_item_totals(item: etree._Element) -> tuple[float, float]:
    """Извлекает (total_base, total_cur) для позиции ЛСР (с учетом структуры БИМ и РИМ 3.01)."""
    base_node = _find_first(item, "./*[local-name()='Totals']/*[local-name()='Base']")
    cur_node = _find_first(item, "./*[local-name()='Totals']/*[local-name()='Current']")
    cost_base = _find_first(item, "./*[local-name()='Cost']/*[local-name()='Totals']/*[local-name()='Base']")
    cost_cur = _find_first(item, "./*[local-name()='Cost']/*[local-name()='Totals']/*[local-name()='Current']")

    ovh_base = _flt(_txt(item, "./*[local-name()='Overheads']/*[local-name()='PriceBase']"))
    prof_base = _flt(_txt(item, "./*[local-name()='Profits']/*[local-name()='PriceBase']"))
    ovh_cur = _flt(_txt(item, "./*[local-name()='Overheads']/*[local-name()='PriceCur']"))
    prof_cur = _flt(_txt(item, "./*[local-name()='Profits']/*[local-name()='PriceCur']"))

    total_base = 0.0
    if base_node is not None and base_node.text and base_node.text.strip():
        total_base = _flt(base_node.text)
    else:
        b_src = base_node if base_node is not None else cost_base
        if b_src is not None:
            direct_b = _flt(_txt(b_src, "./*[local-name()='Direct']"))
            if direct_b == 0.0:
                direct_b = (
                    _flt(_txt(b_src, "./*[local-name()='WorkersSalary']"))
                    + _flt(_txt(b_src, "./*[local-name()='MachinistSalary']"))
                    + _flt(_txt(b_src, "./*[local-name()='Machines']"))
                    + _flt(_txt(b_src, "./*[local-name()='Materials']"))
                )
            total_base = round(direct_b + ovh_base + prof_base, 2)

    total_cur = 0.0
    if cur_node is not None and cur_node.text and cur_node.text.strip():
        total_cur = _flt(cur_node.text)
    else:
        c_src = cur_node if cur_node is not None else cost_cur
        if c_src is not None:
            direct_c = _flt(_txt(c_src, "./*[local-name()='Direct']"))
            if direct_c == 0.0:
                direct_c = (
                    _flt(_txt(c_src, "./*[local-name()='WorkersSalary']"))
                    + _flt(_txt(c_src, "./*[local-name()='MachinistSalary']"))
                    + _flt(_txt(c_src, "./*[local-name()='Machines']"))
                    + _flt(_txt(c_src, "./*[local-name()='Materials']"))
                )
            total_cur = round(direct_c + ovh_cur + prof_cur, 2)

    return total_base, total_cur

def _extract_res_coeffs(res_node: etree._Element | None, item_node: etree._Element | None = None) -> tuple[float, float]:
    """Возвращает (coeff_price, coeff_qty) из <Coefficients><Final> ресурса по XSD БИМ и РИМ 3.01."""
    coeff_price = 1.0
    coeff_qty = 1.0
    for src in (res_node, item_node):
        if src is None:
            continue
        vals = src.xpath("./*[local-name()='Coefficients']/*[local-name()='Final']/*[local-name()='Values']/*[local-name()='Value']")
        if vals:
            for v in vals:
                target = _txt(v, "./*[local-name()='Target']").lower()
                c_val = _flt(_txt(v, "./*[local-name()='CoefValue']"))
                if c_val <= 0:
                    continue
                if "стоим" in target:
                    coeff_price = c_val
                elif "расход" in target:
                    coeff_qty = c_val
                else:
                    coeff_price = c_val
            break
    return coeff_price, coeff_qty


def _parse_lsr_item(
    item: etree._Element,
    idx: int,
    sec_num: str = "",
    sec_name: str = "",
) -> dict | None:
    """Разбирает одну позицию <Item> ЛСР (расценку или отдельную ресурсную позицию)."""
    cost = item.find("Cost")
    vor_links = []
    for qtf_node in item.xpath(".//*[local-name()='QTF']"):
        qtf_file = _txt(qtf_node, "./*[local-name()='FileNameQTF']")
        qtf_nums = [n.text.strip() for n in qtf_node.xpath("./*[local-name()='NumQTF']") if n.text and n.text.strip()]
        if qtf_file or qtf_nums:
            for p in (qtf_nums or [""]):
                vor_links.append({"file": qtf_file, "pos": p})

    has_unlinked_refined = False
    for res in item.xpath(".//*[local-name()='Material' or local-name()='Equipment' or local-name()='Machine']"):
        res_code = _txt(res, "./*[local-name()='Code']")
        if res_code.startswith("ТЦ_") and not res.xpath("./*[local-name()='LinkResource']"):
            has_unlinked_refined = True

    total_base, total_cur = _extract_item_totals(item)
    industry = _txt(item, "./*[local-name()='Industry']")
    indices_list, indices_map = _extract_item_indices(item)
    single_index = indices_map.get("single", 0.0) or _flt(_txt(item, "./*[local-name()='Index']"))

    base_node = _find_first(item, "./*[local-name()='Totals']/*[local-name()='Base']")
    cur_node = _find_first(item, "./*[local-name()='Totals']/*[local-name()='Current']")

    if cost is not None:
        prefix = _txt(cost, "./*[local-name()='Prefix']")
        code = _txt(cost, "./*[local-name()='Code']")
        per_unit = _find_first(cost, "./*[local-name()='PerUnit']")

        ovh_node = _find_first(item, ".//*[local-name()='Overheads']") or _find_first(item, ".//*[local-name()='Overhead']")
        prf_node = _find_first(item, ".//*[local-name()='Profits']") or _find_first(item, ".//*[local-name()='Profit']")

        nr_info = None
        if ovh_node is not None:
            nr_info = {
                "code": _txt(ovh_node, "./*[local-name()='Code']") or _txt(ovh_node, "./*[local-name()='Reason']"),
                "name": _txt(ovh_node, "./*[local-name()='Name']"),
                "rate": _flt(
                    _txt(ovh_node, "./*[local-name()='ValueTotal']")
                    or _txt(ovh_node, "./*[local-name()='Value']")
                    or _txt(ovh_node, "./*[local-name()='Percent']")
                ),
                "base_rate": _flt(_txt(ovh_node, "./*[local-name()='Value']") or _txt(ovh_node, "./*[local-name()='Percent']")),
                "value_base": _flt(_txt(ovh_node, "./*[local-name()='PriceBase']")),
                "value_cur": _flt(_txt(ovh_node, "./*[local-name()='PriceCur']")),
            }

        sp_info = None
        if prf_node is not None:
            sp_info = {
                "code": _txt(prf_node, "./*[local-name()='Code']") or _txt(prf_node, "./*[local-name()='Reason']"),
                "name": _txt(prf_node, "./*[local-name()='Name']"),
                "rate": _flt(
                    _txt(prf_node, "./*[local-name()='ValueTotal']")
                    or _txt(prf_node, "./*[local-name()='Value']")
                    or _txt(prf_node, "./*[local-name()='Percent']")
                ),
                "base_rate": _flt(_txt(prf_node, "./*[local-name()='Value']") or _txt(prf_node, "./*[local-name()='Percent']")),
                "value_base": _flt(_txt(prf_node, "./*[local-name()='PriceBase']")),
                "value_cur": _flt(_txt(prf_node, "./*[local-name()='PriceCur']")),
            }

        sub_resources = []
        res_nodes = (
            cost.xpath("./*[local-name()='ResourcesInternal']/*")
            + cost.xpath("./*[local-name()='Resources']/*")
            + item.xpath("./*[local-name()='Resources']/*")
        )
        for sub_res in res_nodes:
            sr_tag = etree.QName(sub_res).localname
            if sr_tag not in ("Worker", "Machine", "Material", "Equipment", "Transport"):
                continue
            sr_trans_base = 0.0
            sr_trans_cur = 0.0
            for tr_node in sub_res.xpath("./*[local-name()='Transport']"):
                sr_trans_base += _flt(_txt(tr_node, "./*[local-name()='PriceTotalBase']"))
                sr_trans_cur += _flt(_txt(tr_node, "./*[local-name()='PriceTotalCur']"))

            sr_pref = _txt(sub_res, "./*[local-name()='Prefix']")
            sr_code = _txt(sub_res, "./*[local-name()='Code']")
            sr_full = (
                f"{sr_pref}-{sr_code}"
                if sr_pref and sr_code and not sr_code.startswith(sr_pref)
                else (sr_code or sr_pref)
            )
            parent_el = sub_res.getparent()
            parent_tag = etree.QName(parent_el).localname if parent_el is not None else ""
            grandparent_el = parent_el.getparent() if parent_el is not None else None
            grandparent_tag = etree.QName(grandparent_el).localname if grandparent_el is not None else ""

            is_unacc = parent_tag == "Resources"
            is_refined_override = is_unacc and grandparent_tag == "Item"
            sr_coeff_price, sr_coeff_qty = _extract_res_coeffs(sub_res)

            sub_resources.append({
                "res_type": sr_tag,
                "code": sr_full,
                "raw_code": sr_code,
                "name": _txt(sub_res, "./*[local-name()='Name']"),
                "unit": _txt(sub_res, "./*[local-name()='Unit']"),
                "qty_per_unit": _flt(_txt(sub_res, "./*[local-name()='Consumption']")),
                "norm_qty": _flt(_txt(sub_res, "./*[local-name()='Consumption']")),
                "qty": _flt(_txt(sub_res, "./*[local-name()='ConsumptionTotal']") or _txt(sub_res, "./*[local-name()='Consumption']")),
                "price_base_unit": _flt(_txt(sub_res, "./*[local-name()='PricePerUnitBase']")),
                "price_cur_unit": _flt(_txt(sub_res, "./*[local-name()='PricePerUnitCur']")),
                "coeff_val": sr_coeff_price,
                "coeff_price": sr_coeff_price,
                "coeff_qty": sr_coeff_qty,
                "total_base": _flt(_txt(sub_res, "./*[local-name()='PriceTotalBase']")),
                "total_cur": _flt(_txt(sub_res, "./*[local-name()='PriceTotalCur']")),
                "is_unaccounted": is_unacc,
                "is_refined_override": is_refined_override,
                "id_resource": _txt(sub_res, "./*[local-name()='IDResource']"),
                "id_resource_link": _txt(sub_res, "./*[local-name()='LinkResource']/*[local-name()='IDResourceLink']"),
                "linked_item_num": _txt(sub_res, "./*[local-name()='LinkResource']/*[local-name()='Num']"),
                "transport_base": round(sr_trans_base, 2),
                "transport_cur": round(sr_trans_cur, 2),

            })



        pu_base = _find_first(per_unit, "./*[local-name()='Base']") or per_unit
        pu_nat = _find_first(per_unit, "./*[local-name()='Natural']") or per_unit
        totals_base = _find_first(cost, "./*[local-name()='Totals']/*[local-name()='Base']") or base_node
        totals_cur = _find_first(cost, "./*[local-name()='Totals']/*[local-name()='Current']") or cur_node
        totals_nat = _find_first(cost, "./*[local-name()='Totals']/*[local-name()='Natural']")

        qty_val = _flt(_txt(cost, "./*[local-name()='QuantityTotal']") or _txt(cost, "./*[local-name()='Quantity']"))
        unit_zt_val = _flt(_txt(pu_nat, "./*[local-name()='LaborCosts']"))
        unit_ztm_val = _flt(_txt(pu_nat, "./*[local-name()='MachinistLaborCosts']") or _txt(pu_nat, "./*[local-name()='MachinistsLaborCosts']"))
        zt_val = _flt(_txt(totals_nat, "./*[local-name()='LaborCosts']")) or round(unit_zt_val * qty_val, 4)
        ztm_val = _flt(_txt(totals_nat, "./*[local-name()='MachinistLaborCosts']")) or round(unit_ztm_val * qty_val, 4)

        return {
            "num": _txt(cost, "./*[local-name()='Num']", str(idx)),
            "section_num": sec_num,
            "section_name": sec_name,
            "prefix": prefix,
            "code": f"{prefix} {code}".strip(),
            "name": _txt(cost, "./*[local-name()='Name']"),
            "unit": _txt(cost, "./*[local-name()='Unit']"),
            "qty": qty_val,
            "unit_pz": _flt(_txt(pu_base, "./*[local-name()='Direct']")),
            "unit_ot": _flt(_txt(pu_base, "./*[local-name()='WorkersSalary']")),
            "unit_otm": _flt(_txt(pu_base, "./*[local-name()='MachinistSalary']") or _txt(pu_base, "./*[local-name()='MachinistsSalary']")),
            "unit_em": _flt(_txt(pu_base, "./*[local-name()='Machines']")),
            "unit_mat": _flt(_txt(pu_base, "./*[local-name()='Materials']")),
            "unit_zt": unit_zt_val,
            "unit_ztm": unit_ztm_val,
            "zt": zt_val,
            "ztm": ztm_val,
            "direct_base": _flt(_txt(totals_base, "./*[local-name()='Direct']")),
            "direct_cur": _flt(_txt(totals_cur, "./*[local-name()='Direct']")),
            "ot_base": _flt(_txt(totals_base, "./*[local-name()='WorkersSalary']")),
            "ot_cur": _flt(_txt(totals_cur, "./*[local-name()='WorkersSalary']")),
            "otm_base": _flt(_txt(totals_base, "./*[local-name()='MachinistSalary']") or _txt(totals_base, "./*[local-name()='SalaryMach']")),
            "otm_cur": _flt(_txt(totals_cur, "./*[local-name()='MachinistSalary']") or _txt(totals_cur, "./*[local-name()='SalaryMach']")),
            "em_base": _flt(_txt(totals_base, "./*[local-name()='Machines']")),
            "em_cur": _flt(_txt(totals_cur, "./*[local-name()='Machines']")),
            "mat_base": _flt(_txt(totals_base, "./*[local-name()='Materials']")),
            "mat_cur": _flt(_txt(totals_cur, "./*[local-name()='Materials']")),
            "total_base": total_base,
            "total_cur": total_cur,
            "indices": indices_list,
            "indices_map": indices_map,
            "index_val": single_index,
            "work_type": _txt(item, "./*[local-name()='WorkType']"),
            "summary_type": _txt(item, "./*[local-name()='SummaryType']"),
            "industry": industry,
            "nr": nr_info,
            "sp": sp_info,
            "vor_links": vor_links,
            "has_unlinked_refined": has_unlinked_refined,
            "is_work": True,
            "resources": sub_resources,
        }

   
    res_node = None
    res_tag = ""
    for t in ("Material", "Equipment", "Machine", "Transport", "Other"):
        found = _find_first(item, f"./*[local-name()='{t}']")
        if found is not None:
            res_node = found
            res_tag = t
            break

    if res_node is None:
        return None

    r_pref = _txt(res_node, "./*[local-name()='Prefix']")
    r_code = _txt(res_node, "./*[local-name()='Code']")
    r_full = (
        f"{r_pref}-{r_code}"
        if r_pref and r_code and not r_code.startswith(r_pref)
        else (r_code or r_pref)
    )
    qty_per_unit = _flt(
        _txt(res_node, "./*[local-name()='Consumption']")
        or _txt(res_node, "./*[local-name()='Quantity']")
    )
    qty = _flt(
        _txt(res_node, "./*[local-name()='ConsumptionTotal']")
        or _txt(res_node, "./*[local-name()='Consumption']")
        or _txt(res_node, "./*[local-name()='Quantity']")
    )
  
    price_base_unit = _flt(_txt(res_node, "./*[local-name()='PricePerUnitBase']"))
    price_cur_unit = _flt(_txt(res_node, "./*[local-name()='PricePerUnitCur']"))

    res_trans_base = 0.0
    res_trans_cur = 0.0
    for tr_node in res_node.xpath("./*[local-name()='Transport']"):
        res_trans_base += _flt(_txt(tr_node, "./*[local-name()='PriceTotalBase']"))
        res_trans_cur += _flt(_txt(tr_node, "./*[local-name()='PriceTotalCur']"))

    res_price_total_base = _flt(_txt(res_node, "./*[local-name()='PriceTotalBase']"))
    res_price_total_cur = _flt(_txt(res_node, "./*[local-name()='PriceTotalCur']"))

    t_base = res_price_total_base if res_price_total_base != 0.0 else total_base
    t_cur = res_price_total_cur if res_price_total_cur != 0.0 else total_cur

    res_idx_list, res_idx_map = _extract_item_indices(res_node)
    merged_idx_list = res_idx_list or indices_list
    merged_idx_map = {**indices_map, **res_idx_map}
    res_single_idx = (
        merged_idx_map.get("single", 0.0)
        or single_index
        or _flt(_txt(res_node, "./*[local-name()='Index']"))
    )
    gosr_code = _txt(res_node, "./*[local-name()='GroupCode']") or _txt(res_node, "./*[local-name()='GOSRCode']")
    gosr_index = _flt(_txt(res_node, "./*[local-name()='GOSRIndex']")) or res_single_idx

    mach_node = _find_first(res_node, "./*[local-name()='Machinist']")
    machinist_info = None
    if mach_node is not None:
        m_pref = _txt(mach_node, "./*[local-name()='Prefix']")
        m_code = _txt(mach_node, "./*[local-name()='Code']")
        m_full = (
            f"{m_pref}-{m_code}"
            if m_pref and m_code and not m_code.startswith(m_pref)
            else (m_code or m_pref)
        )
        m_coeff_price, m_coeff_qty = _extract_res_coeffs(mach_node)
        machinist_info = {
            "code": m_full,
            "name": _txt(mach_node, "./*[local-name()='Name']"),
            "grade": _flt(_txt(mach_node, "./*[local-name()='Grade']")),
            "count": _flt(_txt(mach_node, "./*[local-name()='Count']")),
            "qty_per_unit": _flt(_txt(mach_node, "./*[local-name()='Consumption']")),
            "qty_total": _flt(_txt(mach_node, "./*[local-name()='ConsumptionTotal']")),
            "unit": _txt(mach_node, "./*[local-name()='Unit']"),
            "price_base_unit": _flt(_txt(mach_node, "./*[local-name()='PricePerUnitBase']")),
            "price_cur_unit": _flt(_txt(mach_node, "./*[local-name()='PricePerUnitCur']")),
            "total_base": _flt(_txt(mach_node, "./*[local-name()='PriceTotalBase']")),
            "total_cur": _flt(_txt(mach_node, "./*[local-name()='PriceTotalCur']")),
            "coeff_price": m_coeff_price,
            "coeff_qty": m_coeff_qty,
        }


    res_coeff_price, res_coeff_qty = _extract_res_coeffs(res_node, item)

    id_res_link = (
        _txt(res_node, "./*[local-name()='LinkResource']/*[local-name()='IDResourceLink']")
        or _txt(item, "./*[local-name()='LinkResource']/*[local-name()='IDResourceLink']")
    )
    linked_item_num = (
        _txt(res_node, "./*[local-name()='LinkResource']/*[local-name()='Num']")
        or _txt(item, "./*[local-name()='LinkResource']/*[local-name()='Num']")
    )

    return {
        "num": _txt(res_node, "./*[local-name()='Num']", str(idx)),
        "section_num": sec_num,
        "section_name": sec_name,
        "prefix": r_pref,
        "code": r_full,
        "name": _txt(res_node, "./*[local-name()='Name']"),
        "unit": _txt(res_node, "./*[local-name()='Unit']"),
        "qty": qty,
        "qty_per_unit": qty_per_unit,
        "price_base_unit": price_base_unit,
        "price_cur_unit": price_cur_unit,
        "coeff_val": res_coeff_price,
        "coeff_price": res_coeff_price,
        "coeff_qty": res_coeff_qty,
        "total_base": t_base,
        "total_cur": t_cur,
        "item_total_base": total_base,
        "item_total_cur": total_cur,
        "transport_base": round(res_trans_base, 2),
        "transport_cur": round(res_trans_cur, 2),
        "indices": merged_idx_list,
        "indices_map": merged_idx_map,
        "index_val": res_single_idx,
        "gosr_code": gosr_code,
        "gosr_index": gosr_index,
        "id_resource": _txt(res_node, "./*[local-name()='IDResource']"),
        "id_resource_link": id_res_link,
        "linked_item_num": linked_item_num,
        "vor_links": vor_links,
        "has_unlinked_refined": has_unlinked_refined,
        "is_work": False,
        "res_type": res_tag,
        "work_type": _txt(item, "./*[local-name()='WorkType']"),
        "summary_type": _txt(item, "./*[local-name()='SummaryType']"),
        "industry": industry or _txt(res_node, "./*[local-name()='Industry']"),
        "machinist": machinist_info,
        "resources": [],
    }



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

    if doc_type in ("ПЗ СД", "ПЗ сметная", "ПЗ проектная"):
        obj_name = (
            _txt(root, "./*[local-name()='ObjectDescription']/*/*[local-name()='Name']")
            or _txt(root, ".//*[local-name()='Object']/*[local-name()='Name']")
            or _txt(root, ".//*[local-name()='ObjectName']")
        )
        const_name = (
            _txt(root, ".//*[local-name()='Construction']/*[local-name()='Name']")
            or obj_name
        )
        return const_name, obj_name

    const_name = _txt(root, "./*[local-name()='Name']")
    obj_name = _txt(root, "./*[local-name()='Object']/*[local-name()='Name']") or _txt(root, "./*[local-name()='ObjectName']")
    return const_name, obj_name


def _extract_common_header_meta(root: etree._Element) -> dict:
    """Извлекает общие реквизиты документа для проверок BASE-08-01..BASE-08-17."""
    schema_version = (
        _txt(root, ".//*[local-name()='Meta']/*[local-name()='File']/*[local-name()='SchemaVersion']")
        or _txt(root, ".//*[local-name()='Meta']/*[local-name()='File']/*[local-name()='Version']")
    )
    region_code = (
        _txt(root, ".//*[local-name()='Region']/*[local-name()='RegionCode']")
        or _txt(root, ".//*[local-name()='RegionCode']")
    )
    price_zone = (
        _txt(root, ".//*[local-name()='Region']/*[local-name()='PriceZone']")
        or _txt(root, ".//*[local-name()='PriceZone']")
    )
    municipality = (
        _txt(root, ".//*[local-name()='Region']/*[local-name()='Municipality']")
        or _txt(root, ".//*[local-name()='Municipality']")
    )
    center_name = (
        _txt(root, ".//*[local-name()='Region']/*[local-name()='Center']")
        or _txt(root, ".//*[local-name()='CenterName']")
    )
    object_type = (
        _txt(root, ".//*[local-name()='Object']/*[local-name()='Type']")
        or _txt(root, ".//*[local-name()='ObjectType']")
        or _txt(root, ".//*[local-name()='IndexObjectType']")
        or _txt(root, ".//*[local-name()='ConstructionType']")
    )
    territory_type = (
        _txt(root, ".//*[local-name()='TerritoryType']")
        or _txt(root, ".//*[local-name()='ТerritoryТype']")
        or _txt(root, ".//*[local-name()='Territory']")
        or _txt(root, ".//*[local-name()='Region']/*[local-name()='Territory']")
    )

    signatories = []
    for sig_node in root.xpath(".//*[local-name()='Signatures']/* | .//*[local-name()='Signatory']"):
        fio = (
            _txt(sig_node, "./*[local-name()='FIO']")
            or _txt(sig_node, "./*[local-name()='Name']")
            or (sig_node.text or "").strip()
        )
        if fio:
            signatories.append({"role": etree.QName(sig_node).localname, "fio": fio})

    return {
        "schema_version": schema_version,
        "region_code": region_code,
        "price_zone": price_zone,
        "municipality": municipality,
        "center_name": center_name,
        "object_type": object_type,
        "territory_type": territory_type,
        "signatories": signatories,
    }




# ============ ПЗ ПРОЕКТНОЙ ДОКУМЕНТАЦИИ (схема ExplanatoryNote 01.07) ============
# Только разбор для отображения формы и содержимого; в проверки документ не включается.

PZP_OBJECT_KIND_MAP = {
    "NonIndustrialObject": "Объект непроизводственного назначения",
    "IndustrialObject": "Объект производственного назначения",
    "LinearObject": "Линейный объект",
}

PZP_SECTION_NAMES = {
    # нелинейный объект: разделы 2-13 (ПП РФ №87)
    "nl": {
        "2": "Схема планировочной организации земельного участка",
        "3": "Объемно-планировочные и архитектурные решения",
        "4": "Конструктивные решения",
        "5": "Сведения об инженерном оборудовании, о сетях и системах инженерно-технического обеспечения",
        "6": "Технологические решения",
        "7": "Проект организации строительства (в том числе проект организации работ по сносу объекта)",
        "8": "Мероприятия по охране окружающей среды",
        "9": "Мероприятия по обеспечению пожарной безопасности",
        "10": "Требования к обеспечению безопасной эксплуатации объектов капитального строительства",
        "11": "Мероприятия по обеспечению доступа инвалидов к объекту капитального строительства",
        "12": "Смета на строительство, реконструкцию, капитальный ремонт, снос объекта капитального строительства",
        "13": "Иная документация в случаях, предусмотренных законодательными и иными нормативными правовыми актами",
    },
    # линейный объект: разделы 2-10
    "lin": {
        "2": "Проект полосы отвода",
        "3": "Технологические и конструктивные решения линейного объекта. Искусственные сооружения",
        "4": "Здания, строения и сооружения, входящие в инфраструктуру линейного объекта",
        "5": "Проект организации строительства",
        "6": "Мероприятия по охране окружающей среды",
        "7": "Мероприятия по обеспечению пожарной безопасности",
        "8": "Требования к обеспечению безопасной эксплуатации линейного объекта",
        "9": "Смета на строительство, реконструкцию, капитальный ремонт, снос объекта капитального строительства",
        "10": "Иная документация в случаях, предусмотренных законодательными и иными нормативными правовыми актами",
    },
}

PZP_SECTION5_BLOCKS = {
    "ElectricitySupply": "Электроснабжение",
    "WaterSupply": "Водоснабжение",
    "WaterRemoval": "Водоотведение",
    "HeatingVentilation": "Отопление, вентиляция и кондиционирование воздуха",
    "Communication": "Связь",
    "GasSupply": "Газоснабжение",
}

PZP_ESTIMATE_BLOCKS = {
    "EstimateExplanatoryNote": "Пояснительная записка к сметной документации",
    "SummaryEstimate": "Сводный сметный расчет",
    "ObjectEstimates": "Объектные сметные расчеты",
    "LocalEstimates": "Локальные сметные расчеты",
    "CostsEstimates": "Сметные расчеты на отдельные виды затрат",
}

PZP_OTHER_BLOCKS = {
    "IndustrialSafetyDeclaration": "Декларация промышленной безопасности",
    "HydraulicStructuresSafetyDeclaration": "Декларация безопасности гидротехнических сооружений",
    "CivilDefense": "Мероприятия по гражданской обороне",
    "CounteringTerrorism": "Мероприятия по противодействию терроризму",
    "RadiationNuclearSafety": "Мероприятия по радиационной и ядерной безопасности",
    "SanitarySafety": "Санитарно-эпидемиологические требования",
    "CulturalHeritageSites": "Объекты культурного наследия",
    "LandsReclamation": "Рекультивация земель",
    "BiologicalResourcesImpact": "Воздействие на биологические ресурсы",
    "OtherDocuments": "Иные документы",
}

PZP_SIGNER_ROLES = {
    "ChiefProjectEngineer": "Главный инженер проекта",
    "ChiefProjectArchitect": "Главный архитектор проекта",
    "ChiefProjectEngineerSurvey": "Главный инженер проекта изысканий",
    "Signer": "Подписант",
}


def _pzp_localname(el) -> str:
    try:
        return etree.QName(el).localname
    except ValueError:
        return el.tag


def _pzp_fio(node) -> str:
    """ФИО из элементов Surname/Name/Patronymic."""
    if node is None:
        return ""
    parts = [_txt(node, f"./*[local-name()='{t}']") for t in ("Surname", "Name", "Patronymic")]
    return " ".join(p for p in parts if p)


def _pzp_org_or_person(node) -> dict:
    """Организация / ИП / физическое лицо (tAuthor, tTechnicalCustomer, Developer...)."""
    if node is None:
        return {}
    org = _find_first(node, "./*[local-name()='Organization']")
    ip = _find_first(node, "./*[local-name()='IP']")
    if org is not None:
        return {
            "kind": "Организация",
            "name": _txt(org, "./*[local-name()='FullName']") or _txt(org, "./*[local-name()='AbbreviatedName']"),
            "abbreviated": _txt(org, "./*[local-name()='AbbreviatedName']"),
            "ogrn": _txt(org, "./*[local-name()='OGRN']"),
            "inn": _txt(org, "./*[local-name()='INN']"),
            "kpp": _txt(org, "./*[local-name()='KPP']"),
            "email": _txt(org, "./*[local-name()='Email']"),
        }
    if ip is not None:
        return {
            "kind": "ИП",
            "name": _txt(ip, "./*[local-name()='FullName']") or _pzp_fio(ip),
            "abbreviated": _txt(ip, "./*[local-name()='AbbreviatedName']"),
            "ogrn": _txt(ip, "./*[local-name()='OGRNIP']") or _txt(ip, "./*[local-name()='OGRN']"),
            "inn": _txt(ip, "./*[local-name()='INN']"),
            "kpp": "",
            "email": _txt(ip, "./*[local-name()='Email']"),
        }
    fio = _pzp_fio(node)
    if fio or _txt(node, "./*[local-name()='Email']"):
        return {
            "kind": "Физическое лицо",
            "name": fio,
            "abbreviated": "",
            "ogrn": "",
            "inn": "",
            "kpp": "",
            "email": _txt(node, "./*[local-name()='Email']"),
        }
    return {}


def _pzp_file_list(node, tag: str) -> list[str]:
    """Список 'FileName (FileFormat)' из прямых дочерних элементов tag (File / SignFile)."""
    out = []
    for f in node.xpath(f"./*[local-name()='{tag}']"):
        name = _txt(f, "./*[local-name()='FileName']")
        if not name:
            continue
        fmt = _txt(f, "./*[local-name()='FileFormat']")
        out.append(f"{name} ({fmt})" if fmt else name)
    return out


def _pzp_project_doc(node) -> dict:
    """Документ проектной документации (tProjectDocument): DocName, DocNumber, участники, файлы."""
    participants = []
    for p in node.xpath("./*[local-name()='ProjectDocParticipants']/*[local-name()='DocParticipant']"):
        fio = _pzp_fio(p)
        nopriz = _txt(p, "./*[local-name()='NOPRIZNumber']")
        participants.append(f"{fio} (НОПРИЗ: {nopriz})" if nopriz else fio)
    return {
        "name": _txt(node, "./*[local-name()='DocName']"),
        "code": _txt(node, "./*[local-name()='DocNumber']"),
        "files": _pzp_file_list(node, "File"),
        "sign_files": _pzp_file_list(node, "SignFile"),
        "participants": participants,
    }


def _pzp_doc_list(root, block_tag: str) -> list[dict]:
    """Список tDocument из блока ProjectDecisionDocuments / ProjectInitialDocuments / EngineeringSurveyDocuments."""
    out = []
    for d in root.xpath(f"./*[local-name()='{block_tag}']/*[local-name()='Document']"):
        out.append({
            "type": _txt(d, "./*[local-name()='DocType']"),
            "name": _txt(d, "./*[local-name()='DocName']"),
            "num": _txt(d, "./*[local-name()='DocNumber']"),
            "date": _txt(d, "./*[local-name()='DocDate']"),
            "author": _txt(d, "./*[local-name()='DocIssueAuthor']"),
            "files": _pzp_file_list(d, "File"),
        })
    return out


def _pzp_text_block(node) -> list[str]:
    """Текст из tTextBlock (SubTitle/Text), без изображений и таблиц."""
    if node is None:
        return []
    parts = []
    subtitle = _txt(node, "./*[local-name()='SubTitle']")
    if subtitle:
        parts.append(subtitle)
    for t in node.xpath("./*[local-name()='Text']"):
        text = (t.text or "").strip()
        if text:
            parts.append(text)
    return parts


def _parse_pzp_object(root) -> dict:
    """Блок объекта капитального строительства (NonIndustrialObject / IndustrialObject / LinearObject)."""
    obj = None
    kind = ""
    for kind_tag, kind_name in PZP_OBJECT_KIND_MAP.items():
        obj = _find_first(root, f"./*[local-name()='{kind_tag}']")
        if obj is not None:
            kind = kind_name
            break
    if obj is None:
        return {}

    tei = []
    for tag in ("PowerIndicator", "TEI"):
        for t in obj.xpath(f"./*[local-name()='{tag}']"):
            tei.append({
                "name": _txt(t, "./*[local-name()='Name']"),
                "measure": _txt(t, "./*[local-name()='Measure']"),
                "value": _txt(t, "./*[local-name()='Value']"),
            })

    resources = []
    for r in obj.xpath("./*[local-name()='Resources']/*[local-name()='Resource']"):
        resources.append({
            "name": _txt(r, "./*[local-name()='Name']"),
            "measure": _txt(r, "./*[local-name()='Measure']"),
            "value": _txt(r, "./*[local-name()='Value']"),
        })

    addr_node = _find_first(obj, "./*[local-name()='Address']/*[local-name()='RussianAddress']")
    if addr_node is None:
        addr_node = _find_first(obj, "./*[local-name()='Address']/*[local-name()='ForeignAddress']")
    address = {}
    if addr_node is not None:
        address = {
            "region": _txt(addr_node, "./*[local-name()='RegionCode']"),
            "oktmo_code": _txt(addr_node, "./*[local-name()='OKTMOCode']"),
            "oktmo_name": _txt(addr_node, "./*[local-name()='OKTMOName']"),
            "note": _txt(addr_node, "./*[local-name()='Note']"),
        }

    return {
        "kind": kind,
        "name": _txt(obj, "./*[local-name()='Name']"),
        "construction_type": CONSTRUCTION_TYPE_MAP.get(_txt(obj, "./*[local-name()='ConstructionType']"), _txt(obj, "./*[local-name()='ConstructionType']")),
        "address": address,
        "functions_note": _txt(obj, "./*[local-name()='Functions']/*[local-name()='FunctionsNote']"),
        "functions_class": _txt(obj, "./*[local-name()='Functions']/*[local-name()='FunctionsClass']"),
        "fire_danger": _txt(obj, "./*[local-name()='FireDangerCategory']"),
        "responsibility_level": _txt(obj, "./*[local-name()='ResponsibilityLevel']"),
        "people_note": _txt(obj, "./*[local-name()='PeoplePermanentStay']/*[local-name()='Text']"),
        "renewable_note": _txt(obj, "./*[local-name()='RenewableSourceInfo']/*[local-name()='Text']"),
        "tei": tei,
        "resources": resources,
    }


def _parse_pzp_sections(proj_node) -> list[dict]:
    """Разделы проектной документации: SectionN -> NotDeveloped / SectionContent (Document, SubSection, блоки)."""
    sections = []
    for sec in proj_node:
        tag = _pzp_localname(sec)
        m = re.match(r"Section(\d+)$", tag)
        if not m:
            continue
        num = m.group(1)

        not_dev = _txt(sec, "./*[local-name()='NotDeveloped']")
        if not_dev:
            sections.append({"num": num, "name": "", "not_developed": True, "groups": []})
            continue

        content = _find_first(sec, "./*[local-name()='SectionContent']")
        if content is None:
            continue

        groups = []
        for block in content:
            bname = _pzp_localname(block)
            if bname == "Document":
                groups.append({"label": "", "docs": [_pzp_project_doc(block)]})
            elif bname == "SubSection":
                groups.append({
                    "label": block.get("Name") or "Подраздел",
                    "docs": [_pzp_project_doc(d) for d in block.xpath("./*[local-name()='Document']")],
                })
            else:
                label = (
                    PZP_SECTION5_BLOCKS.get(bname)
                    or PZP_ESTIMATE_BLOCKS.get(bname)
                    or PZP_OTHER_BLOCKS.get(bname)
                    or bname
                )
                docs = [_pzp_project_doc(d) for d in block.xpath("./*[local-name()='Document']")]
                for sub in block.xpath("./*[local-name()='SubSection']"):
                    docs.extend(_pzp_project_doc(d) for d in sub.xpath("./*[local-name()='Document']"))
                if docs:
                    groups.append({"label": label, "docs": docs})
        sections.append({"num": num, "name": "", "not_developed": False, "groups": groups})
    return sections


def _parse_pz_project(root, filename: str, construction_name: str, object_name: str, header_meta: dict) -> dict:
    """Полный разбор ПЗ проектной документации (корень ExplanatoryNote, схема 01.07).

    Только вывод формы и содержимого; в перекрестные проверки и XSD-валидацию документ не включается.
    """
    full_num = _txt(root, "./*[local-name()='ExplanatoryNoteNumber']") or Path(filename).stem

    obj = _parse_pzp_object(root)

    participants = []
    for el in root:
        tag = _pzp_localname(el)
        if tag in ("Developer", "TechnicalCustomer"):
            info = _pzp_org_or_person(el)
            if info:
                info["role"] = "Застройщик" if tag == "Developer" else "Технический заказчик"
                participants.append(info)

    signers = []
    for s in root.xpath("./*[local-name()='Signers']/*"):
        role = PZP_SIGNER_ROLES.get(_pzp_localname(s), "Подписант")
        signers.append({
            "role": role,
            "fio": _pzp_fio(s),
            "nopriz": _txt(s, "./*[local-name()='NOPRIZNumber']"),
            "email": _txt(s, "./*[local-name()='Email']"),
        })

    # Разделы ПД: имена берём по типу объекта
    proj_node = _find_first(root, ".//*[local-name()='ProjectDocumentation']")
    names_map = PZP_SECTION_NAMES["lin"] if obj.get("kind") == "Линейный объект" else PZP_SECTION_NAMES["nl"]
    sections = _parse_pzp_sections(proj_node) if proj_node is not None else []
    for s in sections:
        s["name"] = names_map.get(s["num"], f"Раздел {s['num']}")

    designer_notes = []
    for dn in root.xpath("./*[local-name()='DesignerNote']"):
        designer_notes.extend(_pzp_text_block(dn))
    assurance_parts = _pzp_text_block(_find_first(root, "./*[local-name()='DesignerAssurance']"))

    return {
        "doc_type": "ПЗ проектная",
        "filename": filename,
        "short_num": _short_num(full_num, filename),
        "full_num": full_num,
        "name": obj.get("name") or object_name or construction_name or "Пояснительная записка (проектная документация)",
        "construction_name": construction_name,
        "object_name": object_name,
        **header_meta,
        "pzp": {
            "schema_version": root.get("SchemaVersion") or "",
            "note_num": full_num,
            "note_year": _txt(root, "./*[local-name()='ExplanatoryNoteYear']"),
            "issue_author": _pzp_org_or_person(_find_first(root, "./*[local-name()='IssueAuthor']")),
            "participants": participants,
            "signers": signers,
            "object": obj,
            "used_norms": [
                (n.text or "").strip()
                for n in root.xpath("./*[local-name()='UsedNorms']/*[local-name()='UsedNorm']")
                if (n.text or "").strip()
            ],
            "decision_docs": _pzp_doc_list(root, "ProjectDecisionDocuments"),
            "initial_docs": _pzp_doc_list(root, "ProjectInitialDocuments"),
            "survey_docs": _pzp_doc_list(root, "EngineeringSurveyDocuments"),
            "sections": sections,
            "designer_notes": designer_notes,
            "assurance": " ".join(assurance_parts),
        },
        "items": [],
    }


CONSTRUCTION_TYPE_MAP = {
    "1": "Строительство",
    "2": "Реконструкция",
    "3": "Капитальный ремонт",
    "4": "Снос",
    "5": "Сохранение объекта культурного наследия",
}

LEGAL_GROUP_MAP = {
    "Main": "Основные нормативы",
    "Metodology": "Методики",
    "Overheads": "Накладные расходы",
    "Profits": "Сметная прибыль",
    "Indexes": "Индексы",
    "Industry": "Отраслевые нормативы",
    "Other": "Прочие нормативы",
}


def _price_level_str(node):
    """TPriceLevel -> строка вида '01.04.2026' или 'II кв. 2026'."""
    if node is None:
        return ""
    y = _txt(node, "./*[local-name()='Year']")
    if not y:
        return ""
    m = _txt(node, "./*[local-name()='Month']")
    q = _txt(node, "./*[local-name()='Quarter']")
    d = _txt(node, "./*[local-name()='Day']")
    if d and m:
        return "%02d.%02d.%s" % (int(d), int(m), y)
    if q:
        romans = {"1": "I", "2": "II", "3": "III", "4": "IV"}
        return "%s кв. %s" % (romans.get(q, q), y)
    if m:
        return "%02d.%s" % (int(m), y)
    return y


def _extract_pz_object(root):
    """Извлекает ObjectDescription ПЗ (NonIndustrialObject / IndustrialObject / LinearObject)."""
    obj_nodes = root.xpath(
        ".//*[local-name()='ObjectDescription']/*[local-name()='NonIndustrialObject' "
        "or local-name()='IndustrialObject' or local-name()='LinearObject']"
    )
    obj = obj_nodes[0] if obj_nodes else None
    if obj is None:
        return {}

    tei_list = []
    for is_main, xp in ((True, "MainTEI"), (False, "AdditionalTEI")):
        for t in obj.xpath("./*[local-name()='%s']" % xp):
            tei_list.append({
                "name": _txt(t, "./*[local-name()='Name']"),
                "measure": _txt(t, "./*[local-name()='Measure']"),
                "value": _txt(t, "./*[local-name()='Value']"),
                "old_value": _txt(t, "./*[local-name()='OldValue']"),
                "unit_cost": _flt(_txt(t, "./*[local-name()='UnitCost']")),
                "main": is_main,
            })

    addr = obj.xpath("./*[local-name()='Address'] | ./*[local-name()='ObjectAddress']")
    addr_node = addr[0] if addr else None

    def _a(xp):
        return _txt(addr_node, xp) if addr_node is not None else ""

    resources = [
        {
            "name": _txt(rs, "./*[local-name()='Name']"),
            "measure": _txt(rs, "./*[local-name()='Measure']"),
            "value": _txt(rs, "./*[local-name()='Value']"),
        }
        for rs in obj.xpath(".//*[local-name()='Resources']/*[local-name()='Resource']")
    ]

    # Части сложного объекта (ObjectParts/ObjectPart) — для перекрестных проверок PX-02
    parts = [
        {
            "name": _txt(p, "./*[local-name()='Name']"),
            "measure": _txt(p, "./*[local-name()='Measure']"),
            "value": _txt(p, "./*[local-name()='Value']"),
        }
        for p in obj.xpath("./*[local-name()='ObjectParts']/*[local-name()='ObjectPart']")
    ]

    construction_type_raw = _txt(obj, "./*[local-name()='ConstructionType']")
    obj_kind = etree.QName(obj).localname
    kind_label = {
        "NonIndustrialObject": "Объект непроизводственного назначения",
        "IndustrialObject": "Объект производственного назначения",
        "LinearObject": "Линейный объект",
    }.get(obj_kind, "")

    return {
        "kind": kind_label,
        "name": _txt(obj, "./*[local-name()='Name']"),
        "construction_type": CONSTRUCTION_TYPE_MAP.get(construction_type_raw, construction_type_raw),
        "address": {
            "region": _a("./*[local-name()='Region']"),
            "district": _a("./*[local-name()='District']"),
            "city": _a("./*[local-name()='City']"),
            "settlement": _a("./*[local-name()='Settlement']"),
            "street": _a("./*[local-name()='Street']"),
            "building": _a("./*[local-name()='Building']"),
            "price_zone": _a(".//*[local-name()='PriceZone']/*[local-name()='SubRegionName']"),
            "territory_sign": _a("./*[local-name()='TerritorySign']"),
            "note": _a("./*[local-name()='Note']"),
        },
        "functions_note": _txt(obj, ".//*[local-name()='Functions']/*[local-name()='FunctionsNote']"),
        "functions_class": _txt(obj, ".//*[local-name()='Functions']/*[local-name()='FunctionsClass']"),
        "tei": tei_list,
        "resources": resources,
        "parts": parts,
    }


def _extract_pz_finance(root):
    """Источники финансирования (FinanceSource)."""
    out = []
    fs = root.xpath(".//*[local-name()='ExplanatoryNoteEstimate']/*[local-name()='FinanceSource']")
    fs = fs[0] if fs else None
    if fs is None:
        return out
    for bs in fs.xpath("./*[local-name()='BudgetSource']"):
        out.append({
            "kind": "Бюджетные средства",
            "level": _txt(bs, "./*[local-name()='BudgetLevel']"),
            "ratio": _flt(_txt(bs, "./*[local-name()='SourceRatio']")),
        })
    for sc in fs.xpath("./*[local-name()='StateCustomerSource']"):
        out.append({
            "kind": "Средства государственного заказчика",
            "level": _txt(sc, "./*[local-name()='Owner']"),
            "ratio": _flt(_txt(sc, "./*[local-name()='SourceRatio']")),
        })
    for ps in fs.xpath("./*[local-name()='PrivateSource']"):
        out.append({
            "kind": "Частные средства",
            "level": "",
            "ratio": _flt(_txt(ps, "./*[local-name()='SourceRatio']")),
        })
    comment = _txt(fs, "./*[local-name()='FinanceComment']")
    if comment:
        out.append({"kind": "Примечание", "level": comment, "ratio": 0.0})
    return out


def _extract_pz_legal(root):
    """Применённые сметные нормативы (Legal/*: Main, Metodology, Overheads, Profits, Indexes, ...)."""
    out = []
    legal = root.xpath(".//*[local-name()='ExplanatoryNoteEstimate']/*[local-name()='Legal']")
    legal = legal[0] if legal else None
    if legal is None:
        return out
    for lg in legal:
        tag = etree.QName(lg).localname
        date_nodes = lg.xpath("./*[local-name()='Date']")
        out.append({
            "group": LEGAL_GROUP_MAP.get(tag, tag),
            "name": _txt(lg, "./*[local-name()='Name']"),
            "norm_type": _txt(lg, "./*[local-name()='Type']"),
            "num": _txt(lg, "./*[local-name()='Num']"),
            "date": _extract_tdate(date_nodes[0] if date_nodes else None),
            "orders": _txt(lg, "./*[local-name()='Orders']"),
            "rate": _txt(lg, "./*[local-name()='Rate']"),
            "item_number": _txt(lg, "./*[local-name()='ItemNumber']"),
        })
    return out


def _extract_pz_coefficients(root):
    """Поправочные коэффициенты (Coefficients/Coefficient)."""
    out = []
    for co in root.xpath(".//*[local-name()='Coefficients']/*[local-name()='Coefficient']"):
        values = {}
        for v in co.xpath("./*[local-name()='Values']/*[local-name()='Value']"):
            target = _txt(v, "./*[local-name()='Target']")
            if target:
                values[target] = _txt(v, "./*[local-name()='CoefValue']")
        out.append({
            "name": _txt(co, "./*[local-name()='Name']"),
            "reason": _txt(co, "./*[local-name()='Reason']"),
            "values": values,
        })
    return out


def _extract_pz_cost_summary(root):
    """Сводка сметной стоимости (CostSummary) в текущем и базисном уровнях цен."""
    cs = root.xpath(".//*[local-name()='ExplanatoryNoteEstimate']/*[local-name()='CostSummary']")
    cs = cs[0] if cs else None
    result = {}
    if cs is None:
        return result
    field_map = {
        "Total": "total",
        "ConstructionWorks": "construction_works",
        "Equipment": "equipment",
        "OtherCosts": "other_costs",
        "DesignAndSurveyWorks": "design_survey_works",
        "Vat": "vat",
    }
    for tag, key in field_map.items():
        nodes = cs.xpath("./*[local-name()='%s']" % tag)
        if not nodes:
            continue
        cur = _flt(_txt(nodes[0], "./*[local-name()='CurrentLevelPrice']"))
        base = _flt(_txt(nodes[0], "./*[local-name()='BasicLevelPrice']"))
        if cur:
            result[key] = cur
        if base:
            result["%s_base" % key] = base
    return result


def _extract_pz_signatures(root):
    sig = root.xpath(".//*[local-name()='Signatures']")
    sig = sig[0] if sig else None
    if sig is None:
        return {}

    def _ext(xp):
        node = sig.xpath(xp)
        node = node[0] if node else None
        if node is None:
            return {}
        return {
            "name": _txt(node, "./*[local-name()='Name']"),
            "position": _txt(node, "./*[local-name()='Position']"),
        }

    return {
        "compose": _ext("./*[local-name()='ComposeFIO']"),
        "verify": _ext("./*[local-name()='VerifyFIO']"),
    }


def _extract_pz_extras(root):
    """Полный разбор содержательной части ПЗ к сметной документации (ExplanatoryNoteEstimate-4_01)."""
    enote = root.xpath(".//*[local-name()='ExplanatoryNoteEstimate']")
    enote = enote[0] if enote else None
    is_correction = _txt(enote, "./*[local-name()='IsCorrection']").lower() == "true" if enote is not None else False

    designer_note = []
    for tb in root.xpath(".//*[local-name()='DesignerNote']"):
        if tb.text and tb.text.strip():
            designer_note.append(tb.text.strip())

    finance = _extract_pz_finance(root)

    basic_node = enote.xpath("./*[local-name()='BasicPriceLevel']")[0] if enote is not None and enote.xpath("./*[local-name()='BasicPriceLevel']") else None
    cur_node = enote.xpath("./*[local-name()='CurrentPriceLevel']")[0] if enote is not None and enote.xpath("./*[local-name()='CurrentPriceLevel']") else None

    pz = {
        "object": _extract_pz_object(root),
        "finance_sources": finance,
        "legal": _extract_pz_legal(root),
        "coefficients": _extract_pz_coefficients(root),
        "basic_price_level": _price_level_str(basic_node),
        "current_price_level": _price_level_str(cur_node),
        "calculation_method": _txt(cur_node, "./*[local-name()='CalculationMethod']") if cur_node is not None else "",
        "cost_summary": _extract_pz_cost_summary(root),
        "signatures": _extract_pz_signatures(root),
        "is_correction": is_correction,
        "designer_note": designer_note,
    }
    return pz


# ---------- ССРСС: выходная форма (главы, итого по главам, всего) ----------

_SSRSS_ROW_KINDS = {
    "LocalEstimate": "ЛСР",
    "ObjectEstimate": "ОСР",
    "Calculation": "СР",
    "Addition": "ДЗ",
}


def _ssrss_prices(node: etree._Element | None) -> dict:
    """Стоимости блока TPriceElements/TItem: строительные, монтажные, оборудование, прочие, всего."""
    return {
        "building": _flt(_txt(node, "./*[local-name()='Building']")),
        "mounting": _flt(_txt(node, "./*[local-name()='Mounting']")),
        "equipment": _flt(_txt(node, "./*[local-name()='Equipment']")),
        "other": _flt(_txt(node, "./*[local-name()='Other']")),
        "total": _flt(_txt(node, "./*[local-name()='Total']")),
    }


def _ssrss_row(node: etree._Element) -> dict:
    """Строка ССРСС: ЛСР / ОСР / СР (калькуляция) / ДЗ (дополнительные затраты)."""
    tag = etree.QName(node).localname
    reason = _txt(node, "./*[local-name()='Reason']")
    link = _txt(node, "./*[local-name()='Link']")
    row = {
        "kind": _SSRSS_ROW_KINDS.get(tag, tag),
        "num": _txt(node, "./*[local-name()='Num']"),
        "reason": reason,
        "name": _txt(node, "./*[local-name()='Name']"),
        "link": link,
        "short_num": _short_num(reason, link),
    }
    row.update(_ssrss_prices(node))
    return row


def _parse_ssrss_chapters(root: etree._Element) -> list[dict]:
    """Главы 1-14 ССРСС со строками, итогом по главе и накопительным итогом."""
    chapters: list[dict] = []
    for i in range(1, 15):
        ch = _find_first(root, f"./*[local-name()='Chapter{i}']")
        if ch is None:
            continue
        rows = []
        for r in ch.xpath(
            "./*[local-name()='LocalEstimate' or local-name()='ObjectEstimate'"
            " or local-name()='Calculation' or local-name()='Addition']"
        ):
            row = _ssrss_row(r)
            # пустые служебные строки (без наименования, обоснования и суммы) не выводим
            if not row["name"] and not row["reason"] and not row["total"]:
                continue
            rows.append(row)
        sub_node = _find_first(ch, "./*[local-name()='SubSummary']")
        chapters.append({
            "num": i,
            "name": _txt(ch, "./*[local-name()='ChapterName']/*[local-name()='ConstantNameChapter']"),
            "custom_name": _txt(ch, "./*[local-name()='ChapterName']/*[local-name()='CustomerNameChapter']"),
            "rows": rows,
            "summary": _ssrss_prices(_find_first(ch, "./*[local-name()='Summary']")),
            "sub_summary": _ssrss_prices(sub_node) if sub_node is not None else None,
        })
    return chapters


_SSRSS_SIGNATURE_ROLES = [
    ("ProjectOrg", "Проектная организация"),
    ("ChiefProjectEngineer", "Главный инженер проекта"),
    ("Chief", "Начальник отдела"),
    ("Customer", "Заказчик"),
    ("Composer", "Составил"),
    ("Verifier", "Проверил"),
]


def _parse_ssrss_signatures(root: etree._Element) -> list[dict]:
    """Подписи из блока Signatures (Name/Position/Department)."""
    sig_node = _find_first(root, "./*[local-name()='Signatures']")
    out: list[dict] = []
    if sig_node is None:
        return out
    known = dict(_SSRSS_SIGNATURE_ROLES)
    for child in sig_node:
        tag = etree.QName(child).localname
        name = _txt(child, "./*[local-name()='Name']")
        if not name:
            continue
        out.append({
            "role": known.get(tag, tag),
            "name": name,
            "position": _txt(child, "./*[local-name()='Position']"),
            "department": _txt(child, "./*[local-name()='Department']"),
        })
    return out


def parse_gge_document(filename: str, xml_bytes: bytes) -> dict:
    """Разбирает любой документ ГГЭ (ЛС, ОСР, ССР, КА, ВОР, ПЗ сметная, ПЗ проектная) по XSD-схемам Минстроя."""
    root = etree.fromstring(xml_bytes)
    meta_type = _txt(root, ".//*[local-name()='Meta']/*[local-name()='File']/*[local-name()='Type']")

    type_map = {
        "ЛС": "ЛСР",
        "ОСР": "ОСР",
        "ССР": "ССРСС",
        "КА": "КА",
        "Ведомость объемов работ": "ВОР",
        "Пояснительная записка": "ПЗ",
        "ПЗ": "ПЗ",
    }
    if etree.QName(root).localname == "ExplanatoryNote":
        # ПЗ проектной документации: корень ExplanatoryNote, блока Meta/File/Type нет
        doc_type = "ПЗ проектная"
    else:
        doc_type = type_map.get(meta_type, "ЛСР")

    if doc_type == "ПЗ":
        # ПЗ двух видов: сметная (содержит блок ExplanatoryNoteEstimate — парсим полностью)
        # и проектная (не парсим и в обработчик не включаем). Различаем по наличию сметной части.
        schema_loc = " ".join(str(v) for v in root.attrib.values())
        if root.xpath("./*[local-name()='ExplanatoryNoteEstimate']") or "ExplanatoryNoteEstimate" in schema_loc:
            doc_type = "ПЗ сметная"
        else:
            doc_type = "ПЗ проектная"
    construction_name, object_name = _extract_construction_and_object(root, doc_type)
    header_meta = _extract_common_header_meta(root)

    # 1. ЛОКАЛЬНЫЙ СМЕТНЫЙ РАСЧЕТ (БИМ / РИМ)
    if doc_type == "ЛСР":
        schema_loc = " ".join(str(v) for v in root.attrib.values())
        if "ResourceIndexMethod" in schema_loc:
            method = "РИМ"
        elif "BaseIndexMethod" in schema_loc:
            method = "БИМ"
        else:
            method = "БИМ" if root.xpath(".//*[local-name()='IndexType']") else "РИМ"
        full_num = _txt(root, ".//*[local-name()='Estimate']/*[local-name()='Num']") or Path(filename).stem
        s_num = _short_num(full_num, filename)
        name = _txt(root, ".//*[local-name()='Estimate']/*[local-name()='Name']")
        costs = _extract_lsr_costs(root)

        snb_name = (
            _txt(root, ".//*[local-name()='Legal']/*[local-name()='Main']/*[local-name()='Name']")
            or _txt(root, ".//*[local-name()='SNB']/*[local-name()='Name']")
        )
        snb_reg_num = (
            _txt(root, ".//*[local-name()='Legal']/*[local-name()='Main']/*[local-name()='Num']")
            or _txt(root, ".//*[local-name()='SNB']/*[local-name()='Num']")
        )
        snb_reg_date = (
            _extract_tdate(_find_first(root, ".//*[local-name()='Legal']/*[local-name()='Main']/*[local-name()='Date']"))
            or _extract_tdate(_find_first(root, ".//*[local-name()='SNB']/*[local-name()='Date']"))
        )
        snb_addon = (
            _txt(root, ".//*[local-name()='Legal']/*[local-name()='Main']/*[local-name()='Orders']")
            or _txt(root, ".//*[local-name()='Legal']/*[local-name()='Changes']/*[last()]/*[local-name()='Num']")
            or _txt(root, ".//*[local-name()='SNB']/*[local-name()='Addon']")
        )

        cur_year = _txt(root, ".//*[local-name()='PriceLevelCur']/*[local-name()='Year']")
        base_year = _txt(root, ".//*[local-name()='PriceLevelBase']/*[local-name()='Year']")

        base_price_date = (
                _extract_tdate(_find_first(root, ".//*[local-name()='PriceLevelBase']/*[local-name()='Date']"))
                or _extract_tdate(_find_first(root, ".//*[local-name()='PriceLevelBase']"))
        )

        cur_quarter = _txt(root, ".//*[local-name()='PriceLevelCur']/*[local-name()='Quarter']")
        cur_date = _extract_tdate(_find_first(root, ".//*[local-name()='PriceLevelCur']/*[local-name()='Date']"))
        if cur_year and cur_quarter:
            cur_price_level = f"{cur_year}-Q{cur_quarter}"
        else:
            cur_price_level = (
                cur_quarter
                or cur_date
                or _txt(root, ".//*[local-name()='CurrentPriceLevel']")
            )

        items = []
        sections = []
        global_idx = 0

        sec_nodes = root.xpath(".//*[local-name()='Section']")
        if sec_nodes:
            for s_idx, sec_node in enumerate(sec_nodes, start=1):
                sec_num = _txt(sec_node, "./*[local-name()='Code']") or _txt(sec_node, "./*[local-name()='Num']", str(s_idx))
                sec_name = _txt(sec_node, "./*[local-name()='Name']", f"Раздел {sec_num}")
                sec_totals = _extract_section_totals(sec_node)
                sec_items = []

                for item_el in sec_node.xpath("./*[local-name()='Items']/*[local-name()='Item']"):
                    global_idx += 1
                    parsed_it = _parse_lsr_item(item_el, global_idx, sec_num=sec_num, sec_name=sec_name)
                    if parsed_it is not None:
                        items.append(parsed_it)
                        sec_items.append(parsed_it)

                sections.append({
                    "num": sec_num,
                    "name": sec_name,
                    "totals": sec_totals,
                    **sec_totals,
                    "items": sec_items,
                })
        else:
            for idx, item_el in enumerate(
                root.xpath(".//*[local-name()='Items']/*[local-name()='Item']"), start=1
            ):
                parsed_it = _parse_lsr_item(item_el, idx)
                if parsed_it is not None:
                    items.append(parsed_it)

        export_dt = _txt(root, "./*[local-name()='ExportDateTime']")
        smeta_date = (
            _extract_tdate(_find_first(root, ".//*[local-name()='Estimate']/*[local-name()='Date']"))
            or _extract_tdate(_find_first(root, ".//*[local-name()='Date']"))
            or (export_dt[:10] if len(export_dt) >= 10 else "")
        )


        return {
            "doc_type": "ЛСР",
            "method": method,
            "date": smeta_date,
            "current_price_level": cur_price_level,
            "snb_name": snb_name,
            "snb_reg_num": snb_reg_num,
            "snb_reg_date": snb_reg_date,
            "snb_addon": snb_addon,
            "filename": filename,
            "short_num": s_num,
            "full_num": full_num,
            "name": name,
            "construction_name": construction_name,
            "object_name": object_name,
            "price_level": "current",
            **header_meta,
            "costs": costs,
            **{k: v for k, v in costs.items() if k.endswith("_rub")},
            "sections": sections,
            "items": items,
            "base_year": base_year,
            "base_price_year": base_year,
            "base_price_date": base_price_date,
        }

    # 2. ВЕДОМОСТЬ ОБЪЕМОВ РАБОТ (ВОР)
    if doc_type == "ВОР":
        full_num = _txt(root, "./*[local-name()='Num']") or Path(filename).stem
        reason_doc = _txt(root, "./*[local-name()='Reason']")

        files_by_id = {}
        file_entries = []
        for f_node in root.xpath("./*[local-name()='Files']/*[local-name()='File']"):
            f_id = _txt(f_node, "./*[local-name()='ID']")
            f_name = _txt(f_node, "./*[local-name()='FileName']")
            file_entries.append({"id": f_id, "filename": f_name})
            if f_id and f_name:
                files_by_id[f_id] = f_name

        items = []
        for work in root.xpath(".//*[local-name()='Works']/*[local-name()='Work']"):
            work_links = []
            raw_links = []
            for lnk in work.xpath("./*[local-name()='Links']/*[local-name()='Link']"):
                f_id = _txt(lnk, "./*[local-name()='FileID']")
                page = _txt(lnk, "./*[local-name()='PageNumber']")
                f_name = files_by_id.get(f_id, "")
                raw_links.append({"file_id": f_id, "file": f_name, "page": page})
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
                "raw_links": raw_links,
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
                    "raw_links": [],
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
            **header_meta,
            "file_entries": file_entries,
            "linked_files": list(files_by_id.values()),
            "items": items,
        }

    # 3. КОНЪЮНКТУРНЫЙ АНАЛИЗ (КАЦ / КА)
    # 3. КОНЪЮНКТУРНЫЙ АНАЛИЗ (КАЦ / КА)
    if doc_type == "КА":
        ka_price_date = (
            _txt(root, ".//*[local-name()='PriceDate']")
            or _txt(root, ".//*[local-name()='PriceLevelCur']/*[local-name()='Date']")
            or _txt(root, "./*[local-name()='Date']")
        )
        items = []
        kac_items = (
            root.xpath("./*[local-name()='Items']/*[local-name()='Item' or local-name()='ItemFSBC']")
            or root.xpath(".//*[local-name()='Sections']/*[local-name()='Section' or local-name()='SectionFSBC']/*[local-name()='Items']/*[local-name()='Item' or local-name()='ItemFSBC']")
        )

        for item in kac_items:
            is_fsbc = etree.QName(item).localname == "ItemFSBC"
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
                    "is_winner": True if is_fsbc else (is_win_str == "true"),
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
                "is_fsbc": is_fsbc,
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
            "price_date": ka_price_date,
            "name": object_name,
            "construction_name": construction_name,
            "object_name": object_name,
            **header_meta,
            "items": items,
        }


    # 4a. ПОЯСНИТЕЛЬНАЯ ЗАПИСКА ПРОЕКТНОЙ ДОКУМЕНТАЦИИ (ExplanatoryNote 01.07) —
    #     парсим форму и содержимое для отображения; в проверки не включаем
    if doc_type == "ПЗ проектная":
        return _parse_pz_project(root, filename, construction_name, object_name, header_meta)

    # 4b. ПОЯСНИТЕЛЬНАЯ ЗАПИСКА К СМЕТНОЙ ДОКУМЕНТАЦИИ (ПЗ сметная)
    if doc_type == "ПЗ сметная":
        full_num = _txt(root, "./*[local-name()='Num']") or Path(filename).stem
        proj_docs = []
        for pd in root.xpath(".//*[local-name()='ProjectDocumentationContent']/*[local-name()='ProjectDocument']"):
            sd_node = _find_first(pd, "./*[local-name()='SummaryData']")

            def _pl(xp):
                """Уровень цен карточки: {'year': 2026, 'quarter': 4}."""
                node = _find_first(sd_node, xp) if sd_node is not None else None
                if node is None:
                    return {}
                return {
                    "year": _txt(node, "./*[local-name()='Year']"),
                    "quarter": _txt(node, "./*[local-name()='Quarter']"),
                }

            proj_docs.append({
                "guid": _txt(pd, "./*[local-name()='GUID']"),
                "doc_type": _txt(pd, "./*[local-name()='DocumentType']"),
                "doc_code": _txt(pd, "./*[local-name()='DocumentCode']"),
                "doc_name": _txt(pd, "./*[local-name()='DocumentName']"),
                "filename": _txt(pd, "./*[local-name()='File']/*[local-name()='FileName']"),
                "total_cost": _flt(_txt(pd, "./*[local-name()='SummaryData']/*[local-name()='TotalCost']")),
                "summary_data": {
                    "total_cost": _flt(_txt(pd, "./*[local-name()='SummaryData']/*[local-name()='TotalCost']")),
                    "basic_price_level": _pl("./*[local-name()='BasicPriceLevel']"),
                    "curent_price_level": _pl("./*[local-name()='CurentPriceLevel']"),
                },
            })

        pz_extras = _extract_pz_extras(root)
        return {
            "doc_type": "ПЗ сметная",
            "filename": filename,
            "short_num": _short_num(full_num, filename),
            "full_num": full_num,
            "name": object_name or construction_name,
            "construction_name": construction_name,
            "object_name": object_name,
            **header_meta,
            "project_documents": proj_docs,
            "pz": pz_extras,
            "total_current": _flt(_txt(root, ".//*[local-name()='CostSummary']/*[local-name()='Total']/*[local-name()='CurrentLevelPrice']")),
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

        result = {
            "doc_type": doc_type,
            "filename": filename,
            "short_num": _short_num(full_num, filename),
            "full_num": full_num,
            "reason": reason_doc,
            "name": object_name or construction_name,
            "construction_name": construction_name,
            "object_name": object_name,
            "price_level": price_level,
            **header_meta,
            "costs": sum_costs,
            **sum_costs,
            "items": linked_estimates,
        }

        # Выходная форма ССРСС: шапка, главы 1-14, итого по главам, всего по расчету, подписи.
        # Правила (CC-01/CC-05) продолжают работать по плоскому списку items.
        if doc_type == "ССРСС":
            result["ssr"] = {
                "customer": _txt(root, "./*[local-name()='Customer']"),
                "price_year": _txt(root, "./*[local-name()='PriceLevel']/*[local-name()='Year']"),
                "price_quarter": _txt(root, "./*[local-name()='PriceLevel']/*[local-name()='Quarter']"),
                "basic_price": basic_flag == "true",
                "created": _txt(root, "./*[local-name()='Created']"),
                "approved": _txt(root, "./*[local-name()='Approved']"),
                "chapters": _parse_ssrss_chapters(root),
                "grand_total": _ssrss_prices(_find_first(root, "./*[local-name()='Summary']")),
                "signatures": _parse_ssrss_signatures(root),
            }
        return result

    return {"doc_type": doc_type, "filename": filename, **header_meta, "items": []}


def parse_uploaded_package(files_data: list[tuple[str, bytes]]) -> dict:
    """Принимает список (filename, bytes) и формирует структурированный пакет для аудита и фронтенда."""
    package = {
        "ЛСР": [],
        "ОСР": [],
        "ССРСС": [],
        "ВОР": [],
        "КА": [],
        "ПЗ сметная": [],
        "ПЗ проектная": [],
        "documents": [],
        "attached_files": [],
        "attached_files_data": {},
    }

    for filename, raw in files_data:
        ext = Path(filename).suffix.lower()
        if ext in (".gge", ".xml"):
            doc = parse_gge_document(filename, raw)
            package[doc["doc_type"]].append(doc)
            package["documents"].append(doc)
        elif ext in (".gsfx", ".zip"):
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                zip_entries: dict[str, bytes] = {}
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    inner_name = info.filename
                    if not (info.flag_bits & 0x800):
                        try:
                            inner_name = inner_name.encode("cp437").decode("cp866")
                        except Exception:
                            pass
                    zip_entries[inner_name] = zf.read(info.filename)

                data_xml_key = next((k for k in zip_entries if Path(k).name.lower() == "data.xml"), None)
                if data_xml_key and is_grandsmeta_xml(zip_entries[data_xml_key]):
                    doc, gs_attachments = parse_grandsmeta_xml(
                        Path(filename).name, zip_entries[data_xml_key], zip_entries
                    )
                    package[doc["doc_type"]].append(doc)
                    package["documents"].append(doc)
                    for att_name, att_bytes in gs_attachments.items():
                        package["attached_files"].append(att_name)
                        package["attached_files_data"][att_name] = att_bytes
                    continue

                for inner_name, file_bytes in zip_entries.items():
                    inner_base = Path(inner_name).name
                    inner_ext = Path(inner_base).suffix.lower()
                    if inner_ext in (".gge", ".xml"):
                        doc = parse_gge_document(inner_base, file_bytes)
                        doc["archive_filename"] = Path(filename).name
                        package[doc["doc_type"]].append(doc)
                        package["documents"].append(doc)
                    else:
                        package["attached_files"].append(inner_base)
                        package["attached_files_data"][inner_base] = file_bytes
        else:
            package["attached_files"].append(Path(filename).name)

    return package
