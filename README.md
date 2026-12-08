# Multimodal AI Trial Design Builder

Drafts the SDTM Trial Design datasets **TS, TA, TE, TV and TI** from a clinical trial protocol, using three modalities:

- **Written:** Claude reads the protocol text and returns every row with an exact quote from the protocol.
- **Visual:** the app draws a trial design diagram from TA and TE, and Claude vision reads the protocol's own schema figure, compares the two and builds what the text missed.
- **Aural:** Whisper (faster-whisper, on the CPU) transcribes study-team meetings and spoken review commands; Claude turns meeting decisions into time-stamped changes; Piper reads a spoken briefing aloud.

Every value cites its source (a protocol quote, a figure, or a meeting time stamp). The app checks that each source is real, checks every dataset against CDISC Controlled Terminology and structural rules, and a reviewer signs everything off before export to CSV, SAS XPT or Excel.

CSC578 Generative AI Project, Sachin Tiwari.

**Live app:** https://trial-design-builder-sachin.streamlit.app/ (runs the example study offline with saved answers; no login or API key needed)

## Quick start

```bash
pip install -r requirements.txt
python tools/download_models.py        # Piper voices and Whisper base.en, about 300 MB, once
python multimodal_demo.py              # all three modalities end to end, offline
streamlit run app_streamlit.py         # web app: pick "Sample protocol", then the example study
pytest -q                              # 35 tests, offline
python evaluation/evaluate.py          # evaluation tables and charts in evaluation/results/
```

ffmpeg must be on the PATH for the audio steps (Windows: `winget install ffmpeg`). Set `ANTHROPIC_API_KEY` for live model calls; without it, the samples use saved model answers. On Windows Server, see `README_WINDOWS.md`.

## Run it online (Streamlit Community Cloud)

The web app can be deployed for free from a GitHub repository:

1. Sign in at https://share.streamlit.io with GitHub and click **Create app**.
2. Pick this repository, branch `main`, and main file `app_streamlit.py`. Under **Advanced settings**, choose Python 3.12.
3. Click **Deploy**. `requirements.txt` installs the Python packages and `packages.txt` installs ffmpeg. The Whisper model and Piper voices download on first use.

With no API key, the app uses the saved answers, so a visitor can run the whole example study: pick **Sample protocol**, choose the example study and click **Generate datasets**. To try new protocols, add `ANTHROPIC_API_KEY = "..."` under the app's **Settings → Secrets**.

## Visual and aural steps

| Step | What happens | Code |
| --- | --- | --- |
| Diagram | Draws arms × epochs × elements from TA and TE as SVG (PNG via PyMuPDF). Shared elements merge across arms; R marks randomization. | `tdb/diagram.py` |
| Figure reading | Renders a protocol page with PyMuPDF (pages with a figure are suggested). Claude vision gets the figure and the generated diagram, lists each arm's elements and the differences, and the app can build missing arms or add a missing element to every arm. New rows cite the figure. | `tdb/vision.py` |
| Meeting | ffmpeg decodes any audio or video; Whisper transcribes it into `[mm:ss]` lines. Claude finds the design decisions; each quote is checked against the transcript; applied rows cite `meeting at mm:ss`. | `tdb/audio.py`, `tdb/meeting.py` |
| Voice commands | Recorded in the browser and transcribed by Whisper. Common commands ("next issue", "apply all fixes", "mark AGEMAX reviewed", "set maximum age to 85") run locally; others go to Claude, which returns one edit. | `tdb/voice.py` |
| Briefing | A short summary of the design and open issues, spoken by Piper. | `tdb/briefing.py`, `tdb/audio.py` |

API endpoints: `GET /diagram/{id}?fmt=svg|png`, `POST /figure/{id}` (image, or PDF plus `page`; `build=true` adds missing arms), `POST /transcribe`, `POST /meeting/{id}`, `POST /command/{id}`, `GET /briefing/{id}?audio=true`.

## How it works

| Step | What happens | Code |
| --- | --- | --- |
| 1. Extract | Reads the PDF with pdfplumber. Finds headings (numbered or Title Case), list items (including bullets drawn as graphics), and tables. Removes running headers, footers and page numbers. Records the page and section of each line. | `tdb/protocol.py` |
| 2. Populate | Sends the protocol text to Claude with SDTMIG rules. Claude returns the five datasets as JSON, and each row includes `src`, an exact quote from the protocol. | `tdb/generate.py` |
| 3. Ground | Checks every quote against the protocol text. A quote that isn't there means the value may be invented, and is reported as an error. Coded values are compared with Controlled Terminology. | `tdb/protocol.py`, `tdb/validate.py` |
| 4. Validate | Runs the CT, ISO 8601 duration, required TS parameter, cross-domain (TA/TE, NARMS), ordering and code-length checks. Every issue has a solution and, where possible, a quick action. | `tdb/validate.py` |
| 5. Review and export | Lets you apply fixes, edit rows, sign off review items, and export CSV or SAS XPT v5, plus traceability and change-log files. | `tdb/study.py` |

### Issue levels

- **Error**: must be fixed before export. Examples are an invented source, a value not in CT, or an element missing from TE.
- **Fix**: has a safe automatic correction, such as `DOUBLE-BLIND` → `DOUBLE BLIND` or `26 weeks` → `P26W`.
- **Review**: needs a person to check it, such as a null flavor or a missing parameter. Sign it off with *Mark reviewed*.

### Quick actions

| Action | What it does |
| --- | --- |
| Use suggested source | Replaces the quote with the closest protocol sentence. |
| Choose a CT value | Sets the value you pick from the codelist. |
| Add parameter / Add element to TE | Adds the missing row. |
| Set NARMS | Sets NARMS to the number of arms in TA. |
| Renumber arm | Renumbers TAETORD 1, 2, 3 within the arm. |
| Sort visits | Orders visits by study day and renumbers VISITNUM. |
| Delete row | Removes the row. |

Every change is written to the change log.

## SDTMIG versions

The app builds the datasets once, in an internal model that holds every variable it knows. A **version profile** then decides what gets exported and which version-specific checks run. That means the same study can be exported for SDTMIG 3.1.2, 3.1.3, 3.2, 3.3 or 3.4 without calling Claude again.

| Version | SDTM | Main differences for TS, TA, TE, TV and TI |
| --- | --- | --- |
| 3.1.2 | 1.2 | TS has no null flavor or reference-terminology variables, so TSVAL is required. A parameter with only a null flavor becomes an error. |
| 3.1.3 | 1.3 | TS adds TSVALNF, TSVALCD, TSVCDREF and TSVCDVER. TSVAL becomes Expected. |
| 3.2 | 1.4 | Same trial design variables. The new trial design domains TD and TM are not generated yet. |
| 3.3 | 1.7 | Same as 3.2 for these five domains. |
| 3.4 (default) | 2.0 | Same as 3.2 for these five domains. |

What a profile changes:

- **Exported columns.** Required and Expected variables are always exported, even when empty. Permissible variables are exported only when some row has a value. Values the version can't hold are left out, and each one is listed in `version_notes.txt`.
- **Checks.** An empty Required variable is an error. An empty TSVALCD on coded values (3.1.3 and later) is a review item, and so is a missing CT package date.
- **TS rows added automatically.** SDTMVER and SDTIGVER record the target version. TSVCDREF is set to `CDISC CT` for coded values and `ISO 8601` for durations, and TSVCDVER is set to the CT package date.
- **Labels and types** in the XPT files, plus `dataset_metadata.csv` (variable, label, type, length and core), which is a starting point for define.xml.

How to choose a version:

- **App:** the sidebar's **3. SDTMIG version** section. Switching versions re-runs validation and is logged.
- **API:** `POST /version/{id}?sdtmig=3.3&ct_version=2024-03-29`, or `sdtmig` in the `/generate` body. `GET /versions` lists the available versions.
- **CLI:** `--sdtmig 3.3 --ct 2024-03-29`.

**The built-in profiles (`tdb/profiles/*.json`) were written from the published IGs and must be checked before you rely on them.** To replace them with CDISC's official, machine-readable metadata, run:

```bash
export CDISC_API_KEY=...                 # free account at library.cdisc.org
python tools/build_profiles.py 3-2 3-3 3-4
```

To add another version, add a JSON file to `tdb/profiles/` with the same shape, or use `build_profiles.py` with that version.

## Project layout

```
trial-design-builder/
├── app_streamlit.py        # web UI (the main way to use it)
├── api.py                  # FastAPI backend, docs at /docs
├── cli.py                  # command line: PDF in, zip of datasets out
├── tdb/
│   ├── protocol.py         # PDF extraction, source lookup, source suggestions
│   ├── generate.py         # prompt, Claude call, JSON parsing, offline replay
│   ├── validate.py         # checks, solutions, quick actions
│   ├── study.py            # state, fixes, review sign-off, change log, CSV/XPT/zip export, save/load
│   ├── spec.py             # dataset specs, CT subset, ISO 8601 helpers
│   ├── versions.py         # SDTMIG version profiles: export columns, core checks, SDTMVER/SDTIGVER
│   ├── diagram.py          # trial design diagram (SVG/PNG) from TA and TE
│   ├── vision.py           # page rendering, Claude vision prompt, build arms / add elements
│   ├── audio.py            # ffmpeg decoding, Whisper transcription, Piper speech
│   ├── meeting.py          # transcript -> quote-checked, time-stamped changes
│   ├── voice.py            # spoken review commands (local parser + Claude fallback)
│   ├── briefing.py         # spoken briefing text
│   └── profiles/           # sdtmig_3_1_2.json … sdtmig_3_4.json
├── multimodal_tabs.py      # the visual and aural tabs of the web app
├── multimodal_demo.py      # offline end-to-end demo of all three modalities
├── evaluation/evaluate.py  # offline evaluation; results in evaluation/results/
├── tools/
│   ├── download_models.py       # Piper voices and Whisper model into ./models
│   ├── build_profiles.py        # rebuild profiles from the CDISC Library API
│   └── make_builtin_profiles.py # regenerate the built-in profiles
├── sample_protocols/       # example study (text, figure, meeting), ORION-1, NCT04342663, 5 fictional PDFs
├── tests/                  # 35 tests, run offline with saved answers
├── requirements.txt
└── .env.example
```

## Setup (once)

You need Python 3.10 or newer.

```bash
cd trial-design-builder-app
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

To generate datasets, you need an Anthropic API key from console.anthropic.com:

```bash
export ANTHROPIC_API_KEY=sk-ant-...          # Windows PowerShell: $env:ANTHROPIC_API_KEY="sk-ant-..."
```

Instead, you can paste the key in the app's sidebar. Without a key, you can still run everything offline using the saved answer described in step 4 of the next section.

## Run the web app (Streamlit)

```bash
streamlit run app_streamlit.py
```

Open http://localhost:8501, then follow these steps:

1. **Choose a protocol.** In **1. Protocol**, either upload a PDF or pick a sample. For a long protocol, enter the pages to read, such as `1-15`.
2. **Read it.** Press **Read protocol** and check the extracted text and the sections that were found.
3. **Generate.** Press **Generate datasets**. Claude needs about 1 to 2 minutes for a 10-page protocol.
4. **Or work offline.** Upload `tests/fixtures/nct04342663_answer.json` under *Or use a saved answer*, and use the sample `real_NCT04342663_fluvoxamine_covid19.pdf`.
5. **Review the datasets.** The **Datasets** tab shows one table per domain with a status column, and you can edit any cell.
6. **Resolve issues.** The **Validation** tab shows each issue with its solution and buttons. **Apply all fixes** and **Mark all reviewed** handle issues in bulk.
7. **Check sources.** The **Protocol** tab lets you search for a quote and highlights where it appears.
8. **Export.** The **Export** tab downloads CSV or XPT, one domain at a time or as a zip with `traceability.csv`, `validation_report.csv` and `change_log.csv`. You can also save the session to continue later.

## Run the backend API (FastAPI)

```bash
uvicorn api:app --reload --port 8000
```

Interactive docs are at http://localhost:8000/docs. A typical flow:

```bash
# 1. upload the protocol -> returns a session id
curl -F file=@sample_protocols/real_NCT04342663_fluvoxamine_covid19.pdf http://localhost:8000/extract
# 2. generate with Claude (or pass {"answer_json": "..."} to skip the model)
curl -X POST http://localhost:8000/generate/<session> -H 'Content-Type: application/json' -d '{}'
# 3. look at the issues, fix, review
curl http://localhost:8000/issues/<session>
curl -X POST "http://localhost:8000/fix/<session>"                 # all safe fixes
curl -X POST "http://localhost:8000/action/<session>/3?choice=PHASE%20II%20TRIAL"
curl -X POST "http://localhost:8000/review/<session>?issue=1"
# 4. export
curl -o trial_design.zip "http://localhost:8000/export/<session>?fmt=xpt"
```

| Endpoint | Purpose |
| --- | --- |
| `POST /extract` | Upload a PDF (optional `pages`). Returns the session id and text. |
| `POST /generate/{id}` | Runs Claude, or accepts a saved `answer_json`. |
| `GET /issues/{id}` | Returns metrics and issues, each with a solution and an `id`. |
| `GET /data/{id}` | Returns the current datasets. |
| `POST /fix/{id}?issue=n` | Applies one safe fix, or all of them when no `issue` is given. |
| `POST /action/{id}/{n}?choice=` | Runs an issue's quick action. |
| `POST /review/{id}?issue=n&undo=` | Signs off one review item, or all of them when no `issue` is given. |
| `POST /edit/{id}` | `{"domain","row","changes"}` edits a row. Leave out `row` to add one, or send `"delete": true` to remove one. |
| `GET /export/{id}?fmt=csv\|xpt&domain=` | Returns one dataset, or a zip of all of them. |
| `GET /versions` | Lists the SDTMIG versions available. |
| `POST /version/{id}?sdtmig=&ct_version=` | Switches the target version and returns the new issues. |
| `GET /session/{id}` | Saves the session as JSON. |

## Run from the command line

```bash
python cli.py sample_protocols/sample_03_hypertension_phase3_active_control.pdf --out output/
python cli.py protocol.pdf --pages 1-20 --format xpt --fix
python cli.py sample_protocols/real_NCT04342663_fluvoxamine_covid19.pdf \
       --replay tests/fixtures/nct04342663_answer.json --out output/      # offline
```

The command prints the metrics and every issue with its solution. It writes `output/trial_design_<fmt>.zip` and `output/session.json`, and you can open the session in the Streamlit app. It exits with code 1 if errors remain.

## Run the tests

```bash
pytest -q
```

The tests need no API key, because a saved model answer for the real protocol stands in for Claude. They cover:

- Extraction of the real protocol and all 5 samples, including the table in sample 04.
- Source matching and invented-source detection.
- Every quick action.
- Review sign-off.
- XPT readback with pandas.
- Saving and reopening a session.
- Version profiles: 3.1.2 null-flavor errors, which columns each core status keeps, SDTMVER and SDTIGVER rows, and an unknown version.

## Evaluation metrics (shown in the app and the CLI)

- **Traceability**: the share of values whose source quote exists in the protocol.
- **Terminology compliance**: the share of coded values that are in Controlled Terminology.
- **Completeness**: how many of the 16 required TS parameters are present.
- **Open items**: errors, fixable items and review items that are still open.

## Notes and limits

- The CT list in `tdb/spec.py` is a small subset. For production use, load the full CDISC CT release from NCI EVS.
- Scanned PDFs have no text layer and need OCR first.
- Very long protocols are cut at 120,000 characters, so pick the relevant pages instead.
- Generated datasets are drafts and must be reviewed by an SDTM programmer before submission.
- Sample protocols `sample_00` to `sample_04` are fictional. `real_NCT04342663_fluvoxamine_covid19.pdf` is the public protocol posted on ClinicalTrials.gov for the STOP COVID trial.
