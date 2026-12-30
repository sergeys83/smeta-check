"""
Модуль проверки коэффициентов (Этап 3. Проверка расчетов -> Проверка коэффициентов).

РЕАЛИЗОВАНО В ЭТОМ ФАЙЛЕ (7 проверок без внешних справочных таблиц):
- CALC-14-01: Проверка значения итогового коэффициента к расценке
- CALC-14-02: Проверка значения итогового коэффициента к ресурсу
- CALC-14-06: Проверка наличия дублирующихся коэффициентов к расценке
- CALC-14-07: Проверка наличия дублирующихся коэффициентов к ресурсу
- CALC-14-08: Проверка наличия коэффициента к ресурсу расценки (Уведомление)
- CALC-14-09: Проверка наличия коэффициента к стоимости ресурса (Уведомление)
- CALC-14-11: Проверка применимости коэффициентов 1,15 / 1,25 (ТСН)

ОСТАЛОСЬ ДОБАВИТЬ ПОСЛЕ ЗАГРУЗКИ ТАБЛИЦ И СПРАВОЧНИКОВ ПОПРАВОК (5 проверок):
1. CALC-14-03 — Проверка кодировки обоснования поправок
   (требуется реестр допустимых шифров <Reason> из методик ФГИС ЦС, напр. 421/пр_2020_Прил.10_т.1_п.1).
2. CALC-14-04 — Проверка коэффициентов к накладным расходам
   (требуется справочник правил применения понижающих коэффициентов к НР, в т.ч. 0,9 / 0,85 по п. 586 Методики № 421/пр с перечнем исключений по сборникам).
3. CALC-14-05 — Проверка коэффициентов к сметной прибыли
   (требуется справочник правил применения понижающих коэффициентов к СП, в т.ч. 0,85 по п. 586 Методики № 421/пр с перечнем исключений).
4. CALC-14-10 — Проверка применимости коэффициента к нормативу
   (требуется матрица совместимости поправок со сборниками/таблицами ГЭСН/ФЕР — проверка запрета двойного учёта условий).
5. CALC-14-12 — Проверка соответствия примененных коэффициентов
   (требуется эталонная таблица нормативных значений коэффициентов по их шифрам обоснования).
"""

import re
from collections import Counter
from typing import Dict, List, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 2. Математический и индексный аудит расчетов"
GROUP = "Проверка коэффициентов"

COEF_TOLERANCE = 1e-4


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _norm_reason(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "").strip().lower().replace("ё", "е"))

def _calc_expected_final_by_target(coef_rows: List[dict], has_bim_otm_surcharge: bool = False) -> Dict[str, float]:
    """Перемножает значения CoefValue по каждому Target из списка <Coefficients><Coefficient>
    с учетом правил наследования ГРАНД-Сметы."""
    acc: Dict[str, float] = {}
    for row in coef_rows or []:
        if not isinstance(row, dict):
            continue
        row_map: Dict[str, float] = {}
        upper_to_orig: Dict[str, str] = {}

        for v in row.get("values") or []:
            raw_target = str(v.get("target") or "").strip()
            val = _flt(v.get("value"))
            if raw_target and val > 0:
                row_map[raw_target] = val
                upper_to_orig[raw_target.upper()] = raw_target

        if "ПЗ" in upper_to_orig:
            pz_val = row_map[upper_to_orig["ПЗ"]]
            for sub_tgt in ("ОТ", "ЭМ", "ОТМ", "МАТ"):
                if sub_tgt not in upper_to_orig:
                    row_map[sub_tgt] = pz_val
                    upper_to_orig[sub_tgt] = sub_tgt

        if "ЗТ" in upper_to_orig and "ОТ" not in upper_to_orig:
            row_map["ОТ"] = row_map[upper_to_orig["ЗТ"]]
            upper_to_orig["ОТ"] = "ОТ"

        if "ЗТМ" in upper_to_orig:
            ztm_val = row_map[upper_to_orig["ЗТМ"]]
            if "ОТМ" not in upper_to_orig or has_bim_otm_surcharge:
                row_map["ОТМ"] = ztm_val
        elif has_bim_otm_surcharge and "ОТМ" in upper_to_orig:
            # Надбавка к ОТМ без изменения ЗТМ в БИМ вынесена в отдельную строку доплаты машинистам
            row_map[upper_to_orig["ОТМ"]] = 1.0

        for target, val in row_map.items():
            acc[target] = acc.get(target, 1.0) * val
    return acc



def _find_duplicate_coefs(coef_rows: List[dict]) -> List[str]:
    """Находит дублирующиеся коэффициенты (по шифру Reason или по паре Name + значения)."""
    keys: List[str] = []
    labels: Dict[str, str] = {}
    for row in coef_rows or []:
        if not isinstance(row, dict):
            continue
        reason = str(row.get("reason") or "").strip()
        name = str(row.get("name") or "").strip()
        vals_sig = tuple(
            (str(v.get("target") or "").strip().lower(), round(_flt(v.get("value")), 6))
            for v in (row.get("values") or [])
        )
        if reason:
            k = f"reason:{_norm_reason(reason)}"
            lbl = reason
        elif name:
            k = f"name:{_norm_reason(name)}|{vals_sig}"
            lbl = name
        else:
            continue
        keys.append(k)
        labels.setdefault(k, lbl)

    return [labels[k] for k, cnt in Counter(keys).items() if cnt > 1]


def _has_cost_coeff(res: dict) -> tuple[bool, float, str]:
    """Проверяет наличие коэффициента к стоимости ресурса (Target='Стоимость' или общий coeff_price != 1)."""
    c_price = _flt(res.get("coeff_price") or res.get("coeff_val"))
    rows = res.get("coef_rows") or []

    cost_reasons: List[str] = []
    has_cost_target = False
    for r in rows:
        if not isinstance(r, dict):
            continue
        reason = str(r.get("reason") or r.get("name") or "").strip()
        for v in r.get("values") or []:
            target = str(v.get("target") or "").lower()
            val = _flt(v.get("value"))
            if val > 0 and val != 1.0 and (not target or "стоим" in target):
                has_cost_target = True
                cost_reasons.append(f"{reason} (К={val:g})" if reason else f"К={val:g}")

    if has_cost_target or (c_price > 0 and c_price != 1.0):
        val_out = c_price if (c_price > 0 and c_price != 1.0) else 0.0
        return True, val_out, "; ".join(cost_reasons) if cost_reasons else f"К={val_out:g}"
    return False, 1.0, ""


# ==============================================================================
# CALC-14-01: Проверка значения итогового коэффициента к расценке
# ==============================================================================
@register_rule(
    code="CALC-14-01",
    name="Перемножение примененных коэффициентов к расценке по элементам затрат",
    stage=STAGE,
    group=GROUP,
)
def calc_14_01_work_final_coefficient(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР") or []:
        if not isinstance(lsr, dict):
            continue
        is_rim = str(lsr.get("method") or "БИМ").upper() == "РИМ"
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items") or []:
            if not isinstance(item, dict) or not item.get("is_work", True):
                continue

            coef_rows = item.get("coef_rows") or []
            final_coefs = item.get("final_coefs") or {}
            if not coef_rows or not final_coefs:
                continue

            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()
            has_bim_surch = (not is_rim) and bool(item.get("machinist_surcharges"))
            expected_map = _calc_expected_final_by_target(coef_rows, has_bim_otm_surcharge=has_bim_surch)

            for target, actual_val in final_coefs.items():
                exp_val = expected_map.get(target, 1.0)
                if abs(_flt(actual_val) - exp_val) > COEF_TOLERANCE:
                    issues.append(
                        AuditIssue(
                            rule_code="CALC-14-01",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Перемножение примененных коэффициентов к расценке по элементам затрат",
                            description=(
                                f"В позиции {pos} ({code}) ЛСР ({lsr_num}) итоговый коэффициент по направлению "
                                f"«{target}» ({_flt(actual_val):g}) не равен произведению примененных коэффициентов ({exp_val:g})."
                            ),
                            expected=f"{exp_val:g}",
                            actual=f"{_flt(actual_val):g}",
                            severity="Ошибка",
                        )
                    )
    return issues

# ==============================================================================
# CALC-14-02: Проверка значения итогового коэффициента к ресурсу
# ==============================================================================



@register_rule(
    code="CALC-14-02",
    name="Перемножение примененных коэффициентов к ресурсной строке",
    stage=STAGE,
    group=GROUP,
)
def calc_14_02_resource_final_coefficient(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР") or []:
        if not isinstance(lsr, dict):
            continue
        is_rim = str(lsr.get("method") or "БИМ").upper() == "РИМ"
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items") or []:
            if not isinstance(item, dict):
                continue
            pos = str(item.get("num", ""))

            targets_to_check: List[Tuple[str, dict, bool]] = []
            if not item.get("is_work", True):
                targets_to_check.append((str(item.get("code") or "").strip(), item, False))
            else:
                for sub in item.get("resources") or []:
                    if isinstance(sub, dict):
                        is_internal = not sub.get("is_unaccounted") and not sub.get("is_refined_override")
                        targets_to_check.append((str(sub.get("code") or "").strip(), sub, is_internal))

            for r_code, res_obj, is_internal in targets_to_check:
                # Внутренние ресурсы расценки наследуют поправочные коэффициенты от самой расценки
                if not is_rim and is_internal:
                    continue

                coef_rows = res_obj.get("coef_rows") or []
                final_coefs = res_obj.get("final_coefs") or {}
                if not coef_rows or not final_coefs:
                    continue

                expected_map = _calc_expected_final_by_target(coef_rows)
                r_name_low = str(res_obj.get("name") or "").lower()
                is_bim_otm_surcharge = (
                    not is_rim
                    and res_obj.get("is_refined_override")
                    and str(res_obj.get("res_type") or "") == "Machine"
                    and ("доплата" in r_name_low or "машинист" in r_name_low)
                )
                if is_bim_otm_surcharge and "Стоимость" in expected_map:
                    qty_k = expected_map.get("Расход", 1.0)
                    expected_map["Стоимость"] = round((expected_map["Стоимость"] - 1.0) * qty_k, 6)

                for target, actual_val in final_coefs.items():
                    exp_val = expected_map.get(target, 1.0)
                    if abs(_flt(actual_val) - exp_val) > COEF_TOLERANCE:
                        issues.append(
                            AuditIssue(
                                rule_code="CALC-14-02",
                                stage=STAGE,
                                group=GROUP,
                                filename=fn,
                                doc_type="ЛСР",
                                smeta_num=lsr_num,
                                position=pos,
                                check_name="Перемножение примененных коэффициентов к ресурсной строке",
                                description=(
                                    f"В позиции {pos} ЛСР ({lsr_num}) для ресурса «{r_code}» итоговый коэффициент "
                                    f"по направлению «{target}» ({_flt(actual_val):g}) не равен произведению "
                                    f"примененных коэффициентов ({exp_val:g})."
                                ),
                                expected=f"{exp_val:g}",
                                actual=f"{_flt(actual_val):g}",
                                severity="Ошибка",
                            )
                        )
    return issues


# ==============================================================================
# CALC-14-06: Проверка наличия дублирующихся коэффициентов к расценке
# ==============================================================================
@register_rule(
    code="CALC-14-06",
    name="Отсутствие дублирующихся обоснований поправок к расценке",
    stage=STAGE,
    group=GROUP,
)
def calc_14_06_duplicate_work_coefficients(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР") or []:
        if not isinstance(lsr, dict):
            continue
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items") or []:
            if not isinstance(item, dict) or not item.get("is_work", True):
                continue

            dups = _find_duplicate_coefs(item.get("coef_rows") or [])
            if dups:
                pos = str(item.get("num", ""))
                code = str(item.get("code") or "").strip()
                joined = ", ".join(dups)
                issues.append(
                    AuditIssue(
                        rule_code="CALC-14-06",
                        stage=STAGE,
                        group=GROUP,
                        filename=fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Отсутствие дублирующихся обоснований поправок к расценке",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) обнаружено дублирование "
                            f"поправочных коэффициентов к расценке: {joined}."
                        ),
                        expected="Однократное применение каждого обоснования поправки",
                        actual=f"Дублирующиеся поправки: {joined}",
                        severity="Ошибка",
                    )
                )
    return issues


# ==============================================================================
# CALC-14-07: Проверка наличия дублирующихся коэффициентов к ресурсу
# ==============================================================================
@register_rule(
    code="CALC-14-07",
    name="Отсутствие дублирующихся обоснований поправок к ресурсу",
    stage=STAGE,
    group=GROUP,
)
def calc_14_07_duplicate_resource_coefficients(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР") or []:
        if not isinstance(lsr, dict):
            continue
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items") or []:
            if not isinstance(item, dict):
                continue
            pos = str(item.get("num", ""))

            targets_to_check: List[Tuple[str, dict]] = []
            if not item.get("is_work", True):
                targets_to_check.append((str(item.get("code") or "").strip(), item))
            else:
                for sub in item.get("resources") or []:
                    if isinstance(sub, dict):
                        targets_to_check.append((str(sub.get("code") or "").strip(), sub))

            for r_code, res_obj in targets_to_check:
                dups = _find_duplicate_coefs(res_obj.get("coef_rows") or [])
                if dups:
                    joined = ", ".join(dups)
                    issues.append(
                        AuditIssue(
                            rule_code="CALC-14-07",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Отсутствие дублирующихся обоснований поправок к ресурсу",
                            description=(
                                f"В позиции {pos} ЛСР ({lsr_num}) для ресурса «{r_code}» обнаружено "
                                f"дублирование поправочных коэффициентов: {joined}."
                            ),
                            expected="Однократное применение каждого обоснования поправки",
                            actual=f"Дублирующиеся поправки: {joined}",
                            severity="Ошибка",
                        )
                    )
    return issues


# ==============================================================================
# CALC-14-08: Проверка наличия коэффициента к ресурсу расценки
# ==============================================================================
@register_rule(
    code="CALC-14-08",
    name="Уведомление об индивидуальном коэффициенте к учтенному ресурсу расценки",
    stage=STAGE,
    group=GROUP,
)
def calc_14_08_internal_norm_resource_coefficient(package: dict, ctx: dict) -> List[AuditIssue]:
    """Уведомление о применении индивидуальных коэффициентов к учтенным ресурсам внутри расценки (<ResourcesInternal>)."""
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР") or []:
        if not isinstance(lsr, dict):
            continue
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items") or []:
            if not isinstance(item, dict) or not item.get("is_work", True):
                continue
            pos = str(item.get("num", ""))
            work_reasons = {
                _norm_reason(r.get("reason") or r.get("name"))
                for r in (item.get("coef_rows") or [])
                if isinstance(r, dict)
            }

            for sub in item.get("resources") or []:
                if not isinstance(sub, dict):
                    continue
                # Только внутренние учтённые ресурсы расценки
                if sub.get("is_unaccounted") or sub.get("is_refined_override"):
                    continue

                own_coefs = [
                    r for r in (sub.get("coef_rows") or [])
                    if isinstance(r, dict) and _norm_reason(r.get("reason") or r.get("name")) not in work_reasons
                ]
                if own_coefs:
                    r_code = str(sub.get("code") or "").strip()
                    details = "; ".join(
                        str(r.get("reason") or r.get("name") or "коэффициент").strip()
                        for r in own_coefs
                    )
                    issues.append(
                        AuditIssue(
                            rule_code="CALC-14-08",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Уведомление об индивидуальном коэффициенте к учтенному ресурсу расценки",
                            description=(
                                f"К учтенному ресурсу расценки ({r_code}) в позиции ({pos}) "
                                f"применен индивидуальный коэффициент ({details})."
                            ),
                            expected="Применение коэффициентов к расценке в целом",
                            actual=details,
                            severity="Уведомление",
                        )
                    )
    return issues


# ==============================================================================
# CALC-14-09: Проверка наличия коэффициента к стоимости ресурса
# ==============================================================================
@register_rule(
    code="CALC-14-09",
    name="Уведомление о применении поправочного коэффициента к стоимости ресурса",
    stage=STAGE,
    group=GROUP,
)
def coef_01_09_resource_cost_coefficient(package: dict, ctx: dict) -> List[AuditIssue]:
    """Формирует информационное уведомление при применении поправочного коэффициента к стоимости ресурса."""
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР") or []:
        if not isinstance(lsr, dict):
            continue
        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items") or []:
            if not isinstance(item, dict):
                continue
            pos = str(item.get("num", ""))

            # 1. Отдельная ресурсная позиция (материал / оборудование / машина / перевозка)
            if not item.get("is_work", True):
                has_c, c_val, detail = _has_cost_coeff(item)
                if has_c:
                    r_code = str(item.get("code") or "").strip()
                    issues.append(
                        AuditIssue(
                            rule_code="CALC-14-09",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Уведомление о применении поправочного коэффициента к стоимости ресурса",
                            description=(
                                f"К стоимости ресурса ({r_code}) в позиции ({pos}) применен коэффициент ({detail})."
                            ),
                            expected="Справочная фиксация коэффициента к стоимости ресурса",
                            actual=detail,
                             severity="Уведомление",
                        )
                    )
                continue

            # 2. Ресурсы внутри расценки (<Cost>/<Resources> и <Item>/<Resources>)
            for sub in item.get("resources") or []:
                if not isinstance(sub, dict):
                    continue
                # Игнорируем перенос общих коэффициентов расценки на внутренние ресурсы
                if not sub.get("is_unaccounted") and not sub.get("is_refined_override"):
                    continue
                # Игнорируем служебную строку доплаты к оплате труда машинистов в БИМ
                if sub.get("is_refined_override") and str(sub.get("res_type") or "") == "Machine":
                    continue
                has_c, c_val, detail = _has_cost_coeff(sub)

                if has_c:
                    r_code = str(sub.get("code") or "").strip()
                    issues.append(
                        AuditIssue(
                            rule_code="CALC-14-09",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Уведомление о применении поправочного коэффициента к стоимости ресурса",
                            description=(
                                f"К стоимости ресурса ({r_code}) в позиции ({pos}) применен коэффициент ({detail})."
                            ),
                            expected="Без коэффициента к стоимости (К=1) либо наличие обоснования",
                            actual=detail,
                            severity="Уведомление",
                        )
                    )

    return issues


# ==============================================================================
# CALC-14-11: Проверка применимости коэффициентов 1,15 / 1,25
# ==============================================================================
@register_rule(
    code="CALC-14-11",
    name="Запрет применения коэффициентов 1,15 / 1,25 в сметах по федеральной ФСНБ",
    stage=STAGE,
    group=GROUP,
)
def calc_14_11_tsn_115_125_coefficients(package: dict, ctx: dict) -> List[AuditIssue]:
    """Проверяет необоснованное применение коэффициентов 1,15 и 1,25 (ТСН) в сметах по ФСНБ (ГЭСН/ФЕР)."""
    issues: List[AuditIssue] = []

    for lsr in package.get("ЛСР") or []:
        if not isinstance(lsr, dict):
            continue

        snb_name = str(lsr.get("snb_name") or "").upper()
        # Если смета реально составлена в базе ТСН — пропускаем
        if "ТСН" in snb_name and "ФСНБ" not in snb_name and "ГЭСН" not in snb_name and "ФЕР" not in snb_name:
            continue

        fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or fn

        for item in lsr.get("items") or []:
            if not isinstance(item, dict) or not item.get("is_work", True):
                continue

            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()

            for row in item.get("coef_rows") or []:
                if not isinstance(row, dict):
                    continue
                reason = str(row.get("reason") or "").strip()
                name = str(row.get("name") or "").strip()
                full_txt = f"{reason} {name}".lower()

                vals = [_flt(v.get("value")) for v in (row.get("values") or [])]
                has_115_125 = any(abs(v - 1.15) <= COEF_TOLERANCE or abs(v - 1.25) <= COEF_TOLERANCE for v in vals)
                mentions_tsn = "тсн" in full_txt or "1,15" in full_txt or "1.15" in full_txt or "1,25" in full_txt or "1.25" in full_txt

                if has_115_125 and mentions_tsn:
                    issues.append(
                        AuditIssue(
                            rule_code="CALC-14-11",
                            stage=STAGE,
                            group=GROUP,
                            filename=fn,
                            doc_type="ЛСР",
                            smeta_num=lsr_num,
                            position=pos,
                            check_name="Запрет применения коэффициентов 1,15 / 1,25 в сметах по федеральной ФСНБ",
                            description=(
                                f"В позиции {pos} ({code}) ЛСР ({lsr_num}), составленной по федеральной СНБ, "
                                f"применен коэффициент 1,15 / 1,25 : «{reason or name}»."
                            ),
                            expected="Применение поправок согласно Методике № 421/пр (без коэффициентов ТСН 1,15/1,25)",
                            actual=reason or name,
                            severity="Ошибка",
                        )
                    )
    return issues
