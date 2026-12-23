from typing import Dict, List, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE, GROUP, RUB_TOLERANCE = "Этап 3. Проверка расчетов", "Проверка расчетов итогов по разделу ЛСР", 0.05
_flt = lambda v: float(str(v).strip().replace(" ", "").replace("\xa0", "").replace(",", ".")) if v not in (None, "") else 0.0
_is_tc = lambda c: str(c or "").strip().upper().startswith(("ТЦ_", "ТЦ-", "КА_", "ПРАЙС", "СЧЕТ", "КП"))
_is_tr = lambda it: str(it.get("res_type") or "") == "Transport" or str(it.get("work_type") or "").lower() == "перевозка" or str(it.get("prefix") or "").upper() in ("ФССЦПГ", "ТССЦПГ") or str(it.get("code") or "").upper().startswith(("ФССЦПГ", "ТССЦПГ", "ПЕРЕВОЗ"))
_is_eq = lambda it: str(it.get("res_type") or "") == "Equipment" or str(it.get("summary_type") or "") == "Оборудование" or str(it.get("work_type") or "") == "Оборудование"
_bucket = lambda it: "equipment" if _is_eq(it) else ("mounting" if "монтаж" in str(it.get("work_type") or "").lower() or str(it.get("summary_type") or "").lower() == "монтажные" else ("other" if any(x in str(it.get("work_type") or "").lower() for x in ("пусконалад", "пнр", "проч")) or str(it.get("summary_type") or "").lower() in ("прочее", "прочие") else "building"))

def _iter_sections(lsr: dict):
    secs = lsr.get("sections")
    if isinstance(secs, list) and secs:
        for i, s in enumerate(secs, 1):
            if isinstance(s, dict):
                yield str(s.get("num") or i), str(s.get("name") or f"Раздел {i}").strip(), (s.get("totals") if isinstance(s.get("totals"), dict) else s), (s.get("items") or list())
        return
    grp: Dict[str, Tuple[str, dict, List[dict]]] = {}
    for it in lsr.get("items") or list():
        if not isinstance(it, dict): continue
        sn, sname = str(it.get("section_num") or "").strip(), str(it.get("section_name") or "").strip()
        if sn or sname:
            grp.setdefault(sn or sname, (sname or f"Раздел {sn}", it.get("section_totals") if isinstance(it.get("section_totals"), dict) else {}, list()))[2].append(it)
    for sn, (sname, st, sitems) in grp.items():
        if st: yield sn, sname, st, sitems

def _sum_section_items(items: List[dict], sec_totals: dict | None = None, method: str = "БИМ") -> Dict[str, float]:
    sec_totals, is_rim = (sec_totals if isinstance(sec_totals, dict) else {}), str(method or "").upper() == "РИМ"
    keys = ("mat_base", "mat_cur", "equip_base", "equip_cur", "tc_mat_base", "tc_mat_cur", "tc_equip_base", "tc_equip_cur", "mach_base", "mach_cur", "otm_surcharge_base", "otm_surcharge_cur", "nr_base", "nr_cur", "otm_base", "otm_cur", "ot_base", "ot_cur", "direct_base", "direct_cur", "sp_base", "sp_cur", "trans_base", "trans_cur", "standalone_trans_base", "standalone_trans_cur", "fot_base", "fot_cur", "total_base", "total_cur", "building_cur", "mounting_cur", "equipment_cur", "other_cur")
    acc = {k: 0.0 for k in keys}
    wb = {b: {"ot_cur": 0.0, "mach_base": 0.0, "mat_base": 0.0, "equip_base": 0.0, "nr_cur": 0.0, "sp_cur": 0.0, "other_cur": 0.0, "trans_cur": 0.0} for b in ("building", "mounting", "equipment", "other")}
    has_em_c = has_mat_c = False
    pure_mat_b = emb_tr_c = 0.0
    for it in items or list():
        if not isinstance(it, dict): continue
        is_w, tc, tr, eq, rt = bool(it.get("is_work", True)), _is_tc(it.get("code")), _is_tr(it), _is_eq(it), str(it.get("res_type") or "")
        tb, tc_v, b = _flt(it.get("total_base")), _flt(it.get("total_cur")), _bucket(it)
        nd, sd = (it.get("nr") or {}), (it.get("sp") or {})
        nrb, nrc = _flt(nd.get("value_base") if isinstance(nd, dict) else it.get("nr_base")), _flt(nd.get("value_cur") if isinstance(nd, dict) else it.get("nr_cur"))
        spb, spc = _flt(sd.get("value_base") if isinstance(sd, dict) else it.get("sp_base")), _flt(sd.get("value_cur") if isinstance(sd, dict) else it.get("sp_cur"))
        otb, otc, otmb, otmc = _flt(it.get("ot_base")), _flt(it.get("ot_cur")), _flt(it.get("otm_base")), _flt(it.get("otm_cur"))
        for k, v in (("nr_base", nrb), ("nr_cur", nrc), ("sp_base", spb), ("sp_cur", spc), ("ot_base", otb), ("ot_cur", otc), ("otm_base", otmb), ("otm_cur", otmc), ("total_base", tb), ("total_cur", tc_v)): acc[k] += v
        for k, v in (("ot_cur", otc), ("nr_cur", nrc), ("sp_cur", spc)): wb[b][k] += v
        for sc in it.get("machinist_surcharges") or list():
            if isinstance(sc, dict): acc["otm_surcharge_base"] += _flt(sc.get("total_base")); acc["otm_surcharge_cur"] += _flt(sc.get("total_cur") or sc.get("total"))
        if is_w:
            mb, mc, eb, ec = _flt(it.get("mat_base")), _flt(it.get("mat_cur")), _flt(it.get("em_base")), _flt(it.get("em_cur"))
            has_em_c, has_mat_c = has_em_c or (ec > 0), has_mat_c or (mc > 0)
            db, dc = _flt(it.get("direct_base")) or (otb + eb + mb), _flt(it.get("direct_cur")) or (otc + ec + mc)
            for sr in it.get("resources") or list():
                if not isinstance(sr, dict) or not sr.get("is_refined_override"): continue
                strb, strc = _flt(sr.get("transport_base")), _flt(sr.get("transport_cur"))
                smb, smc = _flt(sr.get("total_base")) + strb, _flt(sr.get("total_cur")) + strc
                mb += smb; mc += smc; db += smb; dc += smc; emb_tr_c += strc; acc["trans_base"] += strb; acc["trans_cur"] += strc
                if _is_tc(sr.get("code")): acc["tc_mat_base"] += _flt(sr.get("total_base")); acc["tc_mat_cur"] += _flt(sr.get("total_cur"))
            pure_mat_b += mb; acc["mat_base"] += mb; acc["mat_cur"] += mc; acc["mach_base"] += eb; acc["mach_cur"] += ec; acc["direct_base"] += db; acc["direct_cur"] += dc
            wb[b]["mach_base"] += eb; wb[b]["mat_base"] += mb
        else:
            trb, trc = _flt(it.get("transport_base")), _flt(it.get("transport_cur"))
            if trb or trc: emb_tr_c += trc; acc["trans_base"] += trb; acc["trans_cur"] += trc; acc["total_base"] += trb; acc["total_cur"] += trc; wb[b]["trans_cur"] += trc
            if tr:
                acc["standalone_trans_base"] += tb; acc["standalone_trans_cur"] += tc_v; acc["trans_base"] += tb; acc["trans_cur"] += tc_v; acc["direct_base"] += tb; acc["direct_cur"] += tc_v; wb[b]["trans_cur"] += tc_v
                if is_rim: acc["mat_cur"] += tc_v
            elif eq:
                acc["equip_base"] += tb; acc["equip_cur"] += tc_v; wb[b]["equip_base"] += tb
                if tc: acc["tc_equip_base"] += tb; acc["tc_equip_cur"] += tc_v
            elif rt == "Machine":
                has_em_c = has_em_c or (tc_v > 0); acc["mach_base"] += tb; acc["mach_cur"] += tc_v; acc["direct_base"] += tb; acc["direct_cur"] += tc_v; wb[b]["mach_base"] += tb
            elif b == "other":
                acc["direct_base"] += tb; acc["direct_cur"] += tc_v; wb[b]["other_cur"] += tc_v
            else:
                if is_rim: has_mat_c = has_mat_c or (tc_v > 0)
                pure_mat_b += tb; acc["mat_base"] += tb + trb; acc["mat_cur"] += tc_v + trc; acc["direct_base"] += tb + trb; acc["direct_cur"] += tc_v + trc; wb[b]["mat_base"] += tb
                if tc: acc["tc_mat_base"] += tb; acc["tc_mat_cur"] += tc_v
        if is_rim: acc[f"{b}_cur"] += tc_v + _flt(it.get("transport_cur"))
    if not is_rim:
        mi, mati, eqi = _flt(sec_totals.get("mach_index")), _flt(sec_totals.get("mat_index")), _flt(sec_totals.get("equip_index"))
        if not has_em_c and acc["mach_base"] > 0 and mi > 0: acc["mach_cur"] = round(acc["mach_base"] * mi, 2)
        if pure_mat_b > 0 and mati > 0: acc["mat_cur"] = round(pure_mat_b * mati + emb_tr_c, 2)
        if acc["equip_base"] > 0 and eqi > 0: acc["equip_cur"] = round(acc["equip_base"] * eqi, 2)
        if (not has_em_c and mi > 0) or (pure_mat_b > 0 and mati > 0) or (acc["equip_base"] > 0 and eqi > 0):
            acc["direct_cur"] = round(acc["ot_cur"] + acc["mach_cur"] + acc["mat_cur"] + acc["standalone_trans_cur"], 2)
            acc["total_cur"] = round(acc["direct_cur"] + acc["nr_cur"] + acc["sp_cur"] + acc["equip_cur"], 2)
        for bn in ("building", "mounting", "other"):
            d = wb[bn]
            acc[f"{bn}_cur"] = round(d["ot_cur"] + (round(d["mach_base"] * mi, 2) if (not has_em_c and mi > 0) else 0.0) + (round(d["mat_base"] * mati, 2) if (d["mat_base"] > 0 and mati > 0) else 0.0) + d["nr_cur"] + d["sp_cur"] + d["other_cur"] + d["trans_cur"], 2)
        acc["equipment_cur"] = acc["equip_cur"] if acc["equip_cur"] > 0 else round((wb["equipment"]["equip_base"] * eqi if eqi > 0 else 0.0) + wb["equipment"]["trans_cur"], 2)
    acc["fot_base"], acc["fot_cur"] = acc["ot_base"] + acc["otm_base"] + acc["otm_surcharge_base"], acc["ot_cur"] + acc["otm_cur"] + acc["otm_surcharge_cur"]
    return {k: round(v, 2) for k, v in acc.items()}

def _check_sec(pkg: dict, rc: str, cname: str, tkeys: Tuple[str, ...], ckey: str) -> List[AuditIssue]:
    issues: List[AuditIssue] = list()
    for lsr in pkg.get("ЛСР") or list():
        if not isinstance(lsr, dict): continue
        m = str(lsr.get("method") or "БИМ").upper()
        if m == "РИМ" and ckey.endswith("_base"): continue
        fn, lnum = lsr.get("filename", ""), lsr.get("full_num") or lsr.get("short_num") or lsr.get("filename", "")
        for sn, sname, st, sitems in _iter_sections(lsr):
            if not sitems or not isinstance(st, dict): continue
            fk = next((k for k in tkeys if st.get(k) is not None), None)
            if fk is None: continue
            act, cm = _flt(st[fk]), _sum_section_items(sitems, st, method=m)
            exp = cm[ckey]
            if rc in ("CALC-03-23", "CALC-03-24") and m != "РИМ":
                mtr = cm.get("standalone_trans_base" if rc == "CALC-03-23" else "standalone_trans_cur", 0.0)

                if mtr > 0:
                    issues.append(AuditIssue(rule_code=rc, stage=STAGE, group=GROUP, filename=fn, doc_type="ЛСР", smeta_num=lnum, position=f"Раздел {sn}", check_name=cname, description=f"Не указана стоимость перевозки в итогах по разделу ({sn} {sname[:60]}).", expected=f"{mtr:.2f} руб.", actual="-", severity="Замечание"))
                continue
            if (act == 0.0 and exp == 0.0) or (ckey.startswith("tc_") and act == 0.0):
                continue
            if rc == "CALC-03-02" and m != "РИМ" and cm.get("standalone_trans_cur", 0.0) > 0 and abs(act - (exp + cm["standalone_trans_cur"])) <= RUB_TOLERANCE:
                continue
            if rc == "CALC-03-26" and m == "РИМ" and abs(act - round(cm["direct_cur"] + cm["nr_cur"] + cm["sp_cur"], 2)) <= RUB_TOLERANCE:
                continue
            if abs(act - exp) > RUB_TOLERANCE:
                issues.append(AuditIssue(rule_code=rc, stage=STAGE, group=GROUP, filename=fn, doc_type="ЛСР", smeta_num=lnum, position=f"Раздел {sn}", check_name=cname, description=f"В разделе {sn} («{sname[:60]}») ЛСР ({lnum}) показатель «{cname}» ({act:.2f} руб.) не совпадает с суммой по позициям раздела ({exp:.2f} руб.).", expected=f"{exp:.2f} руб.", actual=f"{act:.2f} руб.", severity="Ошибка"))
    return issues

_SEC_SPECS = [
    ("CALC-03-01", "Проверка итоговой стоимости материалов по разделу в базисном уровне цен", ("mat_base", "materials_base"), "mat_base"),
    ("CALC-03-02", "Проверка итоговой стоимости материалов по разделу в текущем уровне цен", ("mat_cur", "materials_cur", "materials"), "mat_cur"),
    ("CALC-03-03", "Проверка итоговой стоимости оборудования по разделу в базисном уровне цен", ("equip_base", "equipment_base"), "equip_base"),
    ("CALC-03-04", "Проверка итоговой стоимости оборудования по разделу в текущем уровне цен", ("equip_cur", "equipment_cur", "equipment"), "equip_cur"),
    ("CALC-03-05", "Проверка итоговой стоимости ресурсов ТЦ (материалы) по разделу в базисном уровне цен", ("tc_mat_base", "ka_mat_base"), "tc_mat_base"),
    ("CALC-03-06", "Проверка итоговой стоимости ресурсов ТЦ (материалы) по разделу в текущем уровне цен", ("tc_mat_cur", "ka_mat_cur"), "tc_mat_cur"),
    ("CALC-03-07", "Проверка итоговой стоимости ресурсов ТЦ (оборудование) по разделу в базисном уровне цен", ("tc_equip_base", "ka_equip_base"), "tc_equip_base"),
    ("CALC-03-08", "Проверка итоговой стоимости ресурсов ТЦ (оборудование) по разделу в текущем уровне цен", ("tc_equip_cur", "ka_equip_cur"), "tc_equip_cur"),
    ("CALC-03-09", "Проверка итоговой стоимости эксплуатации машин по разделу в базисном уровне цен", ("mach_base", "machines_base"), "mach_base"),
    ("CALC-03-10", "Проверка итоговой стоимости эксплуатации машин по разделу в текущем уровне цен", ("mach_cur", "machines_cur", "machines"), "mach_cur"),
    ("CALC-03-11", "Проверка итоговых значений величины доплаты к оплате труда машинистов по разделу в базисном уровне цен", ("otm_surcharge_base", "salary_mach_add_base"), "otm_surcharge_base"),
    ("CALC-03-12", "Проверка итоговых значений величины доплаты к оплате труда машинистов по разделу в текущем уровне цен", ("otm_surcharge_cur", "salary_mach_add_cur"), "otm_surcharge_cur"),
    ("CALC-03-13", "Проверка итоговых значений величины накладных расходов по разделу в базисном уровне цен", ("nr_base", "overheads_base"), "nr_base"),
    ("CALC-03-14", "Проверка итоговых значений величины накладных расходов по разделу в текущем уровне цен", ("nr_cur", "overheads_cur", "overheads"), "nr_cur"),
    ("CALC-03-15", "Проверка итоговых значений величины оплаты труда машинистов по разделу в базисном уровне цен", ("otm_base", "salary_mach_base"), "otm_base"),
    ("CALC-03-16", "Проверка итоговых значений величины оплаты труда машинистов по разделу в текущем уровне цен", ("otm_cur", "salary_mach_cur", "salary_mach"), "otm_cur"),
    ("CALC-03-17", "Проверка итоговых значений величины оплаты труда рабочих по разделу в базисном уровне цен", ("ot_base", "salary_base"), "ot_base"),
    ("CALC-03-18", "Проверка итоговых значений величины оплаты труда рабочих по разделу в текущем уровне цен", ("ot_cur", "salary_cur", "salary"), "ot_cur"),
    ("CALC-03-19", "Проверка итоговых значений величины прямых затрат по разделу в базисном уровне цен", ("direct_base",), "direct_base"),
    ("CALC-03-20", "Проверка итоговых значений величины прямых затрат по разделу в текущем уровне цен", ("direct_cur", "direct"), "direct_cur"),
    ("CALC-03-21", "Проверка итоговых значений величины сметной прибыли по разделу в базисном уровне цен", ("sp_base", "profits_base"), "sp_base"),
    ("CALC-03-22", "Проверка итоговых значений величины сметной прибыли по разделу в текущем уровне цен", ("sp_cur", "profits_cur", "profits"), "sp_cur"),
    ("CALC-03-23", "Проверка итоговых значений стоимости перевозки по разделу в базисном уровне цен", ("trans_base", "transport_base"), "trans_base"),
    ("CALC-03-24", "Проверка итоговых значений стоимости перевозки по разделу в текущем уровне цен", ("trans_cur", "transport_cur", "transport"), "trans_cur"),
    ("CALC-03-25", "Проверка итоговых значений фонда оплаты труда по разделу в базисном уровне цен", ("fot_base",), "fot_base"),
    ("CALC-03-26", "Проверка итоговых значений фонда оплаты труда по разделу в текущем уровне цен", ("fot_cur", "fot"), "fot_cur"),
    ("CALC-03-27", "Проверка общих итогов по разделу в базисном уровне цен", ("total_base",), "total_base"),
    ("CALC-03-28", "Проверка общих итогов по разделу в текущем уровне цен", ("total_cur", "total"), "total_cur"),
]
for _rc, _nm, _tk, _ck in _SEC_SPECS:
    register_rule(code=_rc, name=_nm, stage=STAGE, group=GROUP)(lambda p, c, rc=_rc, nm=_nm, tk=_tk, ck=_ck: _check_sec(p, rc, nm, tk, ck))

@register_rule(code="CALC-03-29", name="Проверка общих итогов по разделу по виду работ", stage=STAGE, group=GROUP)
def calc_03_29_sec_total_by_work_type(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = list()
    for lsr in package.get("ЛСР", list()):
        fn, lnum, m = lsr.get("filename", ""), lsr.get("full_num") or lsr.get("short_num") or lsr.get("filename", ""), str(lsr.get("method") or "БИМ").upper()
        for sn, sname, st, sitems in _iter_sections(lsr):
            if not sitems or not isinstance(st, dict):
                continue
            cm = _sum_section_items(sitems, st, method=m)
            for ck, keys, lbl in (("building_cur", ("building_cur", "building"), "строительные работы"), ("mounting_cur", ("mounting_cur", "mounting"), "монтажные работы"), ("equipment_cur", ("equipment_cur", "equipment"), "оборудование"), ("other_cur", ("other_cur", "other"), "прочие затраты")):
                fk = next((k for k in keys if st.get(k) is not None), None)
                if fk is None:
                    continue
                act, exp = _flt(st[fk]), cm[ck]
                if (act != 0.0 or exp != 0.0) and abs(act - exp) > RUB_TOLERANCE:
                    issues.append(AuditIssue(rule_code="CALC-03-29", stage=STAGE, group=GROUP, filename=fn, doc_type="ЛСР", smeta_num=lnum, position=f"Раздел {sn}", check_name="Проверка общих итогов по разделу по виду работ", description=f"В разделе {sn} («{sname[:60]}») ЛСР ({lnum}) итог по виду работ «{lbl}» ({act:.2f} руб.) не совпадает с суммой по позициям ({exp:.2f} руб.).", expected=f"{exp:.2f} руб.", actual=f"{act:.2f} руб.", severity="Ошибка"))
    return issues
