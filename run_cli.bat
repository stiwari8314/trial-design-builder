@echo off
rem Command line: protocol in, datasets out. Every argument is passed to cli.py.
rem Examples:
rem   run_cli.bat C:\protocols\study.pdf --pages 1-20 --format xlsx --out output\study
rem   run_cli.bat C:\protocols\study.txt --format xpt --ct 2024-03-29
rem   run_cli.bat --help
setlocal
cd /d "%~dp0"
call windows\env.bat || exit /b 1
".venv\Scripts\python.exe" cli.py %*
endlocal
