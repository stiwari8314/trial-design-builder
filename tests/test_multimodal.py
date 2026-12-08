"""Tests for the visual and aural steps. They run offline with saved model answers; the Whisper and Piper test runs only when the models are installed."""
import json
import os
from pathlib import Path

import pytest

from tdb import Protocol, ReplayGenerator, Study, generate
from tdb.briefing import briefing_lines
from tdb.diagram import diagram_svg, iso_days, svg_to_png
from tdb.meeting import apply_change, find_changes, find_quote, turns
from tdb.vision import add_element, build_arms, missing_elements, read_figure, render_page
from tdb.voice import run_command, spoken_value

EX = Path(__file__).resolve().parent.parent / "sample_protocols" / "pilot_example"
FIX = Path(__file__).resolve().parent / "fixtures"


def pilot():
    p = Protocol((EX / "pilot_protocol.txt").read_text(encoding="utf-8"), "pilot")
    return Study(p, generate(p.text, ReplayGenerator(EX / "pilot_answer.json")))


def test_diagram_has_every_arm_and_epoch():
    s = pilot()
    d = diagram_svg(s.data)
    assert (d["arms"], d["epochs"]) == (3, 2)
    assert "Xanomeline High Dose" in d["svg"] and ">R</text>" in d["svg"]
    assert svg_to_png(d["svg"])[:4] == b"\x89PNG"
    assert diagram_svg({"TA": [], "TE": []}) is None
    assert iso_days("P2W") == 14 and iso_days("") is None


def test_vision_finds_missing_follow_up_and_adds_it_to_every_arm():
    s = pilot()
    v = read_figure(s, (EX / "schema_figure.png").read_bytes(), ReplayGenerator(EX / "schema_figure_vision.json"))
    assert any(x["severity"] == "error" for x in v["differences"])
    miss = missing_elements(s, v)
    assert [g["etcd"] for g in miss] == ["FU"] and len(miss[0]["arms"]) == 3
    add_element(s, miss[0] | {"testrl": "Last dose of study drug"}, "schema figure")
    for arm in ("Pbo", "Xan_Lo", "Xan_Hi"):
        rows = sorted((r for r in s.data["TA"] if r["ARMCD"] == arm), key=lambda r: r["TAETORD"])
        assert rows[-1]["ETCD"] == "FU" and rows[-1]["alt"] == "schema figure"
        assert [r["TAETORD"] for r in rows] == list(range(1, len(rows) + 1))
    assert diagram_svg(s.data)["epochs"] == 3
    # rows from the figure are review items, not errors
    assert not [i for i in s.issues() if i.level == "error"]
    assert any("schema figure" in i.message for i in s.issues() if i.level == "review")


def test_vision_builds_arms_when_ta_is_empty():
    s = pilot()
    s.data["TA"], s.data["TE"] = [], []
    v = json.loads((EX / "schema_figure_vision.json").read_text())
    for a in v["arms"]:
        a["armcd"] = ""
        for e in a["elements"]:
            e["etcd"] = ""
    assert build_arms(s, v, "figure") == 3
    assert len({r["ARMCD"] for r in s.data["TA"]}) == 3
    assert {r["ETCD"] for r in s.data["TA"]} <= {r["ETCD"] for r in s.data["TE"]}
    assert diagram_svg(s.data)["arms"] == 3


def test_render_pdf_page():
    pdf = next(FIX.glob("*.pdf"))
    assert render_page(str(pdf), 1)[:4] == b"\x89PNG"
    with pytest.raises(ValueError):
        render_page(str(pdf), 9999)


def test_meeting_changes_are_quote_checked_and_cite_the_time():
    s = pilot()
    text = (EX / "meeting_transcript.txt").read_text()
    assert len(turns(text)) == 7
    ch = find_changes(s, text, ReplayGenerator(EX / "meeting_changes.json"))
    assert len(ch) == 4 and all(c["found"] for c in ch)
    assert find_quote(text, "the maximum age is now 99 years") is None  # an invented quote is caught
    for c in ch:
        apply_change(s, c)
    ts = {r["TSPARMCD"]: r for r in s.data["TS"]}
    assert ts["AGEMAX"]["TSVAL"] == "P85Y" and ts["AGEMAX"]["alt"] == "meeting at 00:33"
    assert ts["LENGTH"]["TSVAL"] == "P28W"
    assert s.data["TV"][-1]["VISIT"] == "WEEK 28" and [r["VISITNUM"] for r in s.data["TV"]] == list(range(1, len(s.data["TV"]) + 1))
    assert sum(r["ETCD"] == "FU" for r in s.data["TA"]) == 3
    assert any(e["action"].startswith("From meeting at 00:33") for e in s.log)


def test_invented_meeting_quote_is_flagged():
    s = pilot()
    fake = {"changes": [{"time": "00:20", "quote": "we will enroll 500 subjects", "summary": "", "ops": []}]}
    ch = find_changes(s, (EX / "meeting_transcript.txt").read_text(), lambda p, images=None: json.dumps(fake))
    assert ch[0]["found"] is False


def test_voice_commands_run_locally():
    s, state = pilot(), {}
    assert run_command(s, "next issue", None, state)["text"].startswith("Issue 1 of")
    assert "Applied 1 fix" in run_command(s, "apply all fixes", None, state)["text"]
    assert run_command(s, "Set the phase to phase three.", None, state)["text"] == "Set TPHASE to PHASE III TRIAL."
    assert run_command(s, "set maximum age to 85", None, state)["how"] == "local"
    assert run_command(s, "show TE", None, state)["show"] == "TE"
    assert run_command(s, "what's the weather", None, state)["how"] == "none"
    assert spoken_value("AGEMAX", "no upper limit") == {"TSVAL": "", "TSVALNF": "PINF"}
    assert spoken_value("TBLIND", "single blind") == {"TSVAL": "SINGLE BLIND"}


def test_voice_falls_back_to_the_model():
    s = pilot()
    i = next(k for k, r in enumerate(s.data["TS"]) if r["TSPARMCD"] == "TBLIND")
    gen = lambda p, images=None: json.dumps({"action": "set", "d": "TS", "row": i, "field": "TSVAL", "value": "SINGLE BLIND", "say": "Done."})
    assert run_command(s, "the trial is single blind", gen)["how"] == "model"
    assert s.data["TS"][i]["TSVAL"] == "SINGLE BLIND" and s.log[-1]["action"] == "Voice command"


def test_briefing_mentions_arms_and_open_items():
    lines = briefing_lines(pilot())
    assert lines[0].startswith("Study CDISCPILOT01")
    assert any(l.startswith("Xanomeline High Dose:") for l in lines)
    assert any("open item" in l for l in lines)


MODELS = Path(os.environ.get("TDB_MODELS", Path(__file__).resolve().parent.parent / "models"))


@pytest.mark.skipif(not (MODELS / "en_US-lessac-medium.onnx").exists(), reason="Piper voice not installed (run setup)")
def test_piper_then_whisper_round_trip():
    from tdb.audio import speak, transcribe, wav_seconds

    wav = speak("The maximum age is now eighty five years.")
    assert wav_seconds(wav) > 1
    p = Path(os.environ.get("TEMP", "/tmp")) / "tdb_rt.wav"
    p.write_bytes(wav)
    try:
        text = transcribe(p).lower()
    finally:
        p.unlink(missing_ok=True)
    assert "maximum age" in text and ("85" in text or "eighty" in text)


def test_api_multimodal_endpoints():
    from fastapi.testclient import TestClient

    import api

    c = TestClient(api.app)
    pdf = FIX / "nct04342663_protocol.pdf"
    sid = c.post("/extract", files={"file": ("p.pdf", pdf.read_bytes(), "application/pdf")}).json()["session"]
    assert c.post(f"/generate/{sid}", json={"answer_json": (FIX / "nct04342663_answer.json").read_text()}).status_code == 200
    r = c.get(f"/diagram/{sid}")
    assert r.status_code == 200 and r.text.startswith("<svg")
    assert c.get(f"/diagram/{sid}?fmt=png").content[:4] == b"\x89PNG"
    assert c.post(f"/command/{sid}", json={"text": "next issue"}).json()["text"].startswith("Issue 1")
    assert c.get(f"/briefing/{sid}").json()["lines"][0].startswith("Study")
