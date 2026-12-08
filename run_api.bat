@echo off
rem Starts the backend API (FastAPI). Interactive docs at http://localhost:8000/docs
rem Optional: run_api.bat 8001   uses another port.
setlocal
cd /d "%~dp0"
call windows\env.bat || exit /b 1
set "PORT=%~1"
if "%PORT%"=="" set "PORT=8000"
echo Starting the Trial Design Builder API on port %PORT%. Press Ctrl+C to stop.
".venv\Scripts\python.exe" -m uvicorn api:app --host 0.0.0.0 --port %PORT%
endlocal
