@echo off
chcp 65001 >nul
setlocal enableextensions

set "LOCAL_ROOT=D:\smeta-check"

:: 1. Автоматический поиск буквы диска флешки
set "USB_DRIVE="
for %%d in (E F G H I J K L M N O P) do (
    if exist "%%d:\smeta-check\infra" (
        set "USB_DRIVE=%%d:"
        goto :found
    )
)

:found
if not defined USB_DRIVE (
    echo [ОШИБКА] Флешка с папкой smeta-check\infra не найдена!
    echo Проверьте подключение флешки и повторите запуск.
    pause
    exit /b 1
)

set "USB_ROOT=%USB_DRIVE%\smeta-check"

:: 2. Проверка, не открыты ли файлы SQLite (наличие .db-wal означает, что сервер еще запущен)
if exist "%LOCAL_ROOT%\backend\*.db-wal" (
    echo [ВНИМАНИЕ] Обнаружены активные файлы .db-wal на диске D:!
    echo Закройте локальный сервер Backend перед копированием, иначе БД может повредиться.
    pause
    exit /b 1
)
if exist "%USB_ROOT%\backend\*.db-wal" (
    echo [ВНИМАНИЕ] Обнаружены активные файлы .db-wal на флешке %USB_DRIVE%!
    echo Закройте сервер Backend на флешке перед копированием, иначе БД может повредиться.
    pause
    exit /b 1
)

:: 3. Меню выбора направления
cls
echo ============================================================
echo  Синхронизация БД и справочников (СметаЭксперт)
echo ============================================================
echo  Локальный ПК : %LOCAL_ROOT%
echo  Флешка       : %USB_ROOT%
echo ============================================================
echo.
echo  [1] С ФЛЕШКИ (%USB_DRIVE%)  --->  на ПК (D:)
echo  [2] С ПК (D:)         --->  на ФЛЕШКУ (%USB_DRIVE%)
echo  [0] Выход
echo.
set /p "CHOICE=Выберите действие (1, 2 или 0): "

if "%CHOICE%"=="1" (
    set "SRC=%USB_ROOT%"
    set "DST=%LOCAL_ROOT%"
    set "DIR_NAME=С ФЛЕШКИ на ПК (D:)"
    goto :sync
)
if "%CHOICE%"=="2" (
    set "SRC=%LOCAL_ROOT%"
    set "DST=%USB_ROOT%"
    set "DIR_NAME=С ПК (D:) на ФЛЕШКУ"
    goto :sync
)
exit /b 0

:sync
echo.
echo ------------------------------------------------------------
echo  Направление: %DIR_NAME%
echo ------------------------------------------------------------

:: Копируем справочники и XSD-схемы (только новые или измененные файлы)
echo [1/3] Синхронизация справочников и XSD (infra/)...
robocopy "%SRC%\infra" "%DST%\infra" /E /XO /R:2 /W:1 /NP /NFL /NDL

:: Копируем базы данных SQLite из backend/ (smeta.db, projects.db)
echo [2/3] Синхронизация баз данных (backend/*.db)...
robocopy "%SRC%\backend" "%DST%\backend" *.db /XO /R:2 /W:1 /NP /NFL /NDL

:: Копируем загруженные файлы смет (uploads/)
echo [3/3] Синхронизация загруженных смет (backend/uploads/)...
robocopy "%SRC%\backend\uploads" "%DST%\backend\uploads" /E /XO /R:2 /W:1 /NP /NFL /NDL

echo.
echo ============================================================
echo  [ГОТОВО] Синхронизация завершена успешно!
echo ============================================================
pause
