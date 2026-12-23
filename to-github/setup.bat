@echo off
setlocal
cd /d "%~dp0"
rem The virtual environment lives outside OneDrive so thousands of package files aren't synced.
set "VENV=%LOCALAPPDATA%\MechaArchiver\venv"

where py >nul 2>nul
if errorlevel 1 (
  echo Python launcher "py" not found. Install Python first:
  echo     winget install -e --id Python.Python.3.12
  echo then open a NEW terminal and run setup.bat again.
  exit /b 1
)
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"
if errorlevel 1 (
  echo Python 3.11 or newer is needed:  winget install -e --id Python.Python.3.12
  exit /b 1
)

if not exist "%VENV%\Scripts\python.exe" (
  echo Creating virtual environment in %VENV% ...
  py -3 -m venv "%VENV%" || exit /b 1
)
"%VENV%\Scripts\python.exe" -m pip install --upgrade pip
"%VENV%\Scripts\python.exe" -m pip install --upgrade -r requirements.txt || exit /b 1
echo Installing the Chromium build Playwright uses (for Bandai and Tamashii search pages)...
"%VENV%\Scripts\python.exe" -m playwright install chromium || exit /b 1

set MISSING=0
where ffmpeg >nul 2>nul || (echo [!] ffmpeg not found:  winget install -e --id Gyan.FFmpeg & set MISSING=1)
where deno >nul 2>nul || (echo [!] deno not found ^(yt-dlp needs it for YouTube^):  winget install -e --id DenoLand.Deno & set MISSING=1)
if "%MISSING%"=="1" (
  echo Install the missing tools above, then open a NEW terminal so PATH updates.
) else (
  echo All set. Start the app with run.bat
)
