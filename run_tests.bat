@echo off
rem Runs the automated tests offline (no API key needed).
setlocal
cd /d "%~dp0"
call windows\env.bat || exit /b 1
".venv\Scripts\python.exe" -m pytest -q tests
endlocal
