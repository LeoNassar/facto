@echo off
rem Lance Facto sous Windows.
rem 1. Version compilee (output\windows\Facto\Facto.exe) si elle existe.
rem 2. Sinon, application de bureau depuis l'environnement .desktop-venv.
rem 3. Sinon, mode navigateur avec le Python installe sur le PC.
setlocal
cd /d "%~dp0"
if exist "%~dp0output\windows\Facto\Facto.exe" (
    start "" "%~dp0output\windows\Facto\Facto.exe"
    exit /b 0
)
if exist "%~dp0.desktop-venv\Scripts\pythonw.exe" (
    start "" "%~dp0.desktop-venv\Scripts\pythonw.exe" "%~dp0facto\desktop.py"
    exit /b 0
)
py -3 "%~dp0facto\app.py" --open-browser
if errorlevel 1 pause
