@echo off
rem Seasonator starten (Windows). Doppelklick genuegt.
setlocal
cd /d "%~dp0"
title Seasonator

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY goto nopython
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul || goto nopython

if not exist ".venv\Scripts\python.exe" (
  echo Erster Start: Programmbibliotheken werden eingerichtet. Das dauert ein paar Minuten ...
  %PY% -m venv .venv || goto fail
)
fc /b "app\requirements.txt" ".venv\requirements.txt" >nul 2>nul
if errorlevel 1 (
  echo Programmbibliotheken werden installiert ...
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r "app\requirements.txt" || goto fail
  copy /y "app\requirements.txt" ".venv\requirements.txt" >nul
)

set "PYTHONPATH=%~dp0app"
".venv\Scripts\python.exe" -m seasonator.start
if errorlevel 3 goto blocked
if errorlevel 1 goto fail
exit /b 0

:blocked
rem Windows (Smart App Control) hat eine Bibliothek blockiert; die Meldung steht oben
pause
exit /b 1

:nopython
echo.
echo Python 3.11 oder neuer wurde nicht gefunden.
echo Bitte von https://www.python.org/downloads/ installieren und dabei
echo "Add python.exe to PATH" ankreuzen. Danach diese Datei erneut starten.
echo.
pause
exit /b 1

:fail
echo.
echo Beim Start ist ein Fehler aufgetreten (Meldung oben).
echo Internetverbindung pruefen und erneut starten. Hilft das nicht, den Ordner .venv loeschen.
echo.
pause
exit /b 1
