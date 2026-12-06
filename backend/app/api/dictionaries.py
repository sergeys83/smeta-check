import sqlite3
from fastapi import APIRouter, HTTPException, Query
from app.services.fsnb_service import (
    DB_PATH,
    FSNB_DIR,
    find_norm,
    find_resource,
    index_all_supplements,
    index_supplement,
    init_fsnb_db,
)

router = APIRouter()


@router.get("/fsnb/status", summary="Статус загруженных дополнений ФСНБ-2022")
def get_fsnb_status():
    init_fsnb_db()
    available = [d.name for d in sorted(FSNB_DIR.iterdir()) if d.is_dir()] if FSNB_DIR.exists() else []
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT supplement, code_prefix, collection, decree_name, filename, records_count, loaded_at
            FROM fsnb_sources
            ORDER BY supplement, filename
            """
        ).fetchall()
    return {
        "fsnb_dir": str(FSNB_DIR),
        "available_folders": available,
        "indexed": [dict(r) for r in rows],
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


@router.get("/fsnb/lookup", summary="Проверить код расценки ГЭСН или ресурса ФСБЦ в базе")
def lookup_fsnb_code(
    code: str,
    prefix: str | None = Query(None, description="Префикс: ГЭСН, ГЭСНм, ГЭСНп, ГЭСНр, ГЭСНмр"),
    supplement: str | None = Query(None, description="Номер дополнения: 13..19"),
):
    norm = find_norm(code, code_prefix=prefix, supplement=supplement)
    if norm:
        return {"found": True, "type": norm["code_prefix"], "item": norm}
    res = find_resource(code, supplement=supplement)
    if res:
        return {"found": True, "type": "ФСБЦ", "item": res}
    return {"found": False, "code": code}
