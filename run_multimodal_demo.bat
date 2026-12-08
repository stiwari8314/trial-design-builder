@echo off
rem Runs all three modalities end to end on the example study, offline. Output: output\multimodal_demo
setlocal
cd /d "%~dp0"
call windows\env.bat || exit /b 1
".venv\Scripts\python.exe" multimodal_demo.py %*
endlocal
