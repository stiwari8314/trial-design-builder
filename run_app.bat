@echo off
rem Starts the web app (Streamlit). Open http://localhost:8501, or http://SERVER-NAME:8501 from another computer.
rem Optional: run_app.bat 8502   uses another port.
setlocal
cd /d "%~dp0"
call windows\env.bat || exit /b 1
set "PORT=%~1"
if "%PORT%"=="" set "PORT=8501"
echo Starting the Trial Design Builder web app on port %PORT%. Press Ctrl+C to stop.
".venv\Scripts\python.exe" -m streamlit run app_streamlit.py --server.address 0.0.0.0 --server.port %PORT% --server.headless true
endlocal
