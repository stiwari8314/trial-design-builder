"""All three modalities end to end, offline, on the example study. Writes everything to output/multimodal_demo/.

    python multimodal_demo.py            # needs the Piper voices and Whisper model (python tools/download_models.py)
    python multimodal_demo.py --no-audio # skip Piper and Whisper

Written: the protocol text becomes the five datasets (saved Claude answer).
Visual:  the diagram is drawn from TA/TE; the schema figure is read (saved vision result) and the missing follow-up is added.
Aural:   Piper speaks the meeting in four voices, Whisper transcribes it, the decisions are quote-checked and applied;
         voice commands are spoken, transcribed and carried out; Piper speaks the briefing.
"""
import argparse
import sys
from pathlib import Path

from tdb import Protocol, ReplayGenerator, Study, generate
from tdb.briefing import briefing_lines
from tdb.diagram import diagram_svg, svg_to_png
from tdb.meeting import apply_change, find_changes, find_quote, turns
from tdb.vision import add_element, missing_elements, read_figure
from tdb.voice import run_command

EX = Path(__file__).parent / "sample_protocols" / "pilot_example"
VOICES = {"Study lead": "en_US-lessac-medium", "Statistician": "en_US-ryan-medium", "Medical monitor": "en_US-amy-medium", "Data manager": "en_US-joe-medium"}


def say(title):
    print(f"\n=== {title} ===")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-audio", action="store_true")
    ap.add_argument("--out", default="output/multimodal_demo")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    say("1. Written: protocol text to datasets")
    p = Protocol((EX / "pilot_protocol.txt").read_text(encoding="utf-8"), "CDISC pilot example")
    st = Study(p, generate(p.text, ReplayGenerator(EX / "pilot_answer.json")), ct_version="2024-03-29")
    m = st.metrics()
    print(f"{m['rows']} rows, traceability {m['traceability']:.0%}, {m['errors']} errors, {m['fixable']} fixes, {m['review']} to review")
    print(f"Applied {st.apply_all_fixes()} automatic fix(es)")

    say("2. Visual: diagram and schema figure")
    d = diagram_svg(st.data)
    (out / "diagram_text_only.svg").write_text(d["svg"], encoding="utf-8")
    print(f"Diagram from the text: {d['arms']} arms, {d['epochs']} epochs -> diagram_text_only.svg")
    v = read_figure(st, (EX / "schema_figure.png").read_bytes(), ReplayGenerator(EX / "schema_figure_vision.json"))
    print("Figure:", v["figure"])
    for x in v["differences"]:
        print(f"  [{x['severity']}] {x['text']}")
    for g in missing_elements(st, v):
        n = add_element(st, g | {"testrl": "Last dose of study drug", "teenrl": "2 weeks after start of Element"}, "schema figure")
        print(f"Added {g['etcd']} ({g['element']}) from the figure: {n} rows")
    d = diagram_svg(st.data)
    (out / "diagram_with_figure.svg").write_text(d["svg"], encoding="utf-8")
    (out / "diagram_with_figure.png").write_bytes(svg_to_png(d["svg"], 200))
    print(f"Diagram now: {d['arms']} arms, {d['epochs']} epochs -> diagram_with_figure.svg/.png")

    say("3. Aural: meeting recording")
    script = (EX / "meeting_transcript.txt").read_text(encoding="utf-8")
    heard = script
    if not a.no_audio:
        from tdb.audio import speak_turns, transcribe, wav_seconds

        wav = speak_turns([(VOICES.get(t["who"], "en_US-lessac-medium"), t["text"]) for t in turns(script)])
        (out / "meeting.wav").write_bytes(wav)
        print(f"Piper spoke the meeting in 4 voices: {wav_seconds(wav):.0f} s -> meeting.wav")
        heard = transcribe(out / "meeting.wav")
        (out / "meeting_whisper.txt").write_text(heard, encoding="utf-8")
        print("Whisper transcript:\n" + heard)
    changes = find_changes(st, script, ReplayGenerator(EX / "meeting_changes.json"))
    for c in changes:
        kept = find_quote(heard, c["quote"]) is not None
        print(f"  [{c['time']}] {c['summary']}  (quote in script: {c['found']}, in Whisper transcript: {kept})")
        apply_change(st, c)

    say("4. Aural: voice commands and briefing")
    state = {}
    for cmd in ["next issue", "mark AGEMAX reviewed", "set the phase to phase two"]:
        text = cmd
        if not a.no_audio:
            from tdb.audio import speak, transcribe_bytes

            text = transcribe_bytes(speak(cmd, "en_US-ryan-medium"))
        print(f"  said '{cmd}' | heard '{text}' | {run_command(st, text, None, state)['text']}")
    lines = briefing_lines(st)
    (out / "briefing.txt").write_text("\n".join(lines), encoding="utf-8")
    if not a.no_audio:
        from tdb.audio import speak

        (out / "briefing.wav").write_bytes(speak(lines))
    print("\n".join("  " + l for l in lines))

    m = st.metrics()
    (out / "trial_design.xlsx").write_bytes(st.xlsx_bytes())
    (out / "session.json").write_text(st.to_json(), encoding="utf-8")
    print(f"\n{m['rows']} rows: {m['traced']} quote the protocol, {m['other_source']} cite the figure or the meeting; "
          f"{m['errors']} errors, {m['review']} to review.\nWrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
