@echo off
rem Makes the two virtual environments the app needs. Piper has its own because it runs as a separate program.
cd /d "%~dp0"
py -3 --version >nul 2>&1 || (echo Install Python 3.12 or later from python.org, then run this again. & pause & exit /b 1)
if not exist .venv py -3 -m venv .venv || exit /b 1
.venv\Scripts\python.exe -m pip install -q -e ".[dev]" || exit /b 1
if not exist .venv-piper py -3 -m venv .venv-piper || exit /b 1
.venv-piper\Scripts\python.exe -m pip install -q -r workers\piper_worker\requirements.txt || exit /b 1
where ffmpeg >nul 2>&1 || echo ffmpeg is missing. Install it with:  winget install Gyan.FFmpeg
echo Ready. Start the app with run.bat
