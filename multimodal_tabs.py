"""The visual and aural tabs of the Streamlit app. Imported by app_streamlit.py."""
import os
from pathlib import Path

import pandas as pd
import streamlit as st

from tdb import ClaudeGenerator, ReplayGenerator
from tdb.briefing import briefing_lines
from tdb.diagram import diagram_svg, svg_to_png
from tdb.meeting import apply_change, find_changes, op_text, turns
from tdb.vision import add_element, build_arms, figure_pages, missing_elements, new_arms, read_figure, render_page
from tdb.voice import EXAMPLES, run_command

EX = Path(__file__).parent / "sample_protocols" / "pilot_example"
VOICES = {"Study lead": "en_US-lessac-medium", "Statistician": "en_US-ryan-medium", "Medical monitor": "en_US-amy-medium", "Data manager": "en_US-joe-medium"}


def model(ss):
    """Claude when a key is set, otherwise None (the app then uses saved example answers only)."""
    return ClaudeGenerator(model=ss.get("model")) if os.environ.get("ANTHROPIC_API_KEY") else None


def _speak(lines, autoplay=True):
    try:
        from tdb.audio import speak

        st.audio(speak(lines, os.environ.get("TDB_VOICE", "en_US-lessac-medium")), format="audio/wav", autoplay=autoplay)
    except Exception as e:  # missing voice or Piper: the text is still shown
        st.caption(f"Speech output is unavailable: {e}")


# ---------------- visual ----------------
def render_visual(study, ss):
    st.markdown("#### Trial design diagram, drawn from TA and TE")
    d = diagram_svg(study.data)
    if not d:
        st.info("TA has no arms yet. Read the protocol's schema figure below to build them.")
    else:
        st.image(d["svg"], width="stretch")
        st.caption(f"{len(study.data['TA'])} TA rows: {d['arms']} arms, {d['epochs']} epochs, {d['elements']} elements. "
                   "Shared elements are merged across arms; R marks randomization (TABRANCH). It redraws after every edit.")
        a, b, _ = st.columns([1, 1, 3])
        a.download_button("Diagram (.svg)", d["svg"], f"{study.data['studyid']}_trial_design.svg")
        b.download_button("Diagram (.png)", svg_to_png(d["svg"], 288), f"{study.data['studyid']}_trial_design.png")

    st.markdown("#### The protocol's own schema figure")
    opts = ["Example schema figure (pilot study)", "Upload an image"] + (["A page of the protocol PDF"] if ss.get("pdf_bytes") else [])
    how = st.radio("Figure", opts, horizontal=True, label_visibility="collapsed")
    png, label = None, ""
    if how.startswith("Example"):
        png, label = (EX / "schema_figure.png").read_bytes(), "example schema figure"
    elif how.startswith("Upload"):
        up = st.file_uploader("Schema figure", type=["png", "jpg", "jpeg"])
        if up:
            png, label = up.getvalue(), up.name
            if up.type != "image/png":
                import pymupdf
                png = pymupdf.Pixmap(up.getvalue()).tobytes("png")
    else:
        hints = figure_pages(ss.pdf_bytes)
        page = st.number_input("Page", 1, value=hints[0] if hints else 1, help="Pages that look like they hold a figure: " + (", ".join(map(str, hints[:10])) or "none found"))
        try:
            png, label = render_page(ss.pdf_bytes, int(page)), f"schema figure, page {int(page)}"
        except ValueError as e:
            st.error(str(e))
    if not png:
        return
    st.image(png, width="stretch")
    gen = model(ss)
    saved = gen is None and how.startswith("Example")
    if st.button("Read the figure with the vision model", type="primary", disabled=gen is None and not saved,
                 help=None if gen or saved else "Set an API key in the sidebar. The example figure has a saved result."):
        try:
            with st.spinner("Claude is reading the figure and comparing it with the datasets…"):
                ss.vision = read_figure(study, png, gen or ReplayGenerator(EX / "schema_figure_vision.json"))
            ss.vision_label, ss.vision_saved = label, saved
        except Exception as e:
            st.error(f"Reading the figure failed: {e}")
    v = ss.get("vision")
    if not v:
        if gen is None and not saved:
            st.caption("Reading an image needs Claude: set an API key in the sidebar. The example figure has a saved result.")
        return
    st.markdown(f"**What the vision model read**{' (saved example result)' if ss.get('vision_saved') else ''}: {v.get('figure', '')}")
    known = {r.get("ETCD") for r in study.data["TE"]}
    st.dataframe(pd.DataFrame([{"Arm in the figure": a.get("arm"), "ARMCD": a.get("armcd") or "not in TA",
                                "Elements, in order": " → ".join(f"{e.get('element')}" + (f" ({e['etcd']})" if e.get("etcd") in known else " (not in TE)")
                                                                for e in a.get("elements") or [])} for a in v["arms"]]), hide_index=True, width="stretch")
    st.markdown("**Differences between the figure and the datasets**")
    for x in v["differences"]:
        (st.error if x.get("severity") == "error" else st.warning)(x.get("text", ""))
    if not v["differences"]:
        st.success("No differences found.")
    arms, miss = new_arms(study, v), [g for g in missing_elements(study, v) if g["arms"]]
    alt = ss.get("vision_label", "schema figure")
    if arms and st.button(f"Build {len(arms)} arm{'s' if len(arms) > 1 else ''} in TA from the figure", type="primary"):
        n = build_arms(study, v, alt)
        ss.flash = f"Built {n} arms from the figure, with their elements in TE. The new rows cite the figure and are marked for review."
        st.rerun()
    for g in miss:
        if st.button(f"Add {g['etcd']} ({g['element']}) to TE and {len(g['arms'])} arms in TA", key="m" + g["etcd"]):
            add_element(study, g | {"testrl": "Last dose of study drug" if g["epoch"] == "FOLLOW-UP" else "",
                                    "teenrl": f"{g['tedur'][1:-1]} {dict(W='weeks', D='days', M='months', Y='years').get(g['tedur'][-1:], '')} after start of Element" if g["tedur"] else ""}, alt)
            ss.flash = f"Added {g['etcd']} from the figure. The diagram now matches it; the new rows are marked for review."
            st.rerun()


# ---------------- meeting ----------------
def render_meeting(study, ss):
    st.markdown("#### A study-team meeting becomes proposed design changes")
    st.caption("Whisper (faster-whisper, on this computer) transcribes the recording, video included. Claude finds each design decision; "
               "its quote is checked against the transcript, and applied rows cite the meeting time stamp.")
    a, b = st.columns(2)
    with a:
        up = st.file_uploader("Meeting recording (audio or video)", type=["wav", "mp3", "m4a", "ogg", "flac", "mp4", "mov", "webm", "mkv"])
        if up and st.button("Transcribe with Whisper", type="primary"):
            from tdb.audio import transcribe

            p = Path(os.environ.get("TEMP", "/tmp")) / ("tdb_upload" + Path(up.name).suffix)
            p.write_bytes(up.getvalue())
            try:
                with st.spinner("Whisper is transcribing… about a tenth of the recording's length on a laptop CPU."):
                    ss.meeting_text = transcribe(p)
                ss.changes = None
            except Exception as e:
                st.error(f"Transcription failed: {e}")
            finally:
                p.unlink(missing_ok=True)
    with b:
        st.write("")
        if st.button("Load the example meeting"):
            ss.meeting_text, ss.changes = (EX / "meeting_transcript.txt").read_text(encoding="utf-8").strip(), None
        if st.button("Play the example meeting (Piper voices)"):
            from tdb.audio import speak_turns

            try:
                t = turns((EX / "meeting_transcript.txt").read_text(encoding="utf-8"))
                st.audio(speak_turns([(VOICES.get(x["who"], "en_US-lessac-medium"), x["text"]) for x in t]), format="audio/wav")
            except Exception as e:
                st.caption(f"Speech output is unavailable: {e}")
    text = st.text_area("Transcript, one line per turn: [mm:ss] Name: words", ss.get("meeting_text", ""), height=200)
    ss.meeting_text = text
    gen = model(ss)
    example = text.strip() == (EX / "meeting_transcript.txt").read_text(encoding="utf-8").strip()
    if st.button("Find design changes", type="primary", disabled=not text.strip() or (gen is None and not example),
                 help=None if gen or example else "Set an API key in the sidebar. The example meeting has a saved result."):
        try:
            with st.spinner("Claude is listening for design decisions…"):
                ss.changes = find_changes(study, text, gen or ReplayGenerator(EX / "meeting_changes.json"))
            ss.changes_saved = gen is None
        except Exception as e:
            st.error(str(e))
    if gen is None and not example and text.strip():
        st.caption("Reading a new transcript needs Claude: set an API key in the sidebar. The example meeting has a saved result.")
    for k, c in enumerate(ss.get("changes") or []):
        with st.container(border=True):
            st.markdown(f"**[{c.get('time')}] {c.get('who', '')}** · “{c.get('quote', '')}”")
            st.caption("Quote found in the transcript." if c.get("found") else "Quote NOT found in the transcript; check before applying.")
            st.markdown(c.get("summary", ""))
            st.markdown("\n".join(f"- `{op_text(o)}`" for o in c.get("ops") or []))
            if c.get("applied"):
                st.success(f"Applied. The rows cite meeting at {c.get('time')}.")
            elif st.button("Apply change", key=f"ap{k}"):
                apply_change(study, c)
                st.rerun()
    if ss.get("changes") and any(not c.get("applied") for c in ss.changes) and st.button("Apply all changes"):
        for c in ss.changes:
            if not c.get("applied"):
                apply_change(study, c)
        st.rerun()


# ---------------- voice and briefing ----------------
def render_voice(study, ss):
    ss.setdefault("voice_state", {})
    st.markdown("#### Spoken review commands")
    st.caption("Say or type a command. Common ones run locally; anything else goes to Claude, which returns one edit. Every change is logged.")
    rec = st.audio_input("Record a command")
    cmd = None
    if rec is not None and rec.file_id != ss.get("last_rec"):
        ss.last_rec = rec.file_id
        from tdb.audio import transcribe_bytes

        try:
            with st.spinner("Whisper is transcribing…"):
                cmd = transcribe_bytes(rec.getvalue(), ".wav")
        except Exception as e:
            st.error(f"Transcription failed: {e}")
    with st.form("cmd", clear_on_submit=True):
        typed = st.text_input("Or type a command", placeholder="next issue")
        if st.form_submit_button("Run"):
            cmd = typed
    cols = st.columns(4)
    for k, e in enumerate(EXAMPLES):
        if cols[k % 4].button(e, key=f"ex{k}"):
            cmd = e
    if cmd:
        try:
            r = run_command(study, cmd, model(ss), ss.voice_state)
        except Exception as e:
            r = {"text": f"The command failed: {e}"}
        ss.voice_reply, ss.speak_reply = (cmd, r), True
        if r.get("briefing"):
            ss.play_briefing = True
        st.rerun()
    if ss.get("voice_reply"):
        cmd, r = ss.voice_reply
        st.markdown(f"Heard: **{cmd}**")
        st.info(r["text"])
        if r.get("show"):
            st.dataframe(pd.DataFrame(study.data[r["show"]]), hide_index=True, width="stretch")
        if ss.pop("speak_reply", False) and not r.get("briefing") and not r.get("stop"):
            _speak([r["text"]])

    st.markdown("#### Spoken briefing")
    lines = briefing_lines(study)
    st.markdown("\n".join(f"{k + 1}. {t}" for k, t in enumerate(lines)))
    if st.button("Play the briefing (Piper)") or ss.pop("play_briefing", False):
        _speak(lines)
