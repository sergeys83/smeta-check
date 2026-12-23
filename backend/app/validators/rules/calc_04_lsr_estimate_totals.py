import re
from typing import Dict, List, Tuple
from app.validators.engine import register_rule, AuditIssue
from app.validators.rules.calc_03_lsr_section_totals import _flt, _is_tc, _is_tr, _is_eq

STAGE, GROUP = "Этап 3. Проверка расчетов", "Проверка расчетов итогов по смете"
RUB_TOLERANCE, QTY_TOLERANCE = 0.05, 0.01
_IDLE_RE, _LOAD_RE = re.compile(r"вхолост", re.I), re.compile(r"под\s+нагрузк", re.I)
_is_pnr = lambda it: str(it.get("code") or "").strip().upper().startswith(("ГЭСНП", "ФЕРП")) or any(x in str(it.get("work_type") or "").lower() for x in ("пусконалад", "пнр"))

def _resolve_indices(lsr: dict) -> Tuple[float, float, float]:
    c = lsr.get("costs") if isinstance(lsr.get("costs"), dict) else {}
    mi, mati, eqi = _flt(c.get("mach_index") or lsr.get("mach_index")), _flt(c.get("mat_index") or lsr.get("mat_index")), _flt(c.get("equip_index") or lsr.get("equip_index"))
    for s in lsr.get("sections") or list():
        if not isinstance(s, dict): continue
        st = s.get("totals") if isinstance(s.get("totals"), dict) else s
        mi = mi or _flt(st.get("mach_index")); mati = mati or _flt(st.get("mat_index")); eqi = eqi or _flt(st.get("equip_index"))
    return mi, mati, eqi

def _sum_lsr_with_sections(lsr: dict) -> Dict[str, float]:
    is_rim = str(lsr.get("method") or "БИМ").upper() == "РИМ"
    keys = ("idle_cur", "load_cur", "no_trans_base", "no_trans_cur", "mat_base", "mat_cur", "equip_base", "equip_cur", "other_base", "other_cur", "tc_mat_base", "tc_mat_cur", "tc_equip_base", "tc_equip_cur", "mach_base", "mach_cur", "otm_surcharge_base", "otm_surcharge_cur", "ztm", "zt", "nr_base", "nr_cur", "otm_base", "otm_cur", "ot_base", "ot_cur", "direct_base", "direct_cur", "sp_base", "sp_cur", "trans_base", "trans_cur", "standalone_trans_base", "standalone_trans_cur", "fot_base", "fot_cur", "total_base", "total_cur")
    acc = {k: 0.0 for k in keys}
    has_em_c = has_mat_c = False
    pure_mat_b = emb_tr_c = 0.0
    for it in lsr.get("items") or list():
        if not isinstance(it, dict): continue
        is_w, tc, tr, eq, pnr, rt = bool(it.get("is_work", True)), _is_tc(it.get("code")), _is_tr(it), _is_eq(it), _is_pnr(it), str(it.get("res_type") or "")
        wt, st = str(it.get("work_type") or "").lower(), str(it.get("summary_type") or "").lower()
        tb, tc_v = _flt(it.get("total_base")), _flt(it.get("total_cur"))
        nd, sd = (it.get("nr") or {}), (it.get("sp") or {})
        nrb, nrc = _flt(nd.get("value_base") if isinstance(nd, dict) else it.get("nr_base")), _flt(nd.get("value_cur") if isinstance(nd, dict) else it.get("nr_cur"))
        spb, spc = _flt(sd.get("value_base") if isinstance(sd, dict) else it.get("sp_base")), _flt(sd.get("value_cur") if isinstance(sd, dict) else it.get("sp_cur"))
        otb, otc, otmb, otmc = _flt(it.get("ot_base")), _flt(it.get("ot_cur")), _flt(it.get("otm_base")), _flt(it.get("otm_cur"))
        for k, v in (("nr_base", nrb), ("nr_cur", nrc), ("sp_base", spb), ("sp_cur", spc), ("ot_base", otb), ("ot_cur", otc), ("otm_base", otmb), ("otm_cur", otmc), ("total_base", tb), ("total_cur", tc_v)): acc[k] += v
        acc["zt"] += _flt(it.get("zt_total") or it.get("zt")); acc["ztm"] += _flt(it.get("ztm_total") or it.get("ztm"))
        if pnr:
            ft = f"{it.get('name') or ''} {it.get('section_name') or ''}"
            if it.get("is_idle") or _IDLE_RE.search(ft): acc["idle_cur"] += tc_v
            elif it.get("is_load") or _LOAD_RE.search(ft): acc["load_cur"] += tc_v
        if not eq and not tr and (pnr or "проч" in wt or st in ("прочее", "прочие")):
            acc["other_base"] += tb; acc["other_cur"] += tc_v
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
        else:
            trb, trc = _flt(it.get("transport_base")), _flt(it.get("transport_cur"))
            if trb or trc: emb_tr_c += trc; acc["trans_base"] += trb; acc["trans_cur"] += trc; acc["total_base"] += trb; acc["total_cur"] += trc
            if tr:
                acc["standalone_trans_base"] += tb; acc["standalone_trans_cur"] += tc_v; acc["trans_base"] += tb; acc["trans_cur"] += tc_v; acc["direct_base"] += tb; acc["direct_cur"] += tc_v
                if is_rim: acc["mat_cur"] += tc_v
            elif eq:
                acc["equip_base"] += tb; acc["equip_cur"] += tc_v
                if tc: acc["tc_equip_base"] += tb; acc["tc_equip_cur"] += tc_v
            elif rt == "Machine":
                has_em_c = has_em_c or (tc_v > 0); acc["mach_base"] += tb; acc["mach_cur"] += tc_v; acc["direct_base"] += tb; acc["direct_cur"] += tc_v
            else:
                if is_rim: has_mat_c = has_mat_c or (tc_v > 0)
                pure_mat_b += tb; acc["mat_base"] += tb + trb; acc["mat_cur"] += tc_v + trc; acc["direct_base"] += tb + trb; acc["direct_cur"] += tc_v + trc
                if tc: acc["tc_mat_base"] += tb; acc["tc_mat_cur"] += tc_v
    if not is_rim:
        mi, mati, eqi = _resolve_indices(lsr)
        if not has_em_c and acc["mach_base"] > 0 and mi > 0: acc["mach_cur"] = round(acc["mach_base"] * mi, 2)
        if pure_mat_b > 0 and mati > 0: acc["mat_cur"] = round(pure_mat_b * mati + emb_tr_c, 2)
        if acc["equip_base"] > 0 and eqi > 0: acc["equip_cur"] = round(acc["equip_base"] * eqi, 2)
        if (not has_em_c and mi > 0) or (pure_mat_b > 0 and mati > 0) or (acc["equip_base"] > 0 and eqi > 0):
            acc["direct_cur"] = round(acc["ot_cur"] + acc["mach_cur"] + acc["mat_cur"] + acc["standalone_trans_cur"], 2)
            acc["total_cur"] = round(acc["direct_cur"] + acc["nr_cur"] + acc["sp_cur"] + acc["equip_cur"] + acc["other_cur"], 2)
    acc["no_trans_base"], acc["no_trans_cur"] = acc["total_base"] - acc["trans_base"], acc["total_cur"] - acc["trans_cur"]
    acc["fot_base"], acc["fot_cur"] = acc["ot_base"] + acc["otm_base"] + acc["otm_surcharge_base"], acc["ot_cur"] + acc["otm_cur"] + acc["otm_surcharge_cur"]
    return {k: round(v, 2) for k, v in acc.items()}

def _check_est(pkg: dict, rc: str, cname: str, ckeys: Tuple[str, ...], ckey: str, unit: str = "руб.", tol: float = RUB_TOLERANCE) -> List[AuditIssue]:
    issues: List[AuditIssue] = list()
    for lsr in pkg.get("ЛСР") or list():
        if not isinstance(lsr, dict) or not lsr.get("items"): continue
        m = str(lsr.get("method") or "БИМ").upper()
        if m == "РИМ" and ckey.endswith("_base"): continue
        costs_d = lsr.get("costs") if isinstance(lsr.get("costs"), dict) else {}
        merged = {**costs_d, **{k: v for k, v in lsr.items() if isinstance(v, (int, float))}}
        fk = next((k for k in ckeys if merged.get(k) is not None), None)
        if fk is None: continue
        act, cm = _flt(merged[fk]), _sum_lsr_with_sections(lsr)
        exp, fn, lnum = cm[ckey], lsr.get("filename", ""), lsr.get("full_num") or lsr.get("short_num") or lsr.get("filename", "")
        if rc in ("CALC-04-31", "CALC-04-32") and m != "РИМ":
            mtr = cm.get("standalone_trans_base" if rc == "CALC-04-31" else "standalone_trans_cur", 0.0)
            if mtr > 0: issues.append(AuditIssue(rule_code=rc, stage=STAGE, group=GROUP, filename=fn, doc_type="ЛСР", smeta_num=lnum, position="Итоги по смете", check_name=cname, description=f"Не указана итоговая стоимость перевозки по смете ({lnum}).", expected=f"{mtr:.2f} {unit}", actual="-", severity="Замечание"))
            continue
        if (act == 0.0 and exp == 0.0) or (ckey.startswith("tc_") and act == 0.0) or (rc in ("CALC-04-03", "CALC-04-04") and act == 0.0): continue
        if abs(act - exp) > tol:
            issues.append(AuditIssue(rule_code=rc, stage=STAGE, group=GROUP, filename=fn, doc_type="ЛСР", smeta_num=lnum, position="Итоги по смете", check_name=cname, description=f"В ЛСР ({lnum}) итоговый показатель «{cname}» ({act:.2f} {unit}) не совпадает с суммой по позициям сметы ({exp:.2f} {unit}).", expected=f"{exp:.2f} {unit}", actual=f"{act:.2f} {unit}", severity="Ошибка"))
    return issues


_EST_SPECS = [
    ("CALC-04-01", "Некорректный расчет пусконаладочных работ вхолостую", ("idle_total_rub", "idle_cur"), "idle_cur", "руб.", RUB_TOLERANCE),
    ("CALC-04-02", "Некорректный расчет пусконаладочных работ под нагрузкой", ("load_total_rub", "load_cur"), "load_cur", "руб.", RUB_TOLERANCE),
    ("CALC-04-03", "Проверка итогового значения стоимости без учета перевозки по смете в базисном уровне цен", ("total_without_transport_base_rub", "no_trans_base"), "no_trans_base", "руб.", RUB_TOLERANCE),
    ("CALC-04-04", "Проверка итогового значения стоимости без учета перевозки по смете в текущем уровне цен", ("total_without_transport_rub", "no_trans_cur"), "no_trans_cur", "руб.", RUB_TOLERANCE),
    ("CALC-04-05", "Проверка итоговой стоимости материалов по смете в базисном уровне цен", ("mat_base_rub", "materials_base_rub"), "mat_base", "руб.", RUB_TOLERANCE),
    ("CALC-04-06", "Проверка итоговой стоимости материалов по смете в текущем уровне цен", ("mat_rub", "materials_rub"), "mat_cur", "руб.", RUB_TOLERANCE),
    ("CALC-04-07", "Проверка итоговой стоимости оборудования по смете в базисном уровне цен", ("equipment_base_rub",), "equip_base", "руб.", RUB_TOLERANCE),
    ("CALC-04-08", "Проверка итоговой стоимости оборудования по смете в текущем уровне цен", ("equipment_rub",), "equip_cur", "руб.", RUB_TOLERANCE),
    ("CALC-04-09", "Проверка итоговой стоимости прочих затрат по смете в базисном уровне цен", ("other_base_rub",), "other_base", "руб.", RUB_TOLERANCE),
    ("CALC-04-10", "Проверка итоговой стоимости прочих затрат по смете в текущем уровне цен", ("other_rub",), "other_cur", "руб.", RUB_TOLERANCE),
    ("CALC-04-11", "Проверка итоговой стоимости ресурсов ТЦ (материалы) по смете в базисном уровне цен", ("tc_mat_base_rub",), "tc_mat_base", "руб.", RUB_TOLERANCE),
    ("CALC-04-12", "Проверка итоговой стоимости ресурсов ТЦ (материалы) по смете в текущем уровне цен", ("tc_mat_rub",), "tc_mat_cur", "руб.", RUB_TOLERANCE),
    ("CALC-04-13", "Проверка итоговой стоимости ресурсов ТЦ (оборудование) по смете в базисном уровне цен", ("tc_equip_base_rub",), "tc_equip_base", "руб.", RUB_TOLERANCE),
    ("CALC-04-14", "Проверка итоговой стоимости ресурсов ТЦ (оборудование) по смете в текущем уровне цен", ("tc_equip_rub",), "tc_equip_cur", "руб.", RUB_TOLERANCE),
    ("CALC-04-15", "Проверка итоговой стоимости эксплуатации машин по смете в базисном уровне цен", ("mach_base_rub", "machines_base_rub"), "mach_base", "руб.", RUB_TOLERANCE),
    ("CALC-04-16", "Проверка итоговой стоимости эксплуатации машин по смете в текущем уровне цен", ("mach_rub", "machines_rub"), "mach_cur", "руб.", RUB_TOLERANCE),
    ("CALC-04-17", "Проверка итоговых значений величины доплаты к оплате труда машинистов по смете в базисном уровне цен", ("otm_surcharge_base_rub",), "otm_surcharge_base", "руб.", RUB_TOLERANCE),
    ("CALC-04-18", "Проверка итоговых значений величины доплаты к оплате труда машинистов по смете в текущем уровне цен", ("otm_surcharge_rub",), "otm_surcharge_cur", "руб.", RUB_TOLERANCE),
    ("CALC-04-19", "Проверка итоговых значений величины затрат труда машинистов по смете", ("ztm_total", "ztm"), "ztm", "чел.-ч", QTY_TOLERANCE),
    ("CALC-04-20", "Проверка итоговых значений величины затрат труда рабочих по смете", ("zt_total", "zt"), "zt", "чел.-ч", QTY_TOLERANCE),
    ("CALC-04-21", "Проверка итоговых значений величины накладных расходов по смете в базисном уровне цен", ("nr_base_rub", "overheads_base_rub"), "nr_base", "руб.", RUB_TOLERANCE),
    ("CALC-04-22", "Проверка итоговых значений величины накладных расходов по смете в текущем уровне цен", ("nr_rub", "overheads_rub"), "nr_cur", "руб.", RUB_TOLERANCE),
    ("CALC-04-23", "Проверка итоговых значений величины оплаты труда машинистов по смете в базисном уровне цен", ("otm_base_rub", "salary_mach_base_rub"), "otm_base", "руб.", RUB_TOLERANCE),
    ("CALC-04-24", "Проверка итоговых значений величины оплаты труда машинистов по смете в текущем уровне цен", ("otm_rub", "salary_mach_rub"), "otm_cur", "руб.", RUB_TOLERANCE),
    ("CALC-04-25", "Проверка итоговых значений величины оплаты труда рабочих по смете в базисном уровне цен", ("ot_base_rub", "salary_base_rub"), "ot_base", "руб.", RUB_TOLERANCE),
    ("CALC-04-26", "Проверка итоговых значений величины оплаты труда рабочих по смете в текущем уровне цен", ("ot_rub", "salary_rub"), "ot_cur", "руб.", RUB_TOLERANCE),
    ("CALC-04-27", "Проверка итоговых значений величины прямых затрат по смете в базисном уровне цен", ("direct_base_rub",), "direct_base", "руб.", RUB_TOLERANCE),
    ("CALC-04-28", "Проверка итоговых значений величины прямых затрат по смете в текущем уровне цен", ("direct_rub",), "direct_cur", "руб.", RUB_TOLERANCE),
    ("CALC-04-29", "Проверка итоговых значений величины сметной прибыли по смете в базисном уровне цен", ("sp_base_rub", "profits_base_rub"), "sp_base", "руб.", RUB_TOLERANCE),
    ("CALC-04-30", "Проверка итоговых значений величины сметной прибыли по смете в текущем уровне цен", ("sp_rub", "profits_rub"), "sp_cur", "руб.", RUB_TOLERANCE),
    ("CALC-04-31", "Проверка итоговых значений стоимости перевозки по смете в базисном уровне цен", ("trans_base_rub", "transport_base_rub"), "trans_base", "руб.", RUB_TOLERANCE),
    ("CALC-04-32", "Проверка итоговых значений стоимости перевозки по смете в текущем уровне цен", ("trans_cur_rub", "transport_rub"), "trans_cur", "руб.", RUB_TOLERANCE),
    ("CALC-04-33", "Проверка итоговых значений фонда оплаты труда по смете в базисном уровне цен", ("fot_base_rub",), "fot_base", "руб.", RUB_TOLERANCE),
    ("CALC-04-34", "Проверка итоговых значений фонда оплаты труда по смете в текущем уровне цен", ("fot_rub",), "fot_cur", "руб.", RUB_TOLERANCE),
    ("CALC-04-35", "Проверка общих итогов по смете в базисном уровне цен", ("total_base_rub",), "total_base", "руб.", RUB_TOLERANCE),
    ("CALC-04-36", "Проверка общих итогов по смете в текущем уровне цен", ("total_rub",), "total_cur", "руб.", RUB_TOLERANCE),
]

for _rc, _nm, _tk, _ck, _un, _tl in _EST_SPECS:
    _fn = lambda p, c, rc=_rc, nm=_nm, tk=_tk, ck=_ck, un=_un, tl=_tl: _check_est(p, rc, nm, tk, ck, un, tl)
    _fn.__name__ = _rc.lower().replace("-", "_")
    register_rule(code=_rc, name=_nm, stage=STAGE, group=GROUP)(_fn)

