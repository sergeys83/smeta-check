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

