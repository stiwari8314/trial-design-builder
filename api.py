"""HTTP API (FastAPI). Run: uvicorn api:app --port 8000, then open http://localhost:8000/docs

A session id ties the calls together: /extract -> /generate -> /issues -> /fix, /action, /review, /edit -> /export.
Sessions live in memory, so they are lost when the server restarts (save with /session/{id}).
"""
import logging
import uuid

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from tdb import ClaudeGenerator, Study, extract_pdf, generate
from tdb.generate import parse_json
from tdb.spec import ORDER
from tdb.versions import DEFAULT_VERSION, list_versions, load_profile

logging.getLogger("pdfminer").setLevel(logging.ERROR)
app = FastAPI(title="Trial Design Builder", version="0.1.0",
              description="Drafts SDTM TS, TA, TE, TV and TI from a protocol PDF, with source traceability and validation.")
SESSIONS: dict[str, dict] = {}


def _get(sid: str) -> dict:
    if sid not in SESSIONS:
        raise HTTPException(404, "Unknown session. Call /extract first.")
    return SESSIONS[sid]


def _study(sid: str) -> Study:
    s = _get(sid)
    if not s.get("study"):
        raise HTTPException(409, "No datasets yet. Call /generate first.")
    return s["study"]


def _issue(st: Study, n: int):
    issues = st.issues()
    if not 0 <= n < len(issues):
        raise HTTPException(404, f"Issue {n} does not exist; there are {len(issues)}.")
    return issues[n]


def _summary(st: Study) -> dict:
    return {"sdtmig": st.version, "ct_version": st.ct_version, "metrics": st.metrics(), "issues": [dict(i.as_dict(), id=k) for k, i in enumerate(st.issues())]}


@app.get("/health")
def health():
    return {"ok": True, "sessions": len(SESSIONS)}


@app.post("/extract")
async def extract(file: UploadFile = File(...), pages: str = Form("")):
    """Upload a protocol PDF; returns a session id and the extracted text."""
    import io

    try:
        p = extract_pdf(io.BytesIO(await file.read()), pages)
    except ValueError as e:
        raise HTTPException(422, str(e))
    p.label = f"{file.filename} · " + (f"pages {pages}" if pages else "all pages")
    sid = uuid.uuid4().hex[:12]
    SESSIONS[sid] = {"protocol": p, "study": None}
    return {"session": sid, "label": p.label, "sections": p.sections, "characters": len(p.text), "text": p.text}


@app.get("/versions")
def versions():
    """SDTMIG versions the export and validation can target."""
    return [{"sdtmig": v, "sdtm": load_profile(v)["sdtm"], "source": load_profile(v)["source"]} for v in list_versions()]


class GenerateIn(BaseModel):
    model: str | None = None
    sdtmig: str = DEFAULT_VERSION
    ct_version: str = ""
    answer_json: str | None = None  # optional: a saved model answer, to skip the model call


@app.post("/generate/{sid}")
def gen(sid: str, body: GenerateIn = GenerateIn()):
    s = _get(sid)
    try:
        data = parse_json(body.answer_json) if body.answer_json else generate(s["protocol"].text, ClaudeGenerator(model=body.model))
    except (RuntimeError, ValueError) as e:
        raise HTTPException(502, str(e))
    try:
        s["study"] = Study(s["protocol"], data, body.sdtmig, body.ct_version)
        s["study"].profile
    except ValueError as e:
        raise HTTPException(422, str(e))
    return _summary(s["study"]) | {"data": data}


@app.post("/version/{sid}")
def set_version(sid: str, sdtmig: str, ct_version: str | None = None):
    """Switch the target SDTMIG version (and optionally the CT package date); returns the new issues."""
    st = _study(sid)
    try:
        st.set_version(sdtmig, ct_version)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return _summary(st) | {"notes": st.version_notes()}


@app.get("/issues/{sid}")
def issues(sid: str):
    return _summary(_study(sid))


@app.get("/data/{sid}")
def data(sid: str):
    return _study(sid).data


@app.post("/fix/{sid}")
def fix(sid: str, issue: int | None = None):
    """Apply one safe fix by issue id, or all of them when no id is given."""
    st = _study(sid)
    if issue is None:
        st.apply_all_fixes()
    else:
        i = _issue(st, issue)
        if not i.fix:
            raise HTTPException(422, "That issue has no automatic fix.")
        st.apply_fix(i)
    return _summary(st)


@app.post("/action/{sid}/{issue}")
def action(sid: str, issue: int, choice: str | None = None):
    st = _study(sid)
    try:
        st.apply_action(_issue(st, issue), choice)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return _summary(st)


@app.post("/review/{sid}")
def review(sid: str, issue: int | None = None, undo: bool = False):
    """Sign off one review item, all of them (no id), or undo a sign-off."""
    st = _study(sid)
    if issue is None:
        st.sign_all()
    else:
        (st.unsign if undo else st.sign)(_issue(st, issue))
    return _summary(st)


class EditIn(BaseModel):
    domain: str
    row: int | None = None  # None adds a row
    changes: dict = {}
    delete: bool = False


@app.post("/edit/{sid}")
def edit(sid: str, body: EditIn):
    st = _study(sid)
    if body.domain not in ORDER:
        raise HTTPException(422, f"domain must be one of {ORDER}")
    if body.row is None:
        st.edit_row(body.domain, st.add_row(body.domain), body.changes)
    elif body.delete:
        st.delete_row(body.domain, body.row)
    else:
        st.edit_row(body.domain, body.row, body.changes)
    return _summary(st)


@app.get("/export/{sid}")
def export(sid: str, fmt: str = "csv", domain: str | None = None):
    st = _study(sid)
    if fmt not in ("csv", "xpt", "xlsx"):
        raise HTTPException(422, "fmt is csv, xpt or xlsx")
    if fmt == "xlsx":
        body, name = st.xlsx_bytes(), "trial_design.xlsx"
    elif domain:
        body = st.xpt_bytes(domain) if fmt == "xpt" else st.csv_bytes(domain)
        name = f"{domain.lower()}.{fmt}"
    else:
        body, name = st.zip_bytes(fmt), f"trial_design_{fmt}.zip"
    return Response(body, media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/session/{sid}")
def save(sid: str):
    return Response(_study(sid).to_json(), media_type="application/json")


# ---------------- visual and aural steps ----------------
def _gen():
    import os

    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(400, "This step needs Claude. Set ANTHROPIC_API_KEY on the server.")
    return ClaudeGenerator()


@app.get("/diagram/{sid}")
def diagram(sid: str, fmt: str = "svg"):
    """The trial design diagram drawn from TA and TE, as SVG or PNG."""
    from tdb.diagram import diagram_svg, svg_to_png

    d = diagram_svg(_study(sid).data)
    if not d:
        raise HTTPException(409, "TA has no arms yet.")
    return Response(svg_to_png(d["svg"]), media_type="image/png") if fmt == "png" else Response(d["svg"], media_type="image/svg+xml")


@app.post("/figure/{sid}")
async def figure(sid: str, file: UploadFile = File(...), page: int = Form(0), build: bool = Form(False)):
    """A schema figure (PNG, or a PDF and a page number) read by Claude vision and compared with the datasets. build=true adds missing arms."""
    from tdb.vision import build_arms, read_figure, render_page

    st, data = _study(sid), await file.read()
    png = render_page(data, page) if page else data
    result = read_figure(st, png, _gen())
    if build:
        result["arms_built"] = build_arms(st, result, f"schema figure{', page ' + str(page) if page else ''}")
    return result | _summary(st)


@app.post("/transcribe")
async def transcribe_file(file: UploadFile = File(...)):
    """Whisper transcript of an audio or video file, one time-stamped line per turn."""
    import os
    import tempfile
    from pathlib import Path

    from tdb.audio import transcribe

    with tempfile.NamedTemporaryFile(suffix=Path(file.filename or "a.wav").suffix, delete=False) as f:
        f.write(await file.read())
    try:
        return {"transcript": transcribe(f.name)}
    finally:
        os.unlink(f.name)


class Transcript(BaseModel):
    transcript: str
    apply: bool = False


@app.post("/meeting/{sid}")
def meeting(sid: str, body: Transcript):
    """Design changes found in a meeting transcript, each quote-checked. apply=true applies those whose quote was found."""
    from tdb.meeting import apply_change, find_changes

    st = _study(sid)
    try:
        changes = find_changes(st, body.transcript, _gen())
    except ValueError as e:
        raise HTTPException(400, str(e))
    if body.apply:
        for c in changes:
            if c["found"]:
                apply_change(st, c)
    return {"changes": changes} | _summary(st)


class Command(BaseModel):
    text: str


@app.post("/command/{sid}")
def command(sid: str, body: Command):
    """Run a spoken or typed review command. Common commands run locally; others go to Claude when a key is set."""
    import os

    from tdb.voice import run_command

    s = _get(sid)
    gen = ClaudeGenerator() if os.environ.get("ANTHROPIC_API_KEY") else None
    return run_command(_study(sid), body.text, gen, s.setdefault("voice", {}))


@app.get("/briefing/{sid}")
def briefing(sid: str, audio: bool = False):
    """The spoken briefing as text, or as a WAV file spoken by Piper (audio=true)."""
    from tdb.briefing import briefing_lines

    lines = briefing_lines(_study(sid))
    if audio:
        from tdb.audio import speak

        return Response(speak(lines), media_type="audio/wav")
    return {"lines": lines}
