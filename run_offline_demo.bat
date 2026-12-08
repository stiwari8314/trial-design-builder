@echo off
rem Runs two studies end to end without an API key, using saved model answers.
rem Results go to output\nct04342663 and output\orion1 (CSV zip, XPT zip and an Excel workbook each).
setlocal
cd /d "%~dp0"
call windows\env.bat || exit /b 1
set "PYEXE=.venv\Scripts\python.exe"

echo === 1. Fluvoxamine COVID-19 trial (NCT04342663), from the PDF ===
for %%F in (csv xpt) do "%PYEXE%" cli.py sample_protocols\real_NCT04342663_fluvoxamine_covid19.pdf --replay tests\fixtures\nct04342663_answer.json --format %%F --ct 2024-03-29 --out output\nct04342663 >nul
"%PYEXE%" cli.py sample_protocols\real_NCT04342663_fluvoxamine_covid19.pdf --replay tests\fixtures\nct04342663_answer.json --format xlsx --ct 2024-03-29 --out output\nct04342663

echo.
echo === 2. ORION-1 inclisiran trial (MDCO-PCS-15-01), from protocol text ===
for %%F in (csv xpt) do "%PYEXE%" cli.py sample_protocols\orion1\orion1_protocol_amendment3_only.txt --replay sample_protocols\orion1\orion1_answer.json --format %%F --out output\orion1 >nul
"%PYEXE%" cli.py sample_protocols\orion1\orion1_protocol_amendment3_only.txt --replay sample_protocols\orion1\orion1_answer.json --format xlsx --out output\orion1

echo.
echo Done. Open the output folder to see the files.
endlocal
exit /b 0
