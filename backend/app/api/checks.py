import asyncio
from typing import List, Optional
from fastapi import APIRouter, UploadFile, File, Query
from fastapi.responses import StreamingResponse, HTMLResponse
from app.parsers.package_parser import parse_uploaded_package
from app.validators.engine import run_package_audit, export_issues_to_excel, get_available_rules

router = APIRouter()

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

@router.get("/test-ui", response_class=HTMLResponse, summary="Удобная форма для пакетной загрузки папки и выгрузки в Excel")
async def local_test_ui():
    return """
    <!DOCTYPE html>
    <html lang="ru">
    <head>
        <meta charset="UTF-8">
        <title>СметаЭксперт — Локальный тестер проверок</title>
        <style>
            body { font-family: 'Segoe UI', Tahoma, sans-serif; max-width: 720px; margin: 40px auto; padding: 20px; background: #f4f6f9; color: #222; }
            .card { background: #fff; padding: 28px; border-radius: 10px; box-shadow: 0 4px 12px rgba(0,0,0,0.08); }
            h2 { margin-top: 0; color: #1a365d; }
            .box { border: 2px dashed #cbd5e1; border-radius: 8px; padding: 20px; text-align: center; background: #f8fafc; margin-bottom: 18px; }
            .btn-group { display: flex; gap: 12px; justify-content: center; margin-top: 10px; }
            button, .file-btn { background: #2563eb; color: #fff; border: none; padding: 10px 18px; border-radius: 6px; font-size: 14px; cursor: pointer; font-weight: 600; display: inline-block; }
            button:hover, .file-btn:hover { background: #1d4ed8; }
            .file-btn.secondary { background: #475569; }
            .file-btn.secondary:hover { background: #334155; }
            input[type="file"] { display: none; }
            #file-list { margin-top: 12px; font-size: 13px; color: #334155; text-align: left; max-height: 160px; overflow-y: auto; }
            .options { margin: 18px 0; padding: 14px; background: #f1f5f9; border-radius: 6px; }
            .rules-list { margin-top: 10px; max-height: 200px; overflow-y: auto; border-top: 1px solid #cbd5e1; padding-top: 10px; }
            .rule-item { display: block; margin: 6px 0; font-size: 13px; }
            #submit-btn { width: 100%; padding: 14px; font-size: 16px; background: #16a34a; margin-top: 10px; }
            #submit-btn:hover { background: #15803d; }
            #submit-btn:disabled { background: #94a3b8; cursor: not-allowed; }
            #status { margin-top: 14px; font-size: 14px; font-weight: 600; text-align: center; }
        </style>
    </head>
    <body>
        <div class="card">
            <h2>Проверка пакета сметной документации</h2>
            <div class="box">
                <div>Выберите папку с проектом целиком или выделите несколько файлов (.gge, .xml, .gsfx, .zip)</div>
                <div class="btn-group">
                    <label class="file-btn">
                        📁 Выбрать всю папку
                        <input type="file" id="folderInput" webkitdirectory directory multiple>
                    </label>
                    <label class="file-btn secondary">
                        📄 Выбрать несколько файлов
                        <input type="file" id="filesInput" multiple accept=".gge,.xml,.gsfx,.zip">
                    </label>
                </div>
                <div id="file-list">Файлы пока не выбраны</div>
            </div>

            <div class="options">
                <label style="font-weight: 600; cursor: pointer;">
                    <input type="checkbox" id="reexam"> Повторная экспертиза (не требовать обязательных ссылок на ВОР)
                </label>
                <div style="margin-top: 12px; font-weight: 600;">
                    Проверки (XSD-схема Минстроя проверяется всегда):
                </div>
                <div class="rules-list" id="rulesContainer">Загрузка списка правил...</div>
            </div>

            <button id="submit-btn" onclick="runAudit()" disabled>Запустить проверку и скачать Excel-протокол</button>
            <div id="status"></div>
        </div>
        <script>
            let selectedFiles = [];

            function handleFiles(fileList) {
                const allowed = ['.gge', '.xml', '.gsfx', '.zip'];
                selectedFiles = Array.from(fileList).filter(f =>
                    allowed.some(ext => f.name.toLowerCase().endsWith(ext))
                );
                const listEl = document.getElementById('file-list');
                const btn = document.getElementById('submit-btn');
                if (selectedFiles.length === 0) {
                    listEl.innerHTML = '<span style="color:#dc2626;">Подходящие файлы (.gge, .xml, .gsfx) не найдены</span>';
                    btn.disabled = true;
                } else {
                    listEl.innerHTML = `<b>Выбрано файлов: ${selectedFiles.length}</b><br>` +
                        selectedFiles.map(f => `• ${f.name}`).join('<br>');
                    btn.disabled = false;
                }
            }

            document.getElementById('folderInput').addEventListener('change', e => handleFiles(e.target.files));
            document.getElementById('filesInput').addEventListener('change', e => handleFiles(e.target.files));

            fetch('/api/checks/rules').then(r => r.json()).then(data => {
                const container = document.getElementById('rulesContainer');
                if (!data.rules || data.rules.length === 0) {
                    container.innerHTML = '<i style="color:#64748b;">Дополнительные правила пока не добавлены (выполнится только проверка XSD).</i>';
                    return;
                }
                container.innerHTML = `<label class="rule-item"><input type="checkbox" id="selectAll" checked onchange="toggleAll(this)"> <b>Выбрать / снять все (${data.rules.length})</b></label>` +
                    data.rules.map(r => `<label class="rule-item"><input type="checkbox" class="rule-cb" value="${r.code}" checked> [${r.code}] ${r.name}</label>`).join('');
            });

            function toggleAll(source) {
                document.querySelectorAll('.rule-cb').forEach(cb => cb.checked = source.checked);
            }

            async function runAudit() {
                const btn = document.getElementById('submit-btn');
                const status = document.getElementById('status');
                btn.disabled = true;
                status.style.color = '#2563eb';
                status.textContent = 'Идет парсинг и проверка документов...';

                const formData = new FormData();
                selectedFiles.forEach(f => formData.append('files', f, f.name));

                const params = new URLSearchParams();
                params.append('is_reexamination', document.getElementById('reexam').checked);
                document.querySelectorAll('.rule-cb:checked').forEach(cb => params.append('rules', cb.value));

                try {
                    const resp = await fetch(`/api/checks/audit-excel?${params.toString()}`, {
                        method: 'POST',
                        body: formData
                    });
                    if (!resp.ok) {
                        const errText = await resp.text();
                        throw new Error(errText);
                    }
                    const blob = await resp.blob();
                    const url = window.URL.createObjectURL(blob);
                    const a = document.createElement('a');
                    a.href = url;
                    a.download = 'Protocol_Audit.xlsx';
                    document.body.appendChild(a);
                    a.click();
                    a.remove();
                    status.style.color = '#16a34a';
                    status.textContent = 'Готово! Протокол Protocol_Audit.xlsx скачан.';
                } catch (err) {
                    status.style.color = '#dc2626';
                    status.textContent = 'Ошибка: ' + err.message;
                } finally {
                    btn.disabled = false;
                }
            }
        </script>
    </body>
    </html>
    """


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
async def list_audit_rules():
    return {"rules": get_available_rules()}


@router.post(
    "/audit-excel",
    summary="2. Тестирование: проверить пакет и скачать 8-колоночный Excel",
    openapi_extra=MULTIPART_FILES_SCHEMA,
)
async def audit_files_to_excel(
    files: List[UploadFile] = File(...),
    rules: Optional[List[str]] = Query(None, description="Коды выбранных правил (если пусто — запускаются все)"),
    is_reexamination: bool = Query(False, description="Повторная экспертиза (без обязательной привязки к ВОР)"),
):
    raw_files = [(f.filename or "unnamed.xml", await f.read()) for f in files]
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
    summary="3. Для фронтенда: экранные формы документов + общий и детальный протокол",
    openapi_extra=MULTIPART_FILES_SCHEMA,
)
async def audit_files_for_frontend(
    files: List[UploadFile] = File(...),
    rules: Optional[List[str]] = Query(None, description="Коды выбранных правил (если пусто — запускаются все)"),
    is_reexamination: bool = Query(False, description="Повторная экспертиза"),
):
    raw_files = [(f.filename or "unnamed.xml", await f.read()) for f in files]
    return await asyncio.to_thread(
        _audit_json_sync, raw_files, rules, is_reexamination
    )
