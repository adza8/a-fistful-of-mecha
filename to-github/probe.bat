@echo off
setlocal
cd /d "%~dp0"
set "VENV=%LOCALAPPDATA%\MechaArchiver\venv"
if not defined ARCHIVE_ROOT set "ARCHIVE_ROOT=C:\Archive"
set "PYTHONUTF8=1"
"%VENV%\Scripts\python.exe" -m tools.probe %*
echo.
echo Results were also saved to probe_output.txt
pause
