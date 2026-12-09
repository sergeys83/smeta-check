import sqlite3
from fastapi import APIRouter, HTTPException, Query
from app.services.fsnb_service import (
    DB_2020_PATH,
    DB_PATH,
    FSNB_2020_DIR,
    FSNB_DIR,
    find_norm,
    find_resource,
    index_all_supplements,
    index_fsnb2020,
    index_supplement,
    init_fsnb2020_db,
    init_fsnb_db,
)
from app.services.indices_service import (
    DB_INDICES_PATH,
    INDICES_DIR,
    SPLIT_FORMS_DIR,
    find_bim_indices,
    find_split_gosr,
    find_split_resource,
    find_split_transport,
    index_all_dictionaries_indices,
    index_all_indices_dir,
    index_all_split_forms,
    init_indices_db,
)
from app.services.price_zone_service import (
    PRICE_ZONE_DIR,
    PRICE_ZONE_XSD_DIR,
    get_price_zones_data,
    get_zones_for_subject,
    resolve_price_zone,
    sync_price_zones_to_sqlite,
    validate_price_zone_xml,
)

router = APIRouter()


@router.get("/fsnb/status", summary="Статус загруженных баз ФСНБ-2022 и ФСНБ-2020")
def get_fsnb_status():
    init_fsnb_db()
    available = [d.name for d in sorted(FSNB_DIR.iterdir()) if d.is_dir()] if FSNB_DIR.exists() else []
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows_2022 = conn.execute(
            """
            SELECT supplement, code_prefix, collection, decree_name, filename, records_count, loaded_at
            FROM fsnb_sources
            ORDER BY supplement, filename
            """
        ).fetchall()

    available_2020 = [f.name for f in sorted(FSNB_2020_DIR.glob("*.xml"))] if FSNB_2020_DIR.exists() else []
    rows_2020 = []
    if DB_2020_PATH.exists():
        with sqlite3.connect(DB_2020_PATH) as conn:
            conn.row_factory = sqlite3.Row
            rows_2020 = conn.execute(
                """
                SELECT prefix, decree, filename, records_count, loaded_at
                FROM fsnb_sources
                ORDER BY filename
                """
            ).fetchall()

    return {
        "fsnb_dir": str(FSNB_DIR),
        "available_folders": available,
        "indexed": [dict(r) for r in rows_2022],
        "fsnb_2020": {
            "dir": str(FSNB_2020_DIR),
            "db_path": str(DB_2020_PATH),
            "available_files": available_2020,
            "indexed": [dict(r) for r in rows_2020],
        },
    }


@router.post("/fsnb/index/{supplement}", summary="Проиндексировать выбранное дополнение ФСНБ-2022 (например, 19)")
def run_index_supplement(supplement: str, force: bool = Query(False)):
    try:
        stats = index_supplement(supplement, force=force)
        return {"status": "ok", "supplement": supplement, "files": stats}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/fsnb/index-all", summary="Проиндексировать все дополнения из папки FSNB-2022")
def run_index_all(force: bool = Query(False)):
    try:
        summary = index_all_supplements(force=force)
        return {"status": "ok", "summary": summary}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/fsnb-2020/index", summary="Проиндексировать базу ФСНБ-2020 в отдельный файл fsnb2020.db")
def run_index_fsnb2020(force: bool = Query(False)):
    try:
        init_fsnb2020_db()
        stats = index_fsnb2020(force=force)
        return {"status": "ok", "base": "2020", "stats": stats}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/fsnb/lookup", summary="Проверить код расценки или ресурса в ФСНБ-2022 или ФСНБ-2020")
def lookup_fsnb_code(
    code: str,
    prefix: str | None = Query(None, description="Префикс: ГЭСН, ГЭСНм, ФЕР, ФЕРм, ФССЦ, ФСЭМ"),
    supplement: str | None = Query(None, description="Номер дополнения для 2022: 13..19"),
    base_year: str = Query("2022", description="Редакция базы: 2022 или 2020"),
):
    norm = find_norm(code, code_prefix=prefix, supplement=supplement, base_year=base_year)
    if norm:
        return {"found": True, "type": norm.get("code_prefix") or norm.get("prefix"), "item": norm}
    res = find_resource(code, supplement=supplement, base_year=base_year)
    if res:
        return {"found": True, "type": res.get("prefix") or "ФСБЦ", "item": res}
    return {"found": False, "code": code, "base_year": base_year}


@router.get("/indices/status", summary="Статус загруженных баз индексов Минстроя и сплит-форм ФГИС ЦС")
def get_indices_status():
    init_indices_db()
    available_indices = [f.name for f in sorted(INDICES_DIR.iterdir()) if f.is_file() and f.suffix.lower() in (".json", ".xml")] if INDICES_DIR.exists() else []
    available_splits = [f.name for f in sorted(SPLIT_FORMS_DIR.glob("*.xml"))] if SPLIT_FORMS_DIR.exists() else []

    with sqlite3.connect(DB_INDICES_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT source_type, folder, region_code, period, filename, records_count, loaded_at
            FROM index_sources
            ORDER BY folder, filename
            """
        ).fetchall()

    return {
        "db_path": str(DB_INDICES_PATH),
        "indices": {
            "dir": str(INDICES_DIR),
            "available_files": available_indices,
            "indexed": [dict(r) for r in rows if r["folder"] == "indices"],
        },
        "split_forms": {
            "dir": str(SPLIT_FORMS_DIR),
            "available_files": available_splits,
            "indexed": [dict(r) for r in rows if r["folder"] == "split-forms"],
        },
    }


@router.post("/indices/index", summary="Проиндексировать файлы индексов Минстроя из папки indices")
def run_index_bim(force: bool = Query(False)):
    try:
        stats = index_all_indices_dir(force=force)
        return {"status": "ok", "folder": "indices", "files": stats}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/split-forms/index", summary="Проиндексировать сплит-формы ФГИС ЦС из папки split-forms")
def run_index_split_forms(force: bool = Query(False)):
    try:
        stats = index_all_split_forms(force=force)
        return {"status": "ok", "folder": "split-forms", "files": stats}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/indices/index-all", summary="Проиндексировать все папки indices и split-forms в indices.db")
def run_index_all_indices(force: bool = Query(False)):
    try:
        summary = index_all_dictionaries_indices(force=force)
        return {"status": "ok", "summary": summary}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/indices/lookup", summary="Проверить индекс или цену ресурса в indices.db")
def lookup_index_or_split(
    region: str = Query(..., description="Код субъекта РФ, например 77"),
    period: str = Query("", description="Период, например 2026-Q2"),
    code: str | None = Query(None, description="Код ресурса / группы ГОСР / перевозки"),
    object_type: str = Query("", description="Вид объекта строительства для БИМ"),
):
    if code:
        res = find_split_resource(code, region_code=region, period=period)
        if res:
            return {"found": True, "type": "split_resource", "item": res}
        gosr = find_split_gosr(code, region_code=region, period=period)
        if gosr:
            return {"found": True, "type": "split_gosr", "item": gosr}
        tr = find_split_transport(code, region_code=region, period=period)
        if tr:
            return {"found": True, "type": "split_transport", "item": tr}
        return {"found": False, "region": region, "period": period, "code": code}

    bim = find_bim_indices(region_code=region, period=period, object_type=object_type)
    if bim:
        return {"found": True, "type": "bim_indices", "item": bim}
    return {"found": False, "region": region, "period": period, "object_type": object_type}


@router.get("/price-zones/status", summary="Статус справочника ценовых зон ФГИС ЦС и XSD-валидация")
def get_price_zones_status():
    is_valid, message = validate_price_zone_xml()
    data = get_price_zones_data()
    return {
        "dir": str(PRICE_ZONE_DIR),
        "xsd_dir": str(PRICE_ZONE_XSD_DIR),
        "valid": is_valid,
        "validation_message": message,
        "meta": data.get("meta", {}),
        "total_zones": len(data.get("all_zones", [])),
        "subjects_count": len(data.get("zones_by_subject", {})),
    }


@router.post("/price-zones/sync", summary="Синхронизировать справочник ценовых зон в indices.db")
def run_sync_price_zones():
    is_valid, message = validate_price_zone_xml()
    if not is_valid:
        raise HTTPException(status_code=400, detail=message)
    count = sync_price_zones_to_sqlite()
    return {"status": "ok", "synced_zones": count}


@router.get("/price-zones/subject/{subject_code}", summary="Получить все ценовые зоны субъекта РФ")
def list_subject_price_zones(subject_code: str):
    zones = get_zones_for_subject(subject_code)
    if not zones:
        raise HTTPException(status_code=404, detail=f"Ценовые зоны для субъекта '{subject_code}' не найдены")
    return {"subject_code": subject_code, "count": len(zones), "zones": zones}


@router.get("/price-zones/resolve", summary="Определить ценовую зону по реквизитам объекта")
def api_resolve_price_zone(
    subject_code: str = Query("", description="Код субъекта РФ, например 24 или 77"),
    municipality: str = Query("", description="Муниципальное образование или район"),
    center_name: str = Query("", description="Центр ценовой зоны, например Норильск"),
    zone_code: str = Query("", description="Прямой код ценовой зоны, например 24.03"),
):
    return resolve_price_zone(
        subject_code=subject_code,
        municipality=municipality,
        center_name=center_name,
        zone_code=zone_code,
    )
