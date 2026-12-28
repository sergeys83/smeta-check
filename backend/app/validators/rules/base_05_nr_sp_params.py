import re
from typing import List, Optional, Tuple
from app.validators.engine import register_rule, AuditIssue

STAGE = "Этап 1. Аудит нормативной базы и состава сметных позиций"
GROUP = "Контроль обоснований НР и СП (Приказы № 812/пр, № 774/пр)"

# Допустимые форматы даты в XML ГГЭ (YYYY-MM-DD или DD.MM.YYYY)
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")
RU_DATE_RE = re.compile(r"^\d{2}\.\d{2}\.\d{4}$")

# Типовые шифры и обоснования нормативов НР и СП (Приказы Минстроя № 812/пр, № 774/пр, МДС 81-33.2004, МДС 81-25.2001)
NR_SP_CODE_RE = re.compile(
    r"^("
    r"(?:пр\.?\s*)?(?:812|774)(?:/пр)?(?:[-_\s\.]+[\d\.\-]+)?"
    r"|мдс\s*81[-\.]?(?:33|25)(?:\.200[14])?(?:[-_\s\.]+[\d\.\-]+)?"
    r"|(?:нр|сп)[-\s_\.]+[\d\.\-]+"
    r"|[0-9]{1,3}(?:\.[0-9]{1,3}){1,4}"
    r")$",
    re.IGNORECASE,
)

# Виды работ, для которых НР и СП по методике не начисляются (если у позиции нет блока <Cost> или это перевозка/оборудование)
NO_NR_SP_WORK_TYPES = ("перевозка", "оборудование", "прочие")


def _flt(val) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(str(val).strip().replace(" ", "").replace("\xa0", "").replace(",", "."))
    except ValueError:
        return 0.0


def _is_valid_date(raw_date: Optional[str]) -> bool:
    if not raw_date:
        return False
    s = str(raw_date).strip()
    if not s or s.startswith("0001-01-01") or s.startswith("1900-01-01"):
        return False
    if ISO_DATE_RE.match(s):
        parts = s[:10].split("-")
        y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
        return 1990 <= y <= 2100 and 1 <= m <= 12 and 1 <= d <= 31
    if RU_DATE_RE.match(s):
        parts = s.split(".")
        d, m, y = int(parts[0]), int(parts[1]), int(parts[2])
        return 1990 <= y <= 2100 and 1 <= m <= 12 and 1 <= d <= 31
    return False


def _extract_smeta_date(lsr: dict) -> str:
    """Извлекает дату составления сметы из возможных полей словаря ЛСР."""
    for key in ("date", "smeta_date", "doc_date", "estimate_date", "date_create", "basis_date"):
        val = lsr.get(key)
        if val and str(val).strip():
            return str(val).strip()
    meta = lsr.get("meta") or lsr.get("header") or {}
    if isinstance(meta, dict):
        for key in ("date", "smeta_date", "doc_date", "Date"):
            val = meta.get(key)
            if val and str(val).strip():
                return str(val).strip()
    return ""


def _extract_nr_sp_info(item: dict) -> Tuple[Optional[dict], Optional[dict]]:
    """
    Возвращает кортеж (nr_dict, sp_dict) для расценки.
    Поддерживает как вложенные словари item['nr'] / item['sp'], так и плоские ключи парсера.
    """
    nr = item.get("nr") if isinstance(item.get("nr"), dict) else None
    sp = item.get("sp") if isinstance(item.get("sp"), dict) else None

    if nr is None:
        has_flat_nr = any(
            k in item and item.get(k) not in (None, "")
            for k in ("nr_code", "nr_rate", "nr_percent", "nr_base", "nr_cur", "overhead_code", "overhead_rate")
        )
        if has_flat_nr:
            nr = {
                "code": item.get("nr_code") or item.get("overhead_code") or item.get("nr_reason") or "",
                "name": item.get("nr_name") or "",
                "rate": item.get("nr_rate") if item.get("nr_rate") is not None else item.get("nr_percent"),
                "value_base": item.get("nr_base") if item.get("nr_base") is not None else item.get("overhead_base"),
                "value_cur": item.get("nr_cur") if item.get("nr_cur") is not None else item.get("overhead_cur"),
            }

    if sp is None:
        has_flat_sp = any(
            k in item and item.get(k) not in (None, "")
            for k in ("sp_code", "sp_rate", "sp_percent", "sp_base", "sp_cur", "profit_code", "profit_rate")
        )
        if has_flat_sp:
            sp = {
                "code": item.get("sp_code") or item.get("profit_code") or item.get("sp_reason") or "",
                "name": item.get("sp_name") or "",
                "rate": item.get("sp_rate") if item.get("sp_rate") is not None else item.get("sp_percent"),
                "value_base": item.get("sp_base") if item.get("sp_base") is not None else item.get("profit_base"),
                "value_cur": item.get("sp_cur") if item.get("sp_cur") is not None else item.get("profit_cur"),
            }

    return nr, sp


def _requires_nr_sp(item: dict) -> bool:
    """Определяет, должна ли позиция ЛСР содержать начисление НР и СП."""
    if not item.get("is_work", True):
        return False
    work_type = str(item.get("work_type") or "").strip().lower()
    if work_type in NO_NR_SP_WORK_TYPES:
        return False
    # Если у расценки нулевой ФОТ (нет ни зарплаты рабочих, ни зарплаты машинистов),
    # база для начисления НР и СП отсутствует (например, расценки только с материалами/эксплуатацией без машинистов)
    ot_total = _flt(item.get("ot_base")) + _flt(item.get("ot_cur")) + _flt(item.get("unit_ot"))
    otm_total = _flt(item.get("otm_base")) + _flt(item.get("otm_cur")) + _flt(item.get("unit_otm"))
    has_fot_info = any(
        k in item and item.get(k) is not None
        for k in ("ot_base", "ot_cur", "unit_ot", "otm_base", "otm_cur", "unit_otm")
    )
    if has_fot_info and ot_total == 0.0 and otm_total == 0.0:
        return False
    return True


@register_rule(
    code="BASE-05-01",
    name="Проверка даты составления сметы для определения нормативов НР и СП",
    stage=STAGE,
    group=GROUP,
)
def base_05_01_missing_estimate_date(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn
        raw_date = _extract_smeta_date(lsr)

        if not _is_valid_date(raw_date):
            issues.append(
                AuditIssue(
                    rule_code="BASE-05-01",
                    stage=STAGE,
                    group=GROUP,
                    filename=lsr_fn,
                    doc_type="ЛСР",
                    smeta_num=lsr_num,
                    position="Заголовок ЛСР",
                    check_name="Проверка даты составления сметы для определения нормативов НР и СП",
                    description=(
                        f"В XML-файле ЛСР ({lsr_num}) не заполнена или указана некорректно "
                        f"дата составления сметы (тег <Date>), необходимая для определения "
                        f"действующих нормативов НР и СП."
                    ),
                    expected="Корректная дата составления сметы (ГГГГ-ММ-ДД)",
                    actual=raw_date or "Дата не указана",
                    severity="Ошибка",
                )
            )
    return issues


@register_rule(
    code="BASE-05-02",
    name="Контроль начисления накладных расходов (НР) по строительным и монтажным работам",
    stage=STAGE,
    group=GROUP,
)
def base_05_02_overhead_presence(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            if not _requires_nr_sp(item):
                continue

            nr, _ = _extract_nr_sp_info(item)
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()

            has_nr = False
            if nr is not None:
                rate = _flt(nr.get("rate"))
                val_base = _flt(nr.get("value_base"))
                val_cur = _flt(nr.get("value_cur"))
                has_nr = (
                    rate > 0
                    or val_base > 0
                    or val_cur > 0
                    or bool(str(nr.get("code") or "").strip())
                    or bool(str(nr.get("name") or "").strip())
                )

            if not has_nr:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-05-02",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Контроль начисления накладных расходов (НР) по строительным и монтажным работам",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) отсутствуют сведения "
                            f"о накладных расходах (блок <Overhead> / <NR> не заполнен)."
                        ),
                        expected="Наличие начисленных накладных расходов (НР)",
                        actual="Накладные расходы не указаны",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="BASE-05-03",
    name="Контроль начисления сметной прибыли (СП) по строительным и монтажным работам",
    stage=STAGE,
    group=GROUP,
)
def base_05_03_profit_presence(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            if not _requires_nr_sp(item):
                continue

            _, sp = _extract_nr_sp_info(item)
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()

            has_sp = False
            if sp is not None:
                rate = _flt(sp.get("rate"))
                val_base = _flt(sp.get("value_base"))
                val_cur = _flt(sp.get("value_cur"))
                has_sp = (
                    rate > 0
                    or val_base > 0
                    or val_cur > 0
                    or bool(str(sp.get("code") or "").strip())
                    or bool(str(sp.get("name") or "").strip())
                )

            if not has_sp:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-05-03",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Контроль начисления сметной прибыли (СП) по строительным и монтажным работам",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) отсутствуют сведения "
                            f"о сметной прибыли (блок <Profit> / <SP> не заполнен)."
                        ),
                        expected="Наличие начисленной сметной прибыли (СП)",
                        actual="Сметная прибыль не указана",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="BASE-05-04",
    name="Проверка обоснования (пункта Приказа № 812/пр) для накладных расходов",
    stage=STAGE,
    group=GROUP,
)
def base_05_04_overhead_code_presence(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            if not _requires_nr_sp(item):
                continue

            nr, _ = _extract_nr_sp_info(item)
            if nr is None:
                continue

            # Проверяем шифр только если НР в принципе начислены в позиции
            has_nr_values = (
                _flt(nr.get("rate")) > 0
                or _flt(nr.get("value_base")) > 0
                or _flt(nr.get("value_cur")) > 0
                or bool(str(nr.get("name") or "").strip())
            )
            if not has_nr_values:
                continue

            nr_code = str(nr.get("code") or "").strip()
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()

            if not nr_code:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-05-04",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка обоснования (пункта Приказа № 812/пр) для накладных расходов",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) не указан шифр (обоснование) "
                            f"норматива накладных расходов."
                        ),
                        expected="Указание шифра норматива НР (по Приказу Минстроя № 812/пр)",
                        actual="Шифр НР отсутствует",
                        severity="Ошибка",
                    )
                )
            elif not NR_SP_CODE_RE.match(nr_code) and len(nr_code) < 2:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-05-04",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка обоснования (пункта Приказа № 812/пр) для накладных расходов",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) указан некорректный шифр "
                            f"норматива накладных расходов «{nr_code}»."
                        ),
                        expected="Корректный шифр/номер пункта норматива НР",
                        actual=nr_code,
                        severity="Замечание",
                    )
                )
    return issues


@register_rule(
    code="BASE-05-05",
    name="Проверка обоснования (пункта Приказа № 774/пр) для сметной прибыли",
    stage=STAGE,
    group=GROUP,
)
def base_05_05_profit_code_presence(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for lsr in package.get("ЛСР", []):
        lsr_fn = lsr.get("filename", "")
        lsr_num = lsr.get("full_num") or lsr.get("short_num") or lsr_fn

        for item in lsr.get("items", []):
            if not _requires_nr_sp(item):
                continue

            _, sp = _extract_nr_sp_info(item)
            if sp is None:
                continue

            has_sp_values = (
                _flt(sp.get("rate")) > 0
                or _flt(sp.get("value_base")) > 0
                or _flt(sp.get("value_cur")) > 0
                or bool(str(sp.get("name") or "").strip())
            )
            if not has_sp_values:
                continue

            sp_code = str(sp.get("code") or "").strip()
            pos = str(item.get("num", ""))
            code = str(item.get("code") or "").strip()

            if not sp_code:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-05-05",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка обоснования (пункта Приказа № 774/пр) для сметной прибыли",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) не указан шифр (обоснование) "
                            f"норматива сметной прибыли."
                        ),
                        expected="Указание шифра норматива СП (по Приказу Минстроя № 774/пр)",
                        actual="Шифр СП отсутствует",
                        severity="Ошибка",
                    )
                )
            elif not NR_SP_CODE_RE.match(sp_code) and len(sp_code) < 2:
                issues.append(
                    AuditIssue(
                        rule_code="BASE-05-05",
                        stage=STAGE,
                        group=GROUP,
                        filename=lsr_fn,
                        doc_type="ЛСР",
                        smeta_num=lsr_num,
                        position=pos,
                        check_name="Проверка обоснования (пункта Приказа № 774/пр) для сметной прибыли",
                        description=(
                            f"В позиции {pos} ({code}) ЛСР ({lsr_num}) указан некорректный шифр "
                            f"норматива сметной прибыли «{sp_code}»."
                        ),
                        expected="Корректный шифр/номер пункта норматива СП",
                        actual=sp_code,
                        severity="Замечание",
                    )
                )
    return issues
