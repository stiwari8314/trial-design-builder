"""Aural input: a study-team meeting transcript becomes time-stamped, quote-checked changes to the datasets.

    changes = find_changes(study, transcript, ClaudeGenerator())
    for c in changes: apply_change(study, c)          # each row cites "meeting at mm:ss"
"""
from __future__ import annotations

import json
import re

from .generate import json_from
from .protocol import norm
from .spec import CT, DOMAINS, NUM_FIELDS, ORDER, PARM_NAMES, ct_fix
from .vision import add_element

PROMPT = """You are an SDTM programmer. Below is a time-stamped transcript of a study team meeting and the current SDTM Trial Design datasets. Find each decision in the meeting that changes the trial design, and turn it into dataset operations.
Rules:
- Only decisions stated in the transcript. Ignore discussion that changes nothing.
- "quote" is copied exactly from one transcript line, and "time" is that line's time stamp.
- Use CDISC Controlled Terminology values in upper case and ISO 8601 durations (P2W, P85Y).
Operations:
{{"op":"set","d":"TS|TA|TE|TV|TI","match":{{"<field>":"<value that identifies the row>"}},"values":{{"<field>":"<new value>"}}}}
{{"op":"add","d":"TS|TV|TI","row":{{<fields of that domain>}}}}
{{"op":"addElement","etcd":"<at most 8 characters>","element":"","epoch":"","testrl":"","teenrl":"","tedur":"","arms":"all" or ["<ARMCD>"]}}
Return only JSON: {{"changes":[{{"time":"mm:ss","quote":"","summary":"one sentence","ops":[]}}]}}

Current datasets:
{cur}

Transcript:
\"\"\"
{transcript}
\"\"\""""

TURN = re.compile(r"^\s*\[(\d{1,2}:\d{2}(?::\d{2})?)\]\s*(?:([^:\]]{1,40}):\s+)?(.*)$")


def turns(transcript: str) -> list[dict]:
    """Lines of the form "[01:24] Name: words" (the name is optional)."""
    return [{"time": m.group(1), "who": m.group(2) or "", "text": m.group(3)} for m in map(TURN.match, str(transcript).splitlines()) if m]


def _loose(t: str) -> str:
    """Lower case, words only. Speech-to-text adds and drops commas, hyphens and full stops, so the quote check ignores them."""
    return " ".join(re.findall(r"[a-z0-9]+", norm(t).replace("'", "")))


def find_quote(transcript: str, quote: str, time: str | None = None) -> dict | None:
    """The transcript line holding the quote, preferring the stated time. None means the model may have invented it.
    Punctuation is ignored, and a quote may run across two consecutive lines (Whisper splits long sentences)."""
    q = _loose(quote)
    if not q:
        return None
    t = turns(transcript)
    pairs = [x | {"text": x["text"] + " " + t[k + 1]["text"]} for k, x in enumerate(t[:-1])]
    for pool in (t, pairs):
        hit = next((x for x in pool if x["time"] == time and q in _loose(x["text"])), None) or next((x for x in pool if q in _loose(x["text"])), None)
        if hit:
            return hit
    return None


def meeting_prompt(study, transcript: str) -> str:
    d = study.data
    cur = {"studyid": d.get("studyid"),
           "TS": [{k: r.get(k, "") for k in ("TSPARMCD", "TSVAL", "TSVALNF")} for r in d["TS"]],
           "TA": [{k: r.get(k, "") for k in ("ARMCD", "TAETORD", "ETCD", "EPOCH")} for r in d["TA"]],
           "TE": [{k: r.get(k, "") for k in ("ETCD", "ELEMENT", "TEDUR")} for r in d["TE"]],
           "TV": [{k: r.get(k, "") for k in ("VISITNUM", "VISIT", "VISITDY")} for r in d["TV"]],
           "TI": [{k: r.get(k, "") for k in ("IETESTCD", "IECAT")} for r in d["TI"]]}
    return PROMPT.format(cur=json.dumps(cur), transcript=transcript)


def find_changes(study, transcript: str, generator) -> list[dict]:
    """Ask the model for design decisions. Each change gets "found": whether its quote is really in the transcript."""
    if not turns(transcript):
        raise ValueError("Each line needs a time stamp, such as [01:24] Name: words.")
    out = json_from(generator(meeting_prompt(study, transcript)))
    changes = [c for c in out.get("changes") or [] if isinstance(c, dict)]
    for c in changes:
        hit = find_quote(transcript, c.get("quote", ""), c.get("time"))
        c["found"], c["who"] = bool(hit), (hit or {}).get("who", "")
    return changes


def op_text(op: dict) -> str:
    if op.get("op") == "set":
        vals = ", ".join(f"{k} = {v if v != '' else chr(34) * 2}" for k, v in (op.get("values") or {}).items())
        return f"{op.get('d')}: set {vals} where " + ", ".join(f"{k} = {v}" for k, v in (op.get("match") or {}).items())
    if op.get("op") == "add":
        return f"{op.get('d')}: add row " + ", ".join(f"{k} = {v}" for k, v in (op.get("row") or {}).items())
    if op.get("op") == "addElement":
        arms = "all arms" if op.get("arms") in (None, "all") else ", ".join(op["arms"])
        return f"TE + TA: add element {op.get('etcd')} ({op.get('element')}), epoch {op.get('epoch')}" + (f", {op['tedur']}" if op.get("tedur") else "") + f", {arms}"
    return json.dumps(op)


def apply_change(study, c: dict) -> int:
    """Apply one change's operations. Changed rows cite "meeting at mm:ss" and need review again. Returns the number of edits."""
    alt, data, n = f"meeting at {c.get('time', '')}", study.data, 0
    for op in c.get("ops") or []:
        d = op.get("d")
        if op.get("op") == "set" and d in ORDER:
            match = list((op.get("match") or {}).items())
            i = next((k for k, r in enumerate(data[d]) if match and all(str(r.get(f, "")).upper() == str(v).upper() for f, v in match)), -1)
            if i < 0 and d == "TS" and (op.get("match") or {}).get("TSPARMCD"):
                code = op["match"]["TSPARMCD"]
                i = study.add_row("TS", {"TSPARMCD": code, "TSPARM": PARM_NAMES.get(code, "")})
                study.log[-1]["action"] = f"Added from {alt}"
            if i < 0:
                continue
            for k, v in (op.get("values") or {}).items():
                if k in DOMAINS[d]["cols"] and k != "TSSEQ":
                    if k in NUM_FIELDS and v not in ("", None):
                        v = int(float(v)) if float(v).is_integer() else float(v)
                    study._log(f"From {alt}", d, i, k, data[d][i].get(k, ""), v)
                    data[d][i][k] = v
                    n += 1
            data[d][i]["src"], data[d][i]["alt"] = "", alt
            study._forget(d)
        elif op.get("op") == "add" and d in ORDER:
            row = {k: v for k, v in (op.get("row") or {}).items() if k in DOMAINS[d]["cols"] and v is not None}
            if d == "TS" and row.get("TSPARMCD") and not row.get("TSPARM"):
                row["TSPARM"] = PARM_NAMES.get(row["TSPARMCD"], "")
            study.add_row(d, row | {"alt": alt})
            study.log[-1]["action"] = f"Added from {alt}"
            if d == "TV":
                data["TV"].sort(key=lambda r: float(r["VISITDY"]) if r.get("VISITDY") not in (None, "") else 1e9)
                for k, r in enumerate(data["TV"]):
                    r["VISITNUM"] = k + 1
            study._forget(d)
            n += 1
        elif op.get("op") == "addElement" and op.get("etcd"):
            arms = op.get("arms")
            arms = list(dict.fromkeys(r.get("ARMCD") for r in data["TA"])) if arms in (None, "all") or not isinstance(arms, list) else arms
            epoch = (ct_fix(CT["EPOCH"], op.get("epoch") or "") or op.get("epoch") or "").upper()
            n += add_element(study, {"etcd": str(op["etcd"])[:8], "element": op.get("element") or op["etcd"], "epoch": epoch, "testrl": op.get("testrl", ""),
                                     "teenrl": op.get("teenrl", ""), "tedur": op.get("tedur", ""), "arms": [{"armcd": a} for a in arms]}, alt)
    c["applied"] = True
    return n
