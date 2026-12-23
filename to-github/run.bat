@echo off
setlocal
cd /d "%~dp0"
set "VENV=%LOCALAPPDATA%\MechaArchiver\venv"
if not defined ARCHIVE_ROOT set "ARCHIVE_ROOT=C:\Archive"
set "PORT=8765"
set "OPEN_BROWSER=1"
set "PYTHONUTF8=1"
if not exist "%VENV%\Scripts\python.exe" (
  echo First run: installing dependencies...
  call "%~dp0setup.bat" || (pause & exit /b 1)
)
echo A Fistful of Mecha on http://127.0.0.1:%PORT%/   (archive: %ARCHIVE_ROOT%)
echo Close this window or press Ctrl+C to stop.
"%VENV%\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port %PORT%
pause
