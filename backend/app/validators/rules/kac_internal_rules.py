import hashlib
import io
import os
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from app.validators.engine import register_rule, AuditIssue

_ocr_engine = None
_pdf_text_cache: Dict[str, str] = {}
_CACHE_DIR = Path(tempfile.gettempdir()) / "smeta_expert_ocr_cache_v11"

STAGE = "Этап 4. Аудит конъюнктурного анализа (КАЦ) и позиций «ТЦ_»"
GROUP_DOCS = "Проверка обосновывающих документов и предложений в КАЦ"
GROUP_PRICE = "Проверка расчета стоимости и выбора победителя в КАЦ"
GROUP_PDF = "Сверка данных в PDF-файлах КП с данными в КАЦ"

# Таблица визуально схожих символов (латиница + символ № -> кириллица)
_HOMOGLYPHS = str.maketrans({
    "a": "а", "b": "в", "c": "с", "e": "е", "h": "н",
    "k": "к", "m": "м", "o": "о", "p": "р", "t": "т",
    "x": "х", "y": "у", "n": "н", "№": "н",
})

# Исправление типичных OCR-подмен букв на цифры
_DIGIT_FIX = str.maketrans({
    "o": "0", "о": "0", "O": "0", "О": "0", "Q": "0", "D": "0",
    "i": "1", "l": "1", "I": "1", "|": "1", "!": "1",
    "z": "2", "Z": "2",
    "з": "3", "З": "3", "E": "3", "Е": "3",
    "ч": "4", "Ч": "4", "A": "4", "А": "4",
    "s": "5", "S": "5",
    "б": "6", "Б": "6", "G": "6",
    "t": "7", "T": "7",
    "в": "8", "В": "8", "B": "8",
    "g": "9", "q": "9",
})

_STOP_WORDS = {
    "для", "или", "без", "при", "под", "над", "комплект", "комплекте",
    "составе", "включая", "штук", "шт", "мм", "см", "кг", "квт", "вт",
    "ввод", "вводов", "типа", "тип", "серия", "артикул", "арт", "гост",
    "цвет", "черный", "белый", "серый", "настольный", "напольный",
    "настенный", "металлический", "стальной", "универсальный", "руб", "ндс",
}


def _norm_ocr_text(text: str) -> str:
    s = (text or "").lower().replace("\xa0", " ").replace("ё", "е")
    s = s.translate(_HOMOGLYPHS)
    return re.sub(r"\s+", " ", s).strip()


def _compact_ocr_text(text: str) -> str:
    return re.sub(r"[^а-я0-9]+", "", _norm_ocr_text(text))


def _norm_filename(fn: Optional[str]) -> str:
    if not fn:
        return ""
    s = Path(str(fn).replace("\\", "/").strip()).name
    return re.sub(r"\s+", " ", s.replace("\xa0", " ")).strip().lower()


def _parse_date(date_str: Optional[str]) -> Optional[datetime]:
    if not date_str:
        return None
    s = str(date_str).strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(s[:10], fmt)
        except ValueError:
            continue
    return None


def _is_gsfx_doc(kac: dict, package: dict) -> bool:
    fmt = str(kac.get("source_format") or kac.get("format") or package.get("source_format") or "").lower()
    if "gsfx" in fmt or "grandsmeta" in fmt:
        return True
    fn = str(kac.get("filename") or "").lower()
    if fn.endswith(".gsfx"):
        return True
    items = kac.get("items") or []
    has_zero = any(int(it.get("offers_count") or len(it.get("offers") or [])) == 0 for it in items)
    has_positive = any(int(it.get("offers_count") or len(it.get("offers") or [])) > 0 for it in items)
    return has_zero and has_positive


def _get_ocr_engine():
    global _ocr_engine
    if _ocr_engine is None:
        from rapidocr_onnxruntime import RapidOCR
        _ocr_engine = RapidOCR()
    return _ocr_engine


def _preprocess_pil_for_ocr(pix_bytes: bytes) -> bytes:
    """Мягкая предобработка без переконтрастирования серых шапок и тонких цифр."""
    try:
        from PIL import Image, ImageOps
        img = Image.open(io.BytesIO(pix_bytes)).convert("L")
        img = ImageOps.autocontrast(img, cutoff=1)
        out = io.BytesIO()
        img.save(out, format="PNG")
        return out.getvalue()
    except Exception:
        return pix_bytes


def _run_ocr_on_png(ocr, png_bytes: bytes) -> List[str]:
    """Безопасно запускает RapidOCR (пробует bytes, при необходимости конвертирует в numpy.ndarray)."""
    try:
        result, _ = ocr(png_bytes)
        if result:
            return [item[1] for item in result if len(item) > 1 and item[1]]
    except Exception:
        try:
            import numpy as np
            from PIL import Image
            arr = np.array(Image.open(io.BytesIO(png_bytes)).convert("RGB"))
            result, _ = ocr(arr)
            if result:
                return [item[1] for item in result if len(item) > 1 and item[1]]
        except Exception:
            pass
    return []


_CACHE_DIR = Path(tempfile.gettempdir()) / "smeta_expert_ocr_cache_v12"

def _is_garbled_text(txt: str) -> bool:
    clean = re.sub(r"\s+", "", txt or "")
    if len(clean) < 25:
        return True
    readable = len(re.findall(r"[А-Яа-яЁёA-Za-z0-9]", clean))
    return (readable / len(clean)) < 0.45

_CACHE_DIR = Path(tempfile.gettempdir()) / "smeta_expert_ocr_cache_v13"

def _extract_pdf_text(pdf_bytes: bytes) -> str:
    """Извлекает текстовый слой PyMuPDF + всегда запускает OCR для страниц с изображениями/скриншотами."""
    file_hash = hashlib.md5(pdf_bytes).hexdigest()
    if file_hash in _pdf_text_cache:
        return _pdf_text_cache[file_hash]

    try:
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_file = _CACHE_DIR / f"{file_hash}.txt"
        if cache_file.exists():
            cached = cache_file.read_text(encoding="utf-8", errors="ignore")
            if len(cached.strip()) >= 20:
                _pdf_text_cache[file_hash] = cached
                return cached
    except Exception:
        cache_file = None

    pages_text: List[str] = []
    try:
        import fitz
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        for idx in range(min(len(doc), 35)):
            page = doc[idx]
            txt = page.get_text("text") or ""
            clean_len = len(re.sub(r"\s+", "", txt))
            has_images = len(page.get_images(full=False)) > 0

            if clean_len >= 20:
                pages_text.append(txt)

            # Запускаем OCR для любых сканов и страниц со встроенными скриншотами (даже если сверху есть текстовая шапка)
            if clean_len < 35 or has_images:
                ocr = _get_ocr_engine()
                pix = page.get_pixmap(dpi=340, colorspace=fitz.csGRAY)
                pages_text.extend(_run_ocr_on_png(ocr, _preprocess_pil_for_ocr(pix.tobytes("png"))))
    except Exception:
        pass

    full_text = "\n".join(pages_text)
    _pdf_text_cache[file_hash] = full_text
    if cache_file is not None and len(full_text.strip()) >= 20:
        try:
            cache_file.write_text(full_text, encoding="utf-8")
        except Exception:
            pass
    return full_text


def _build_pdf_index(package: dict) -> Dict[str, dict]:
    """Многопоточно прогревает и индексирует все уникальные PDF-файлы пакета."""
    raw_map = package.get("attached_files_data") or {}
    if not raw_map:
        return {}

    pdf_entries: List[Tuple[str, bytes]] = []
    for k, v in raw_map.items():
        norm_k = _norm_filename(k)
        if norm_k.endswith(".pdf") and v:
            pdf_entries.append((norm_k, v))

    if not pdf_entries:
        return {}

    def _worker(entry: Tuple[str, bytes]) -> Tuple[str, dict]:
        fn, data = entry
        txt = _extract_pdf_text(data)
        norm_txt = _norm_ocr_text(txt)
        compact_txt = _compact_ocr_text(txt)
        digits_raw = re.sub(r"\D", "", txt)
        digits_fixed = re.sub(r"\D", "", txt.translate(_DIGIT_FIX))
        return fn, {
            "raw": txt,
            "norm": norm_txt,
            "compact": compact_txt,
            "digits_raw": digits_raw,
            "digits_fixed": digits_fixed,
        }

    workers = min(4, max(1, os.cpu_count() or 2), len(pdf_entries))
    index: Dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for fn, info in pool.map(_worker, pdf_entries):
            index[fn] = info
    return index


def _price_exists_in_text(price: float, pdf_info: dict) -> bool:
    if price <= 0:
        return False
    text = pdf_info["raw"]
    if not text:
        return False

    base_kopecks = int(round(price * 100))
    for k_val in (base_kopecks, base_kopecks - 1, base_kopecks + 1):
        if k_val <= 0:
            continue
        rub = k_val // 100
        kop = k_val % 100
        rub_digits = str(rub)
        rub_pattern = r"[\s\xa0\r\n]*".join(rub_digits)

        if kop == 0:
            pattern = rf"(?<!\d){rub_pattern}(?:[\s\xa0]*[.,][\s\xa0]*00)?(?!\d)"
        else:
            pattern = rf"(?<!\d){rub_pattern}[\s\xa0]*[.,][\s\xa0]*{kop:02d}(?!\d)"

        if re.search(pattern, text) or re.search(pattern, text.translate(_DIGIT_FIX)):
            return True

        # Резерв: поиск слитных цифр (если OCR пропустил запятую перед копейками: 108702,00 -> 10870200)
        full_digits = f"{rub}{kop:02d}"
        if len(full_digits) >= 5 and (
            full_digits in pdf_info["digits_raw"] or full_digits in pdf_info["digits_fixed"]
        ):
            return True

    return False


def _extract_core_product_name(name: str) -> str:
    """Отсекает длинные списки комплектации после 'в составе:', 'в комплекте:' и т.п."""
    s = (name or "").strip()
    s = re.split(r"(?:,|\s)\s*(?:в\s+составе|в\s+комплекте|включая)\s*:?", s, maxsplit=1, flags=re.IGNORECASE)[0]
    return s.strip()


def _extract_model_tokens(name: str) -> List[str]:
    """Извлекает реальные артикулы и марки (исключая единицы измерения вроде 220В, 500Вт, 1000мм)."""
    raw_tokens = re.findall(r"[A-Za-zА-Яа-я0-9№][A-Za-zА-Яа-я0-9./_-]{2,}", name or "")
    unit_suffix = re.compile(
        r"^\d+(?:[.,]\d+)?(?:мм|см|м|кг|г|л|мл|вт|квт|в|а|ач|гц|мгц|ггц|бар|мпа|кпа|шт|предм|компл)$",
        re.I,
    )
    models: List[str] = []
    for tok in raw_tokens:
        if unit_suffix.match(tok):
            continue
        has_digit = bool(re.search(r"\d", tok))
        has_latin = bool(re.search(r"[A-Za-z№]", tok))
        if (has_digit and has_latin) or (has_latin and len(tok) >= 4) or re.search(r"[А-Яа-я]+-\d+|\d+-[А-Яа-я]+", tok):
            clean = _compact_ocr_text(tok)
            if len(clean) >= 4 and not clean.isdigit():
                models.append(clean)
    return list(dict.fromkeys(models))


def _name_matches_pdf(target_name: str, pdf_info: dict) -> Tuple[bool, int]:
    norm_pdf = pdf_info["norm"]
    compact_pdf = pdf_info["compact"]
    core_name = _extract_core_product_name(target_name)
    target_norm = _norm_ocr_text(core_name)
    target_compact = _compact_ocr_text(core_name)

    if not target_compact or not compact_pdf:
        return False, 0

    # 1. Прямое вхождение начала основного наименования
    head_compact = target_compact[:26]
    if len(head_compact) >= 10 and head_compact in compact_pdf:
        return True, 100

    # 2. Совпадение уникального артикула / модели
    models = _extract_model_tokens(core_name)
    if models:
        for m in models:
            if m in compact_pdf:
                return True, 90
            if len(m) >= 6:
                grams = [m[i:i + 4] for i in range(len(m) - 3)]
                if grams and sum(1 for g in grams if g in compact_pdf) / len(grams) >= 0.7:
                    return True, 80

    # 3. Совпадение значимых слов (с учетом основ слов >= 5 символов для устойчивости к падежам и опечаткам)
    words = [
        w for w in re.findall(r"[а-я]{4,}", target_norm)
        if w not in _STOP_WORDS
    ]
    words = list(dict.fromkeys(words))[:12]
    word_ratio = 0.0
    if words:
        matched_words = 0
        for w in words:
            stem = w[:5] if len(w) >= 6 else w
            if w in norm_pdf or w in compact_pdf or stem in compact_pdf:
                matched_words += 1
        word_ratio = matched_words / len(words)
        if word_ratio >= 0.35:
            return True, int(word_ratio * 100)

    # 4. N-граммная проверка по основному названию
    sample = target_compact[:50]
    if len(sample) >= 12:
        grams = [sample[i:i + 4] for i in range(len(sample) - 3)]
        matched_grams = sum(1 for g in grams if g in compact_pdf)
        gram_ratio = matched_grams / len(grams)
        if gram_ratio >= 0.45:
            return True, int(gram_ratio * 100)

    return False, int(word_ratio * 100)


def _inn_matches_pdf(inn: str, company_name: str, pdf_info: dict) -> bool:
    digits_raw = pdf_info["digits_raw"]
    digits_fixed = pdf_info["digits_fixed"]
    norm_pdf = pdf_info["norm"]

    if inn in digits_raw or inn in digits_fixed:
        return True

    if len(inn) in (10, 12):
        sub8_start = inn[:8]
        sub8_end = inn[-8:]
        has_partial_inn = (
            sub8_start in digits_raw or sub8_start in digits_fixed
            or sub8_end in digits_raw or sub8_end in digits_fixed
        )
        comp_words = [
            w for w in re.findall(r"[а-я]{4,}", _norm_ocr_text(company_name))
            if w not in {"общество", "ограниченной", "ответственностью", "индивидуальный", "предприниматель", "компания", "групп", "торговый"}
        ]
        has_comp_name = any(w in norm_pdf for w in comp_words)
        has_inn_label = ("инн" in norm_pdf or "огрн" in norm_pdf)

        if has_partial_inn and (has_comp_name or has_inn_label):
            return True
        if has_comp_name and has_inn_label:
            return True

    return False


def _vat_status_in_pdf(pdf_info: dict) -> Tuple[bool, bool]:
    """
    Возвращает (упоминается_ли_НДС, распознана_ли_ставка_или_условие_НДС).
    Если в КП указано 'с НДС' или 'руб. с НДС' без % — это валидное условие НДС.
    """
    raw = pdf_info["raw"]
    norm = pdf_info["norm"]
    compact = pdf_info["compact"]

    has_vat_word = bool(
        re.search(r"ндс|нд5|налог\s*на\s*добавленную\s*стоимость", norm, re.IGNORECASE)
        or "ндс" in compact
    )
    if not has_vat_word:
        return False, False

    explicit_condition = bool(
        re.search(
            r"(?:ставка\s*ндс|в\s*т\.?\s*ч\.?\s*ндс|в\s*том\s*числе\s*ндс|"
            r"включая\s*ндс|с\s*учетом\s*ндс|руб\.?\s*с\s*ндс|цена\s*с\s*ндс|итого\s*с\s*ндс|сумма\s*с\s*ндс|"
            r"\bс\s*ндс\b|без\s*(?:учета\s*)?ндс|ндс\s*не\s*облагается|не\s*облагается\s*ндс|\bусн\b)",
            norm,
            re.IGNORECASE,
        )
        or any(k in compact for k in ("сндс", "безндс", "втчндс", "ставкандс"))
    )
    has_rate_percent = bool(
        re.search(r"(?:^|\D|,\d{2})(?:22|20|18|10|7|5|0)\s*[°oо]?\s*%", raw, re.IGNORECASE)
    )
    return True, (explicit_condition or has_rate_percent)


@register_rule(
    code="KAC-01",
    name="Проверка количества обосновывающих предложений в КАЦ (не менее 3)",
    stage=STAGE,
    group=GROUP_DOCS,
)
def kac_01_min_three_offers(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for kac in package.get("КА", []):
        kac_fn = kac.get("filename", "")
        kac_num = kac.get("full_num") or kac_fn
        is_gsfx = _is_gsfx_doc(kac, package)

        for item in kac.get("items", []):
            if item.get("is_fsbc"):
                continue

            cnt = int(item.get("offers_count") or len(item.get("offers") or []))
            if is_gsfx and cnt == 0:
                continue
            if cnt < 3:
                issues.append(
                    AuditIssue(
                        rule_code="KAC-01",
                        stage=STAGE,
                        group=GROUP_DOCS,
                        filename=kac_fn,
                        doc_type="КА",
                        smeta_num=kac_num,
                        position=str(item.get("num", "")),
                        check_name="Проверка количества обосновывающих предложений в КАЦ (не менее 3)",
                        description=(
                            f"По позиции №{item.get('num', '')} «{item.get('name', '')}» в КАЦ ({kac_num}) "
                            f"представлено менее 3 обосновывающих предложений (требование п. 14 Методики № 421/пр)."
                        ),
                        expected="Не менее 3 предложений",
                        actual=f"{cnt} предл.",
                        severity="Ошибка",
                    )
                )
    return issues


@register_rule(
    code="KAC-02",
    name="Проверка отсутствия дублирования поставщиков (ИНН) по одной позиции КАЦ",
    stage=STAGE,
    group=GROUP_DOCS,
)
def kac_02_unique_suppliers_inn(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for kac in package.get("КА", []):
        kac_fn = kac.get("filename", "")
        kac_num = kac.get("full_num") or kac_fn

        for item in kac.get("items", []):
            seen_inns: Dict[str, str] = {}
            for off in item.get("offers", []):
                inn = str(off.get("inn") or "").strip()
                comp = str(off.get("company_name") or "").strip()
                if not inn:
                    continue
                if inn in seen_inns:
                    issues.append(
                        AuditIssue(
                            rule_code="KAC-02",
                            stage=STAGE,
                            group=GROUP_DOCS,
                            filename=kac_fn,
                            doc_type="КА",
                            smeta_num=kac_num,
                            position=str(item.get("num", "")),
                            check_name="Проверка отсутствия дублирования поставщиков (ИНН) по одной позиции КАЦ",
                            description=(
                                f"В позиции №{item.get('num', '')} КАЦ ({kac_num}) приложено несколько предложений "
                                f"от одного поставщика с ИНН {inn} ({comp})."
                            ),
                            expected="Предложения от разных поставщиков",
                            actual=f"Повтор ИНН {inn}",
                            severity="Ошибка",
                        )
                    )
                else:
                    seen_inns[inn] = comp
    return issues


@register_rule(
    code="KAC-03",
    name="Проверка наличия приложенных файлов обоснований (КП, счетов, прайсов) в пакете",
    stage=STAGE,
    group=GROUP_DOCS,
)
def kac_03_attached_files_exist(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    kac_list = package.get("КА", [])
    if not kac_list:
        return issues

    attached_norm = {_norm_filename(fn) for fn in package.get("attached_files", [])}

    for kac in kac_list:
        kac_fn = kac.get("filename", "")
        kac_num = kac.get("full_num") or kac_fn

        for item in kac.get("items", []):
            if item.get("is_fsbc"):
                continue

            pos = str(item.get("num", ""))
            for off in item.get("offers", []):
                links = off.get("link_files") or []
                if not links:
                    issues.append(
                        AuditIssue(
                            rule_code="KAC-03",
                            stage=STAGE,
                            group=GROUP_DOCS,
                            filename=kac_fn,
                            doc_type="КА",
                            smeta_num=kac_num,
                            position=pos,
                            check_name="Проверка наличия приложенных файлов обоснований (КП, счетов, прайсов) в пакете",
                            description=(
                                f"В позиции №{pos} КАЦ ({kac_num}) для предложения №{off.get('offer_num', '')} "
                                f"({off.get('company_name', '')}) не указана ссылка на файл обоснования."
                            ),
                            expected="Ссылка на PDF/скан обоснования",
                            actual="Ссылка не заполнена",
                            severity="Ошибка",
                        )
                    )
                    continue

                for lf in links:
                    if _norm_filename(lf) not in attached_norm:
                        issues.append(
                            AuditIssue(
                                rule_code="KAC-03",
                                stage=STAGE,
                                group=GROUP_DOCS,
                                filename=kac_fn,
                                doc_type="КА",
                                smeta_num=kac_num,
                                position=pos,
                                check_name="Проверка наличия приложенных файлов обоснований (КП, счетов, прайсов) в пакете",
                                description=(
                                    f"В позиции №{pos} КАЦ ({kac_num}) указан файл обоснования «{lf}», "
                                    f"но он отсутствует в загруженном архиве/пакете документов."
                                ),
                                expected=lf,
                                actual="Файл не найден в пакете",
                                severity="Ошибка",
                            )
                        )
    return issues


@register_rule(
    code="KAC-04",
    name="Проверка выбора поставщика с минимальной сметной ценой без НДС в КАЦ",
    stage=STAGE,
    group=GROUP_PRICE,
)
def kac_04_min_price_winner(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for kac in package.get("КА", []):
        kac_fn = kac.get("filename", "")
        kac_num = kac.get("full_num") or kac_fn

        for item in kac.get("items", []):
            pos = str(item.get("num", ""))
            offers = item.get("offers") or []
            if not offers:
                continue

            winners = [o for o in offers if o.get("is_winner")]
            if len(winners) != 1:
                issues.append(
                    AuditIssue(
                        rule_code="KAC-04",
                        stage=STAGE,
                        group=GROUP_PRICE,
                        filename=kac_fn,
                        doc_type="КА",
                        smeta_num=kac_num,
                        position=pos,
                        check_name="Проверка выбора поставщика с минимальной сметной ценой без НДС в КАЦ",
                        description=(
                            f"В позиции №{pos} КАЦ ({kac_num}) должно быть выбрано ровно одно предложение-победитель "
                            f"(Winner=true), фактически отмечено: {len(winners)}."
                        ),
                        expected="1 победитель",
                        actual=f"{len(winners)} шт.",
                        severity="Ошибка",
                    )
                )
                continue

            win = winners[0]
            win_price = float(win.get("estimate_without_vat") or 0.0)
            valid_prices = [
                float(o.get("estimate_without_vat") or 0.0)
                for o in offers
                if float(o.get("estimate_without_vat") or 0.0) > 0
            ]
            if valid_prices and win_price > 0:
                min_price = min(valid_prices)
                if win_price - min_price > 0.01:
                    issues.append(
                        AuditIssue(
                            rule_code="KAC-04",
                            stage=STAGE,
                            group=GROUP_PRICE,
                            filename=kac_fn,
                            doc_type="КА",
                            smeta_num=kac_num,
                            position=pos,
                            check_name="Проверка выбора поставщика с минимальной сметной ценой без НДС в КАЦ",
                            description=(
                                f"В позиции №{pos} КАЦ ({kac_num}) победителем выбрано предложение "
                                f"«{win.get('company_name', '')}» с ценой {win_price:.2f} руб., тогда как среди "
                                f"предложений имеется более низкая сметная цена {min_price:.2f} руб."
                            ),
                            expected=f"{min_price:.2f}",
                            actual=f"{win_price:.2f}",
                            severity="Ошибка",
                        )
                    )
    return issues


@register_rule(
    code="KAC-05",
    name="Баланс отпускных и сметных цен (без НДС / с НДС) в предложениях КАЦ",
    stage=STAGE,
    group=GROUP_PRICE,
)
def kac_05_price_vat_consistency(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for kac in package.get("КА", []):
        kac_fn = kac.get("filename", "")
        kac_num = kac.get("full_num") or kac_fn

        for item in kac.get("items", []):
            pos = str(item.get("num", ""))
            for off in item.get("offers", []):
                no_vat = float(off.get("offer_without_vat") or 0.0)
                with_vat = float(off.get("offer_with_vat") or 0.0)
                est_no_vat = float(off.get("estimate_without_vat") or 0.0)

                if est_no_vat <= 0:
                    issues.append(
                        AuditIssue(
                            rule_code="KAC-05",
                            stage=STAGE,
                            group=GROUP_PRICE,
                            filename=kac_fn,
                            doc_type="КА",
                            smeta_num=kac_num,
                            position=pos,
                            check_name="Баланс отпускных и сметных цен (без НДС / с НДС) в предложениях КАЦ",
                            description=(
                                f"В позиции №{pos} КАЦ ({kac_num}) в предложении №{off.get('offer_num', '')} "
                                f"сметная цена без НДС равна 0 или не заполнена."
                            ),
                            expected="> 0.00",
                            actual=f"{est_no_vat:.2f}",
                            severity="Ошибка",
                        )
                    )

                if no_vat > 0 and with_vat > 0 and no_vat - with_vat > 0.01:
                    issues.append(
                        AuditIssue(
                            rule_code="KAC-05",
                            stage=STAGE,
                            group=GROUP_PRICE,
                            filename=kac_fn,
                            doc_type="КА",
                            smeta_num=kac_num,
                            position=pos,
                            check_name="Баланс отпускных и сметных цен (без НДС / с НДС) в предложениях КАЦ",
                            description=(
                                f"В позиции №{pos} КАЦ ({kac_num}) в предложении №{off.get('offer_num', '')} "
                                f"отпускная цена без НДС ({no_vat:.2f}) превышает цену с НДС ({with_vat:.2f})."
                            ),
                            expected=f"<= {with_vat:.2f}",
                            actual=f"{no_vat:.2f}",
                            severity="Ошибка",
                        )
                    )
    return issues


@register_rule(
    code="KAC-06",
    name="Срок действия коммерческих предложений (не старше 6 месяцев)",
    stage=STAGE,
    group=GROUP_DOCS,
)
def kac_06_offer_dates_freshness(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    for kac in package.get("КА", []):
        kac_fn = kac.get("filename", "")
        kac_num = kac.get("full_num") or kac_fn

        for item in kac.get("items", []):
            pos = str(item.get("num", ""))
            offers = item.get("offers") or []
            parsed_dates = [
                (off, _parse_date(off.get("offer_date")))
                for off in offers
                if _parse_date(off.get("offer_date")) is not None
            ]
            if len(parsed_dates) < 2:
                continue

            latest_dt = max(dt for _, dt in parsed_dates)
            for off, dt in parsed_dates:
                diff_days = (latest_dt - dt).days
                if diff_days > 183:
                    issues.append(
                        AuditIssue(
                            rule_code="KAC-06",
                            stage=STAGE,
                            group=GROUP_DOCS,
                            filename=kac_fn,
                            doc_type="КА",
                            smeta_num=kac_num,
                            position=pos,
                            check_name="Срок действия коммерческих предложений (не старше 6 месяцев)",
                            description=(
                                f"В позиции №{pos} КАЦ ({kac_num}) коммерческое предложение №{off.get('offer_num', '')} "
                                f"от {off.get('offer_date', '')} устарело более чем на 6 месяцев относительно актуальных КП "
                                f"({latest_dt.strftime('%d.%m.%Y')})."
                            ),
                            expected="Разница не более 6 месяцев (183 дн.)",
                            actual=f"{diff_days} дн. ({off.get('offer_date', '')})",
                            severity="Замечание",
                        )
                    )
    return issues


@register_rule(
    code="KAC-07",
    name="OCR-верификация скан-копий КП: наименование ресурса",
    stage=STAGE,
    group=GROUP_PDF,
)
def kac_07_pdf_name_match(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    pdf_index = _build_pdf_index(package)
    if not pdf_index:
        return issues

    for kac in package.get("КА", []):
        kac_fn = kac.get("filename", "")
        kac_num = kac.get("full_num") or kac_fn

        for item in kac.get("items", []):
            pos = str(item.get("num", ""))
            for off in item.get("offers", []):
                target_name = (off.get("offer_name") or item.get("name") or "").strip()
                if not target_name:
                    continue

                for lf in off.get("link_files") or []:
                    if not lf.lower().endswith(".pdf"):
                        continue
                    pdf_info = pdf_index.get(_norm_filename(lf))
                    if not pdf_info or len(pdf_info["raw"].strip()) < 20:
                        continue

                    ok, pct = _name_matches_pdf(target_name, pdf_info)
                    if not ok:
                        short_target = target_name[:120] + ("..." if len(target_name) > 120 else "")
                        issues.append(
                            AuditIssue(
                                rule_code="KAC-07",
                                stage=STAGE,
                                group=GROUP_PDF,
                                filename=kac_fn,
                                doc_type="КА",
                                smeta_num=kac_num,
                                position=pos,
                                check_name="OCR-верификация скан-копий КП: наименование ресурса",
                                description=(
                                    f"В позиции №{pos} КАЦ ({kac_num}) наименование «{short_target}» "
                                    f"не найдено в тексте приложенного файла КП «{lf}» (совпадение ключевых слов {pct}%)."
                                ),
                                expected=short_target,
                                actual=f"Не подтверждено в {lf}",
                                severity="Замечание",
                            )
                        )
    return issues


@register_rule(
    code="KAC-08",
    name="OCR-верификация скан-копий КП: цена предложения",
    stage=STAGE,
    group=GROUP_PDF,
)
def kac_08_pdf_price_match(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    pdf_index = _build_pdf_index(package)
    if not pdf_index:
        return issues

    for kac in package.get("КА", []):
        kac_fn = kac.get("filename", "")
        kac_num = kac.get("full_num") or kac_fn

        for item in kac.get("items", []):
            pos = str(item.get("num", ""))
            for off in item.get("offers", []):
                no_vat = float(off.get("offer_without_vat") or 0.0)
                with_vat = float(off.get("offer_with_vat") or 0.0)
                if no_vat <= 0 and with_vat <= 0:
                    continue

                for lf in off.get("link_files") or []:
                    if not lf.lower().endswith(".pdf"):
                        continue
                    pdf_info = pdf_index.get(_norm_filename(lf))
                    if not pdf_info or len(pdf_info["raw"].strip()) < 20:
                        continue

                    found_no_vat = _price_exists_in_text(no_vat, pdf_info)
                    found_with_vat = _price_exists_in_text(with_vat, pdf_info)

                    if not found_no_vat and not found_with_vat:
                        expected_str: List[str] = []
                        if no_vat > 0:
                            expected_str.append(f"{no_vat:.2f} (без НДС)")
                        if with_vat > 0:
                            expected_str.append(f"{with_vat:.2f} (с НДС)")

                        issues.append(
                            AuditIssue(
                                rule_code="KAC-08",
                                stage=STAGE,
                                group=GROUP_PDF,
                                filename=kac_fn,
                                doc_type="КА",
                                smeta_num=kac_num,
                                position=pos,
                                check_name="OCR-верификация скан-копий КП: цена предложения",
                                description=(
                                    f"В позиции №{pos} КАЦ ({kac_num}) ни цена без НДС ({no_vat:.2f}), "
                                    f"ни цена с НДС ({with_vat:.2f}) не найдены в тексте приложенного файла КП «{lf}»."
                                ),
                                expected=" или ".join(expected_str),
                                actual=f"Цена не найдена в {lf}",
                                severity="Ошибка",
                            )
                        )
    return issues


@register_rule(
    code="KAC-09",
    name="OCR-верификация скан-копий КП: наличие и ставка НДС",
    stage=STAGE,
    group=GROUP_PDF,
)
def kac_09_pdf_vat_mention_and_rate(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    pdf_index = _build_pdf_index(package)
    if not pdf_index:
        return issues

    for kac in package.get("КА", []):
        kac_fn = kac.get("filename", "")
        kac_num = kac.get("full_num") or kac_fn

        for item in kac.get("items", []):
            pos = str(item.get("num", ""))
            for off in item.get("offers", []):
                for lf in off.get("link_files") or []:
                    if not lf.lower().endswith(".pdf"):
                        continue
                    pdf_info = pdf_index.get(_norm_filename(lf))
                    if not pdf_info or len(pdf_info["raw"].strip()) < 20:
                        continue

                    has_vat_word, has_vat_rate = _vat_status_in_pdf(pdf_info)
                    if not has_vat_word:
                        issues.append(
                            AuditIssue(
                                rule_code="KAC-09",
                                stage=STAGE,
                                group=GROUP_PDF,
                                filename=kac_fn,
                                doc_type="КА",
                                smeta_num=kac_num,
                                position=pos,
                                check_name="OCR-верификация скан-копий КП: наличие и ставка НДС",
                                description=(
                                    f"В позиции №{pos} КАЦ ({kac_num}) в файле КП «{lf}» отсутствует "
                                    f"упоминание об НДС в стоимости (включен ли НДС в цену или нет)."
                                ),
                                expected="Указание «в т.ч. НДС ...%» или «Без НДС»",
                                actual="Упоминание НДС отсутствует",
                                severity="Ошибка",
                            )
                        )
                    elif not has_vat_rate:
                        issues.append(
                            AuditIssue(
                                rule_code="KAC-09",
                                stage=STAGE,
                                group=GROUP_PDF,
                                filename=kac_fn,
                                doc_type="КА",
                                smeta_num=kac_num,
                                position=pos,
                                check_name="OCR-верификация скан-копий КП: наличие и ставка НДС",
                                description=(
                                    f"В позиции №{pos} КАЦ ({kac_num}) в файле КП «{lf}» упоминается НДС, "
                                    f"но не указана конкретная ставка НДС (например, 22%, 20%, 10%, 5%, 7%, 0% или «Без НДС»)."
                                ),
                                expected="Указание ставки НДС или Без НДС",
                                actual="Ставка НДС не распознана",
                                severity="Уведомление",
                            )
                        )
    return issues


@register_rule(
    code="KAC-10",
    name="OCR-верификация скан-копий КП: ИНН поставщика",
    stage=STAGE,
    group=GROUP_PDF,
)
def kac_10_pdf_inn_match(package: dict, ctx: dict) -> List[AuditIssue]:
    issues: List[AuditIssue] = []
    pdf_index = _build_pdf_index(package)
    if not pdf_index:
        return issues

    for kac in package.get("КА", []):
        kac_fn = kac.get("filename", "")
        kac_num = kac.get("full_num") or kac_fn

        for item in kac.get("items", []):
            pos = str(item.get("num", ""))
            for off in item.get("offers", []):
                inn = re.sub(r"\D", "", str(off.get("inn") or ""))
                if len(inn) not in (10, 12):
                    continue
                comp = str(off.get("company_name") or "")

                for lf in off.get("link_files") or []:
                    if not lf.lower().endswith(".pdf"):
                        continue
                    pdf_info = pdf_index.get(_norm_filename(lf))
                    if not pdf_info or len(pdf_info["raw"].strip()) < 20:
                        continue

                    if not _inn_matches_pdf(inn, comp, pdf_info):
                        issues.append(
                            AuditIssue(
                                rule_code="KAC-10",
                                stage=STAGE,
                                group=GROUP_PDF,
                                filename=kac_fn,
                                doc_type="КА",
                                smeta_num=kac_num,
                                position=pos,
                                check_name="OCR-верификация скан-копий КП: ИНН поставщика",
                                description=(
                                    f"В позиции №{pos} КАЦ ({kac_num}) ИНН поставщика {inn} "
                                    f"({comp}) не найден в приложенном файле КП «{lf}»."
                                ),
                                expected=f"ИНН {inn}",
                                actual=f"Не найден в {lf}",
                                severity="Ошибка",
                            )
                        )
    return issues
