@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0output\windows\Facto-1.4.0\Facto.exe" (
    start "" "%~dp0output\windows\Facto-1.4.0\Facto.exe"
    exit /b 0
)
if exist "%~dp0output\windows\Facto-1.3.5\Facto.exe" (
    start "" "%~dp0output\windows\Facto-1.3.5\Facto.exe"
    exit /b 0
)
if exist "%~dp0output\windows\Facto-1.3.4\Facto.exe" (
    start "" "%~dp0output\windows\Facto-1.3.4\Facto.exe"
    exit /b 0
)
if exist "%~dp0output\windows\Facto-1.3.3\Facto.exe" (
    start "" "%~dp0output\windows\Facto-1.3.3\Facto.exe"
    exit /b 0
)
if exist "%~dp0output\windows\Facto-1.3.2\Facto.exe" (
    start "" "%~dp0output\windows\Facto-1.3.2\Facto.exe"
    exit /b 0
)
if exist "%~dp0output\windows\Facto-1.3.1\Facto.exe" (
    start "" "%~dp0output\windows\Facto-1.3.1\Facto.exe"
    exit /b 0
)
if exist "%~dp0output\windows\Facto\Facto.exe" (
    start "" "%~dp0output\windows\Facto\Facto.exe"
    exit /b 0
)
if exist "%~dp0.desktop-venv\Scripts\pythonw.exe" (
    start "" "%~dp0.desktop-venv\Scripts\pythonw.exe" "%~dp0desktop.py"
    exit /b 0
)
set "FACTO_PYTHON=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if exist "%FACTO_PYTHON%" (
    "%FACTO_PYTHON%" "%~dp0app.py" --open-browser
) else (
    py -3 "%~dp0app.py" --open-browser
)
if errorlevel 1 pause
