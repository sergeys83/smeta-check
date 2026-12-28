@echo off
setlocal enableextensions

set "BACKEND_DIR=%~dp0..\backend"
set "FLASH_ROOT=%~dp0..\.."
set "PYTHON_EXE=%FLASH_ROOT%\Python\python\python.exe"

if not exist "%PYTHON_EXE%" (
    echo [ERROR] Portable Python not found at: %PYTHON_EXE%
    pause
    exit /b 1
)

cd /d "%BACKEND_DIR%"
echo ============================================================
echo  SmetaExpert Backend (LAN Enabled)
echo ============================================================
echo  Local:   http://localhost:8000/docs
echo  Network: http://0.0.0
echo ============================================================

"%PYTHON_EXE%" rename_rules.py
pause
