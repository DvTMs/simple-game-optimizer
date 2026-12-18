@echo off
setlocal
cd /d "%~dp0"

set "VENV_PY=%~dp0.venv\Scripts\python.exe"
set "VENV_PYW=%~dp0.venv\Scripts\pythonw.exe"
set "SYS_PY=C:\Users\Rias\AppData\Local\Python\pythoncore-3.11-64\python.exe"

if not exist "%VENV_PY%" (
    echo Creating Python virtual environment...
    if exist "%SYS_PY%" (
        "%SYS_PY%" -m venv "%~dp0.venv"
    ) else (
        python -m venv "%~dp0.venv"
    )
    if errorlevel 1 (
        echo Failed to create virtual environment. Ensure Python 3.11+ is installed.
        pause
        exit /b 1
    )
    "%VENV_PY%" -m pip install --upgrade pip
    "%VENV_PY%" -m pip install -r "%~dp0requirements.txt"
)

net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting Administrator privileges for system-level optimizations...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%VENV_PYW%' -ArgumentList '\"%~dp0main.py\"' -WorkingDirectory '%~dp0' -Verb RunAs"
    exit /b 0
)

start "" "%VENV_PYW%" "%~dp0main.py"
exit /b 0
