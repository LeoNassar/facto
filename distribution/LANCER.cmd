@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0runtime\python.exe" (
    "%~dp0runtime\python.exe" -X utf8 "%~dp0demarrer.py" %*
    goto fin
)
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -X utf8 "%~dp0demarrer.py" %*
    goto fin
)
where python >nul 2>nul
if not errorlevel 1 (
    python -X utf8 "%~dp0demarrer.py" %*
    goto fin
)
echo Python 3.10 ou plus recent est necessaire pour cette version source.
echo La version Windows autonome contient deja Python dans le dossier runtime.
pause
exit /b 1
:fin
if errorlevel 1 pause
