import asyncio
from typing import List, Optional
from fastapi import APIRouter, Depends, UploadFile, File, Query
from app.api.deps import (
    get_current_user,
    user_context,
    enforce_file_size,
    enforce_and_log_check,
)
from fastapi.responses import StreamingResponse
from app.parsers.package_parser import parse_uploaded_package
from app.validators.engine import run_package_audit, export_issues_to_excel, get_available_rules

router = APIRouter()

_AUDIT_SEMAPHORE = asyncio.Semaphore(2)

MULTIPART_FILES_SCHEMA = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["files"],
                    "properties": {
                        "files": {
                            "type": "array",
                            "items": {"type": "string", "format": "binary"},
                        }
                    },
                }
            }
        },
    }
}


def _audit_excel_sync(
    raw_files: list[tuple[str, bytes]],
    rules: Optional[List[str]],
    is_reexamination: bool,
):
    package = parse_uploaded_package(raw_files)
    issues = run_package_audit(
        raw_files, package, selected_rules=rules, is_reexamination=is_reexamination
    )
    return export_issues_to_excel(issues)


def _audit_json_sync(
    raw_files: list[tuple[str, bytes]],
    rules: Optional[List[str]],
    is_reexamination: bool,
) -> dict:
    package = parse_uploaded_package(raw_files)
    issues = run_package_audit(
        raw_files, package, selected_rules=rules, is_reexamination=is_reexamination
    )

    issues_by_file: dict[str, list] = {}
    for issue in issues:
        key = issue.filename or "Пакет в целом"
        issues_by_file.setdefault(key, []).append(issue.model_dump())

    return {
        "documents": package["documents"],
        "protocol_all": [i.model_dump() for i in issues],
        "protocol_by_document": issues_by_file,
        "summary": {
            "total": len(issues),
            "errors": sum(1 for i in issues if i.severity == "Ошибка"),
            "remarks": sum(1 for i in issues if i.severity == "Замечание"),
            "notices": sum(1 for i in issues if i.severity == "Уведомление"),
        },
    }


@router.get("/rules", summary="1. Список всех доступных проверок (для выбора на фронтенде)")
async def list_audit_rules(user=Depends(get_current_user)):
    return {"rules": get_available_rules()}

@router.post(
    "/audit-excel",
    summary="2. Проверить пакет и скачать 8-колоночный Excel-протокол",
    openapi_extra=MULTIPART_FILES_SCHEMA,
)
async def audit_files_to_excel(
    files: List[UploadFile] = File(...),
    rules: Optional[List[str]] = Query(None, description="Коды выбранных правил (если пусто — запускаются все)"),
    is_reexamination: bool = Query(False, description="Повторная проверка / корректировка (без обязательной привязки к ВОР)"),
    user=Depends(get_current_user),
):
    ctx = user_context(user)
    raw_files: list[tuple[str, bytes]] = []
    for f in files:
        data = await f.read()
        enforce_file_size(ctx, len(data), f.filename or "")
        raw_files.append((f.filename or "unnamed.xml", data))
    enforce_and_log_check(None, ctx)
    async with _AUDIT_SEMAPHORE:
        excel_stream = await asyncio.to_thread(
            _audit_excel_sync, raw_files, rules, is_reexamination
        )
    return StreamingResponse(
        excel_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Protocol_Audit.xlsx"'},
    )


@router.post(
    "/audit",
    summary="3. Экранные формы документов + общий и детальный протокол",
    openapi_extra=MULTIPART_FILES_SCHEMA,
)
async def audit_files_for_frontend(
    files: List[UploadFile] = File(...),
    rules: Optional[List[str]] = Query(None, description="Коды выбранных правил (если пусто — запускаются все)"),
    is_reexamination: bool = Query(False, description="Повторная проверка / корректировка"),
    user=Depends(get_current_user),
):
    ctx = user_context(user)
    raw_files: list[tuple[str, bytes]] = []
    for f in files:
        data = await f.read()
        enforce_file_size(ctx, len(data), f.filename or "")
        raw_files.append((f.filename or "unnamed.xml", data))
    enforce_and_log_check(None, ctx)
    async with _AUDIT_SEMAPHORE:
        return await asyncio.to_thread(
            _audit_json_sync, raw_files, rules, is_reexamination
        )


