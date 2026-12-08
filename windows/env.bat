@echo off
rem Shared by the run_*.bat scripts: checks setup was run and loads the settings in .env.
if not exist ".venv\Scripts\python.exe" (
  echo The virtual environment is missing. Run setup.bat first.
  exit /b 1
)
if exist ".env" (
  for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do if not "%%B"=="" set "%%A=%%B"
)
set "PYTHONUTF8=1"
if not exist "output" mkdir "output"
exit /b 0
