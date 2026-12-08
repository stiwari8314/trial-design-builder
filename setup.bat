@echo off
rem One-time setup: creates a Python virtual environment in .venv and installs the packages.
setlocal
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python was not found. Install Python 3.10 to 3.13 from https://www.python.org/downloads/windows/
  echo and tick "Add python.exe to PATH" during the install. Then run setup.bat again.
  exit /b 1
)

%PY% -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,13) else 1)"
if errorlevel 1 (
  %PY% --version
  echo This app needs Python 3.10, 3.11, 3.12 or 3.13.
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating virtual environment in .venv ...
  %PY% -m venv .venv || exit /b 1
)

echo Installing packages. This takes a few minutes the first time ...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo Package install failed. If the server has no internet access, see README_WINDOWS.md, section "Offline install".
  exit /b 1
)

echo Downloading the speech models (Piper voices and Whisper base.en, about 300 MB) ...
".venv\Scripts\python.exe" tools\download_models.py
if errorlevel 1 echo The speech models could not be downloaded. The written and visual steps still work; run tools\download_models.py later.
where ffmpeg >nul 2>nul || echo ffmpeg was not found. Install it for the audio steps:  winget install ffmpeg

if not exist ".env" copy ".env.example" ".env" >nul
if not exist "output" mkdir "output"

echo.
echo Setup complete.
echo  - To generate datasets with Claude, open .env in Notepad and put your key after ANTHROPIC_API_KEY=
echo  - Check the install offline:   run_tests.bat   and   run_offline_demo.bat
echo  - Start the web app:           run_app.bat     (http://localhost:8501)
echo  - Start the backend API:       run_api.bat     (http://localhost:8000/docs)
endlocal
