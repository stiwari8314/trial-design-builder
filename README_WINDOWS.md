# Trial Design Builder on Windows Server

This guide runs the complete Python application on Windows Server 2016, 2019, 2022 or 2025, or on Windows 10 or 11. The application has three parts:

- the **web app** (Streamlit)
- the **backend API** (FastAPI)
- the **command line**

All three use the same engine, in the `tdb` folder. `README.md` describes what the app does. This file covers installing and running it.

## 1. Install Python (once)

1. Download Python 3.12 (64-bit) from https://www.python.org/downloads/windows/. Python 3.10, 3.11 and 3.13 also work.
2. Run the installer. Tick **Add python.exe to PATH**, then click **Install Now**.
3. Open a new Command Prompt and run `python --version` to check the install.

## 2. Set up the app (once)

1. Unzip `trial-design-builder-windows.zip` to a folder with no spaces in the path, for example `C:\apps\trial-design-builder`.
2. Double-click **setup.bat**, or run it from a Command Prompt in that folder.

Setup does the following:
- Creates a private Python environment in `.venv`.
- Installs the packages in `requirements.txt`.
- Downloads the speech models into `models` (four Piper voices and Whisper base.en, about 300 MB).
- Creates a `.env` settings file.

The first run takes about 5 to 10 minutes. The audio steps also need **ffmpeg**: run `winget install ffmpeg` (or download it from ffmpeg.org and add its `bin` folder to PATH), then open a new Command Prompt.

3. To generate datasets with Claude, open `.env` in Notepad and add your Anthropic API key:

   ```
   ANTHROPIC_API_KEY=sk-ant-your-key-here
   ```

   Without a key, everything still runs offline using the saved answers in step 3.

## 3. Check that it works (no key needed)

| Run | What it does | Expected result |
| --- | --- | --- |
| `run_tests.bat` | Runs the automated tests | `35 passed` |
| `run_offline_demo.bat` | Builds the datasets for two real protocols from saved answers | Files in `output\nct04342663` and `output\orion1` |
| `run_multimodal_demo.bat` | Written, visual and aural steps on the example study: diagram, figure reading, a spoken meeting transcribed by Whisper, voice commands, a spoken briefing | Files in `output\multimodal_demo` (diagram, meeting.wav, briefing.wav, Excel) |

Each output folder contains:
- `trial_design.xlsx`: one tab per dataset, plus Traceability, Validation and Metadata tabs.
- `trial_design_csv.zip` and `trial_design_xpt.zip`: CSV files and SAS transport v5 files for submission.
- `session.json`: the session, which you can open in the web app to continue reviewing.

## 4. Run it

| Part | Start it with | Then open |
| --- | --- | --- |
| Web app | `run_app.bat` | http://localhost:8501 |
| Backend API | `run_api.bat` | http://localhost:8000/docs |
| Command line | `run_cli.bat <protocol.pdf or .txt> [options]` | Writes files to `output\` |

Command line examples:

```bat
run_cli.bat C:\protocols\study.pdf --pages 1-25 --format xlsx --out output\study
run_cli.bat C:\protocols\study.txt --format xpt --sdtmig 3.3 --ct 2024-03-29
run_cli.bat C:\protocols\study.pdf --replay answer.json --format xlsx
run_cli.bat --help
```

Options:
- `--pages`: the pages of the PDF to read.
- `--format`: `csv`, `xpt` or `xlsx`.
- `--sdtmig`: the target version, from 3.1.2 to 3.4.
- `--ct`: the Controlled Terminology package date.
- `--fix`: applies the safe automatic fixes.
- `--replay`: uses a saved answer instead of calling Claude.

To use a different port, pass it as the first argument, for example `run_app.bat 8080` or `run_api.bat 9000`.

## 5. Keep it running in the background

Use this so the app runs without anyone logged in and starts again after each reboot. Open **PowerShell as Administrator** in the app folder and run:

```powershell
powershell -ExecutionPolicy Bypass -File windows\install_service.ps1 -OpenFirewall
```

The script does the following:
- Registers two Windows scheduled tasks, `TrialDesignBuilder-App` (port 8501) and `TrialDesignBuilder-API` (port 8000). Both run as SYSTEM at startup.
- Starts both tasks now.
- Writes the logs to `output\logs\app.log` and `output\logs\api.log`.

| Task | Command |
| --- | --- |
| Use other ports | `... install_service.ps1 -AppPort 8080 -ApiPort 9000 -OpenFirewall` |
| Web app only | `... install_service.ps1 -NoApi` |
| See status | `Get-ScheduledTask TrialDesignBuilder*` |
| Stop and remove | `... install_service.ps1 -Remove` |

Other computers on the network can then open `http://SERVER-NAME:8501`.

**Security:** the app has no login of its own. Keep it on your internal network, or put it behind IIS, a reverse proxy or a VPN. Never open the port to the internet. Anyone who can reach the page can use the API key stored in `.env`.

## 6. Offline install (server with no internet)

On a computer that has internet access and the same Python version (3.12 in this example), run:

```bat
mkdir wheels
py -3.12 -m pip download -r requirements.txt -d wheels --only-binary=:all: --platform win_amd64 --python-version 3.12
```

Copy the `wheels` folder into the app folder on the server. Then run:

```bat
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install --no-index --find-links wheels -r requirements.txt
copy .env.example .env
```

Generating datasets with Claude still needs outbound HTTPS access to `api.anthropic.com`. If the server uses a proxy, add it to `.env`:

```
HTTPS_PROXY=http://proxy.yourcompany.com:8080
```

For the speech models, run `python tools\download_models.py` on the internet-connected computer and copy its `models` folder into the app folder on the server.

The offline demos, the tests, Whisper, Piper, validation and export all work without network access.

## 7. Troubleshooting

| Symptom | Fix |
| --- | --- |
| `Python was not found` | Reinstall Python with **Add python.exe to PATH** ticked, then open a new Command Prompt. |
| `The virtual environment is missing` | Run `setup.bat`. |
| `pip install` fails on `pyreadstat` | Use Python 3.10 to 3.13 (64-bit). Prebuilt packages exist only for those versions. |
| The page doesn't open from another computer | Run `install_service.ps1 -OpenFirewall`, or open TCP 8501 in Windows Defender Firewall. |
| `Address already in use` | Another program uses the port. Start with another one, for example `run_app.bat 8502`. |
| `Claude rejected the API key` | Check the `ANTHROPIC_API_KEY` line in `.env`. It must have no quotes or spaces. |
| PowerShell says running scripts is disabled | Start the script with `powershell -ExecutionPolicy Bypass -File ...` as shown above. |

## What is in the folder

```
trial-design-builder\
├── setup.bat                 one-time install
├── run_app.bat               web app (Streamlit)
├── run_api.bat               backend API (FastAPI)
├── run_cli.bat               command line
├── run_offline_demo.bat      two worked examples, no key needed
├── run_tests.bat             automated tests
├── windows\
│   ├── env.bat               loads .env for the run scripts
│   └── install_service.ps1   background tasks, start at boot, firewall
├── app_streamlit.py  api.py  cli.py
├── tdb\                      engine: extract, generate, validate, export
├── sample_protocols\         5 samples, 1 real PDF, and ORION-1 (text + saved answer)
├── tests\                    offline tests
├── tools\                    rebuild SDTMIG profiles from the CDISC Library
├── requirements.txt  .env.example  README.md
```
