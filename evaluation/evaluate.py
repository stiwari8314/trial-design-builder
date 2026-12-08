"""Offline evaluation of the Trial Design Builder. Writes CSV tables and PNG charts to evaluation/results/.

    python evaluation/evaluate.py                 # everything (Whisper base.en)
    python evaluation/evaluate.py --whisper base.en small.en
    python evaluation/evaluate.py --skip-audio    # no Whisper/Piper

What it measures, with no API key needed:
  1. Written: validation metrics for each protocol with a saved model answer.
  2. Hallucination checks: corrupted copies of real rows (invented, altered or paraphrased quotes, wrong values) and
     how many the checks catch; also false alarms on the untouched rows.
  3. Visual: TA structure with the text only and after the schema-figure step, against the figure.
  4. Aural: Piper speaks scripted meetings and commands in four voices (also with background noise); Whisper transcribes
     them. Word error rate, decision quotes that survive transcription, and voice commands carried out correctly.
Steps that need a live model (new figures, new transcripts) are not scored here; see the write-up.
"""
from __future__ import annotations

import argparse
import copy
import io
import json
import os
import random
import re
import sys
import time
import wave
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tdb import Protocol, ReplayGenerator, Study, extract_pdf, generate  # noqa: E402
from tdb.diagram import diagram_svg  # noqa: E402
from tdb.meeting import find_quote, turns  # noqa: E402
from tdb.protocol import norm  # noqa: E402
from tdb.spec import ORDER  # noqa: E402
from tdb.vision import add_element, missing_elements, read_figure  # noqa: E402
from tdb.voice import local_command  # noqa: E402

OUT = Path(os.environ.get("TDB_EVAL_OUT", ROOT / "evaluation" / "results"))
SP = ROOT / "sample_protocols"
EX = SP / "pilot_example"
FIX = ROOT / "tests" / "fixtures"
random.seed(578)


def studies():
    yield "CDISC pilot (example)", Protocol((EX / "pilot_protocol.txt").read_text(encoding="utf-8"), "pilot"), EX / "pilot_answer.json"
    yield "NCT04342663 (real PDF)", extract_pdf(FIX / "nct04342663_protocol.pdf"), FIX / "nct04342663_answer.json"
    yield "ORION-1 (real, Amendment 3)", Protocol((SP / "orion1" / "orion1_protocol_amendment3_only.txt").read_text(encoding="utf-8"), "orion"), SP / "orion1" / "orion1_answer.json"


# ---------------- 1. written ----------------
def written():
    rows = []
    for name, p, ans in studies():
        t0 = time.time()
        s = Study(p, generate(p.text, ReplayGenerator(ans)))
        m = s.metrics()
        rows.append({"protocol": name, "protocol_chars": len(p.text), "rows": m["rows"], "TS": len(s.data["TS"]), "TA": len(s.data["TA"]),
                     "TE": len(s.data["TE"]), "TV": len(s.data["TV"]), "TI": len(s.data["TI"]), "traceability": round(m["traceability"], 3),
                     "ct_compliance": round(m["ct_compliance"], 3), "completeness": f"{m['completeness']}/{m['required']}",
                     "errors": m["errors"], "fixes": m["fixable"], "review": m["review"], "check_seconds": round(time.time() - t0, 2)})
    return pd.DataFrame(rows)


# ---------------- 2. hallucination checks ----------------
NUM = re.compile(r"\d+")
SWAP = {"daily": "weekly", "placebo": "active", "double": "single", "inclusion": "exclusion", "oral": "intravenous", "weeks": "months",
        "male": "female", "randomized": "assigned", "years": "months", "must": "may"}


def corrupt(kind, row, p):
    """A corrupted copy of a real row, or None if this row can't be corrupted that way."""
    r = copy.deepcopy(row)
    q = r.get("src", "")
    if kind == "invented quote":
        r["src"] = random.choice(["Subjects will be followed for 52 weeks after the last dose.", "The study will enroll 640 participants across 45 sites.",
                                  "Patients aged 12 to 17 years are eligible.", "Dosing will be twice daily with food.",
                                  "An interim analysis is planned after 50% of subjects complete Week 12."])
    elif kind == "number changed in quote":
        nums = NUM.findall(q)
        if not nums:
            return None
        n = random.choice(nums)
        r["src"] = q.replace(n, str(int(n) + random.choice([1, 2, 10])), 1)
    elif kind == "word changed in quote":
        w = next((w for w in SWAP if re.search(rf"\b{w}\b", q, re.I)), None)
        if not w:
            return None
        r["src"] = re.sub(rf"\b{w}\b", SWAP[w], q, count=1, flags=re.I)
    elif kind == "paraphrased quote":
        words = q.split()
        if len(words) < 6:
            return None
        k = random.randrange(1, len(words) - 2)
        words[k], words[k + 1] = words[k + 1], words[k]
        r["src"] = " ".join(words)
    elif kind == "wrong value, real quote":
        for f in ("TSVAL", "VISITDY", "TEDUR"):
            v = str(r.get(f, ""))
            if NUM.search(v):
                n = NUM.search(v).group(0)
                r[f] = (int(v) + 7) if f == "VISITDY" else v.replace(n, str(int(n) * 2 + 1), 1)
                return r
        return None
    return None if r.get("src") == row.get("src") and kind != "wrong value, real quote" else r


KINDS = ["invented quote", "number changed in quote", "word changed in quote", "paraphrased quote", "wrong value, real quote"]


def hallucination():
    rows = []
    for name, p, ans in studies():
        base = json.loads(Path(ans).read_text(encoding="utf-8"))
        clean = Study(p, copy.deepcopy(base))
        before = {(i.domain, i.row, i.message) for i in clean.issues()}
        flagged = lambda s, d, k: [i for i in s.issues() if i.domain == d and i.row == k and (i.domain, i.row, i.message) not in before]
        genuine = [(d, k) for d in ORDER for k, r in enumerate(base.get(d, [])) if r.get("src")]
        fa = sum(1 for d, k in genuine if any(i.domain == d and i.row == k and "not found in the protocol" in i.message for i in clean.issues()))
        vc = sum(1 for d, k in genuine if any(i.domain == d and i.row == k and "does not appear in its source quote" in i.message for i in clean.issues()))
        rows.append({"protocol": name, "kind": "untouched rows: quote check (false alarms)", "cases": len(genuine), "caught": fa})
        rows.append({"protocol": name, "kind": "untouched rows: value check (flags to review)", "cases": len(genuine), "caught": vc})
        for kind in KINDS:
            cases = caught = 0
            for d, k in genuine:
                bad = corrupt(kind, base[d][k], p)
                if bad is None:
                    continue
                data = copy.deepcopy(base)
                data[d][k] = bad
                s = Study(p, data)
                cases += 1
                caught += bool(flagged(s, d, k))
            rows.append({"protocol": name, "kind": kind, "cases": cases, "caught": caught})
    # meeting decisions whose quote the model could have invented
    tr = (EX / "meeting_transcript.txt").read_text(encoding="utf-8")
    real = [c["quote"] for c in json.loads((EX / "meeting_changes.json").read_text())["changes"]]
    fake = ["we will enroll 500 subjects", "the minimum age is now 21", "dosing moves to twice daily", "add a 4-week run-in period",
            "the maximum age is now 75 years", "the follow-up visit will be at Week 30"]
    rows.append({"protocol": "Example meeting", "kind": "real decision quotes (false alarms)", "cases": len(real), "caught": sum(find_quote(tr, q) is None for q in real)})
    rows.append({"protocol": "Example meeting", "kind": "invented decision quotes", "cases": len(fake), "caught": sum(find_quote(tr, q) is None for q in fake)})
    df = pd.DataFrame(rows)
    df["rate"] = (df["caught"] / df["cases"]).round(3)
    return df


# ---------------- 3. visual ----------------
def visual():
    p = Protocol((EX / "pilot_protocol.txt").read_text(encoding="utf-8"), "pilot")
    s = Study(p, generate(p.text, ReplayGenerator(EX / "pilot_answer.json")))
    v = json.loads((EX / "schema_figure_vision.json").read_text())
    want = {(a["armcd"], e.get("etcd") or e.get("new_etcd")) for a in v["arms"] for e in a["elements"]}  # arm x element cells in the figure
    have = lambda: {(r["ARMCD"], r["ETCD"]) for r in s.data["TA"]}
    rows = [{"step": "Text only", "TA rows": len(s.data["TA"]), "figure cells matched": len(want & have()), "figure cells": len(want),
             "epochs": diagram_svg(s.data)["epochs"], "errors": s.metrics()["errors"]}]
    res = read_figure(s, (EX / "schema_figure.png").read_bytes(), ReplayGenerator(EX / "schema_figure_vision.json"))
    for g in missing_elements(s, res):
        add_element(s, g | {"testrl": "Last dose of study drug"}, "schema figure")
    rows.append({"step": "Text + schema figure", "TA rows": len(s.data["TA"]), "figure cells matched": len(want & have()), "figure cells": len(want),
                 "epochs": diagram_svg(s.data)["epochs"], "errors": s.metrics()["errors"]})
    return pd.DataFrame(rows)


# ---------------- 4. aural ----------------
VOICES = ["en_US-lessac-medium", "en_US-ryan-medium", "en_US-amy-medium", "en_US-joe-medium"]
MEETINGS = {
    "example": (EX / "meeting_transcript.txt").read_text(encoding="utf-8"),
    "dose change": """[00:00] Study lead: Let's go through the changes the safety review committee asked for.
[00:08] Medical monitor: The high dose drops from 81 to 72 milligrams, starting with the next cohort.
[00:17] Statistician: We are also adding a four-week washout between the two treatment periods.
[00:26] Data manager: So the washout visit is on Day 57, with a window of two days.
[00:35] Study lead: Planned enrollment goes up to 360 subjects to keep the power at ninety percent.
[00:45] Medical monitor: Pregnant or breastfeeding women stay excluded, nothing new there.""",
    "eligibility": """[00:00] Study lead: Today is only about eligibility.
[00:06] Medical monitor: We will allow patients from 40 years of age instead of 50.
[00:14] Statistician: And we drop the upper age limit completely.
[00:20] Medical monitor: Patients on warfarin are now excluded because of the interaction data.
[00:29] Data manager: I'll add that as exclusion criterion number five.""",
}
DECISIONS = {"example": [c["quote"] for c in json.loads((EX / "meeting_changes.json").read_text())["changes"]],
             "dose change": ["The high dose drops from 81 to 72 milligrams", "adding a four-week washout between the two treatment periods",
                             "the washout visit is on Day 57", "Planned enrollment goes up to 360 subjects"],
             "eligibility": ["allow patients from 40 years of age instead of 50", "we drop the upper age limit completely",
                             "Patients on warfarin are now excluded"]}
COMMANDS = [("next issue", "next"), ("apply all fixes", "fixes"), ("mark AGEMAX reviewed", "sign"), ("set the phase to phase three", "TPHASE=PHASE III TRIAL"),
            ("set maximum age to 85", "AGEMAX=P85Y"), ("show TE", "show TE"), ("read the briefing", "briefing"), ("set the blinding to single blind", "TBLIND=SINGLE BLIND"),
            ("set minimum age to 18", "AGEMIN=P18Y"), ("show trial visits", "show TV"), ("set the number of arms to 3", "NARMS=3"), ("set trial length to 28 weeks", "LENGTH=P28W")]


def _norm_words(t):
    t = norm(t).replace("-", " ")
    return re.sub(r"[^a-z0-9' ]", " ", re.sub(r"\[\d+:\d+\]\s*", "", t))


def _with_noise(wav: bytes, snr_db: float) -> bytes:
    import numpy as np

    with wave.open(io.BytesIO(wav)) as w:
        rate, x = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32)
    p = np.mean(x[x != 0] ** 2) if np.any(x) else 1.0
    n = np.random.default_rng(578).normal(0, np.sqrt(p / 10 ** (snr_db / 10)), len(x))
    y = np.clip(x + n, -32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(y.tobytes())
    return buf.getvalue()


def _command_ok(text, expect):
    p = Protocol((EX / "pilot_protocol.txt").read_text(encoding="utf-8"), "pilot")
    s = Study(p, generate(p.text, ReplayGenerator(EX / "pilot_answer.json")))
    r = local_command(s, text, {})
    if not r:
        return False
    if "=" in expect:
        code, val = expect.split("=")
        return any(x.get("TSPARMCD") == code and x.get("TSVAL") == val for x in s.data["TS"])
    return {"next": r["text"].startswith("Issue 1"), "fixes": r["text"].startswith("Applied"), "sign": r["text"].startswith("Marked"),
            "briefing": r.get("briefing"), "show TE": r.get("show") == "TE", "show TV": r.get("show") == "TV"}[expect]


def aural(sizes, tmp):
    import jiwer

    from tdb.audio import speak, speak_turns, transcribe, transcribe_bytes, wav_seconds

    meet, cmd, speed = [], [], []
    for size in sizes:
        for noise in (None, 10, 5):
            label = "clean" if noise is None else f"noise {noise} dB SNR"
            for name, script in MEETINGS.items():
                t = turns(script)
                t0 = time.time()
                wav = speak_turns([(VOICES[k % 4], x["text"]) for k, x in enumerate(t)])
                tts = time.time() - t0
                if noise is not None:
                    wav = _with_noise(wav, noise)
                f = tmp / f"m_{name}.wav"
                f.write_bytes(wav)
                t0 = time.time()
                out = transcribe(f, size)
                stt = time.time() - t0
                ref, hyp = _norm_words(" ".join(x["text"] for x in t)), _norm_words(out)
                found = sum(find_quote(out, q) is not None for q in DECISIONS[name])
                meet.append({"whisper": size, "audio": label, "meeting": name, "seconds": round(wav_seconds(wav), 1), "wer": round(jiwer.wer(ref, hyp), 3),
                             "decision quotes kept": found, "decisions": len(DECISIONS[name]), "turns heard": len(turns(out)), "turns": len(t)})
                speed.append({"whisper": size, "audio": label, "meeting": name, "audio_s": wav_seconds(wav), "tts_s": tts, "stt_s": stt})
                if name == "example" and size == sizes[0] and noise is None:
                    (OUT / "example_meeting_whisper.txt").write_text(out, encoding="utf-8")
                    (OUT / "example_meeting.wav").write_bytes(wav)
            for v in VOICES:
                for text, expect in COMMANDS:
                    wav = speak(text, v)
                    if noise is not None:
                        wav = _with_noise(wav, noise)
                    heard = transcribe_bytes(wav, ".wav", size)
                    cmd.append({"whisper": size, "audio": label, "voice": v, "command": text, "heard": heard, "ok": _command_ok(heard, expect)})
            print(f"  aural: {size}, {label} done", flush=True)
    return pd.DataFrame(meet), pd.DataFrame(cmd), pd.DataFrame(speed)


# ---------------- charts ----------------
def charts(h, m, c):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False})
    g = h.groupby("kind", sort=False)[["cases", "caught"]].sum()
    g["rate"] = g["caught"] / g["cases"]
    fig, ax = plt.subplots(figsize=(7.5, 3.6))
    colors = ["#9aa5b1" if "untouched" in k or "false" in k else "#2c4fc4" for k in g.index]
    ax.barh(g.index[::-1], g["rate"][::-1] * 100, color=colors[::-1])
    for y, (k, r) in enumerate(g[::-1].iterrows()):
        ax.text(r["rate"] * 100 + 1, y, f"{r['caught']}/{r['cases']}", va="center", fontsize=9)
    ax.set_xlim(0, 112); ax.set_xlabel("% flagged by the checks"); ax.set_title("Hallucination checks: corrupted rows caught (grey = genuine rows flagged)", loc="left", fontsize=11)
    fig.tight_layout(); fig.savefig(OUT / "hallucination.png", dpi=200); plt.close(fig)
    if m is not None and len(m):
        w = m.groupby(["whisper", "audio"], sort=False)["wer"].mean().unstack(0)
        k = c.groupby(["whisper", "audio"], sort=False)["ok"].mean().unstack(0)
        fig, axs = plt.subplots(1, 2, figsize=(9, 3.4))
        (w * 100).plot.bar(ax=axs[0], rot=0, color=["#2c4fc4", "#8fb0f5"][:w.shape[1]]); axs[0].set_title("Meeting word error rate (%)", loc="left", fontsize=11); axs[0].set_xlabel("")
        (k * 100).plot.bar(ax=axs[1], rot=0, color=["#1f8a5b", "#8fd1b0"][:k.shape[1]]); axs[1].set_title("Voice commands carried out (%)", loc="left", fontsize=11); axs[1].set_xlabel("")
        axs[1].set_ylim(0, 105)
        for ax in axs:
            for p in ax.patches:
                ax.annotate(f"{p.get_height():.0f}", (p.get_x() + p.get_width() / 2, p.get_height()), ha="center", va="bottom", fontsize=8)
        fig.tight_layout(); fig.savefig(OUT / "aural.png", dpi=200); plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--whisper", nargs="+", default=["base.en"])
    ap.add_argument("--skip-audio", action="store_true")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    w = written(); w.to_csv(OUT / "written.csv", index=False); print(w.to_string(index=False))
    h = hallucination(); h.to_csv(OUT / "hallucination.csv", index=False); print(h.to_string(index=False))
    v = visual(); v.to_csv(OUT / "visual.csv", index=False); print(v.to_string(index=False))
    m = c = None
    if not a.skip_audio:
        tmp = OUT / "tmp"; tmp.mkdir(exist_ok=True)
        m, c, sp = aural(a.whisper, tmp)
        m.to_csv(OUT / "aural_meetings.csv", index=False); c.to_csv(OUT / "aural_commands.csv", index=False)
        sp = sp.groupby(["whisper", "audio"]).sum(numeric_only=True)
        sp["stt_realtime_factor"] = (sp["stt_s"] / sp["audio_s"]).round(3); sp["tts_realtime_factor"] = (sp["tts_s"] / sp["audio_s"]).round(3)
        sp.round(2).to_csv(OUT / "aural_speed.csv")
        print(m.groupby(["whisper", "audio"], sort=False)[["wer", "decision quotes kept", "decisions"]].agg({"wer": "mean", "decision quotes kept": "sum", "decisions": "sum"}))
        print(c.groupby(["whisper", "audio"], sort=False)["ok"].mean())
        print(sp)
        for f in tmp.iterdir():
            f.unlink()
        tmp.rmdir()
    charts(h, m, c)
    print("Wrote", OUT)


if __name__ == "__main__":
    main()
