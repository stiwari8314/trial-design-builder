"""Aural control: spoken review commands ("next issue", "set maximum age to 85", "mark AGEMAX reviewed").

Common commands are parsed locally, so they work offline and instantly. Anything else goes to Claude, which returns one edit.

    reply = run_command(study, "set the phase to phase three", generator=None)   # {"text": "...", "show": None}
"""
from __future__ import annotations

import re

from .generate import json_from
from .protocol import norm
from .spec import CT, DOMAINS, ORDER, PARM_NAMES, ct_fix, iso_guess
from .study import _row_name

ALIASES = {"phase": "TPHASE", "trial phase": "TPHASE", "blinding": "TBLIND", "blind": "TBLIND", "control": "TCNTRL", "model": "INTMODEL",
           "intervention model": "INTMODEL", "design": "INTMODEL", "number of arms": "NARMS", "arms": "NARMS", "planned subjects": "PLANSUB",
           "subjects": "PLANSUB", "enrollment": "PLANSUB", "sample size": "PLANSUB", "minimum age": "AGEMIN", "min age": "AGEMIN",
           "maximum age": "AGEMAX", "max age": "AGEMAX", "length": "LENGTH", "trial length": "LENGTH", "sex": "SEXPOP", "route": "ROUTE",
           "frequency": "DOSFRQ", "dose frequency": "DOSFRQ", "dosing frequency": "DOSFRQ", "title": "TITLE", "indication": "INDIC",
           "treatment": "TRT", "study type": "STYPE", "randomized": "RANDOM", "dose units": "DOSU"}
NUMW = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
ROMAN = {"0": "0", "1": "I", "2": "II", "3": "III", "4": "IV"}
NAMES = {"trial summary": "TS", "trial arms": "TA", "trial elements": "TE", "trial visits": "TV", "criteria": "TI"}
EXAMPLES = ["next issue", "apply all fixes", "mark AGEMAX reviewed", "set the phase to phase three", "set maximum age to 85",
            "show TE", "read the briefing", "the trial is single blind"]


def open_issues(study):
    return study.open_issues()  # already sorted: errors, fixes, then review items


def spoken_value(code: str, v: str) -> dict | None:
    v = re.sub(r"\b(" + "|".join(NUMW) + r")\b", lambda m: NUMW[m.group(1).lower()], v.strip(), flags=re.I)
    if code in ("AGEMIN", "AGEMAX", "LENGTH"):
        if re.search(r"no (upper )?limit|none|not stated", v, re.I):
            return {"TSVAL": "", "TSVALNF": "PINF" if code == "AGEMAX" else "NA"}
        g = iso_guess(re.sub(r"(\d+)\s*$", r"\1 " + ("weeks" if code == "LENGTH" else "years"), v))
        return {"TSVAL": g, "TSVALNF": ""} if g else None
    if code == "TPHASE":
        m = re.search(r"(\d)\s*(?:(?:/|and|to)\s*(\d))?\s*([ab])?\b", v, re.I)
        if m:
            t = f"PHASE {ROMAN.get(m.group(1), m.group(1))}" + (f"/{ROMAN.get(m.group(2), m.group(2))}" if m.group(2) else "") + (m.group(3) or "").upper() + " TRIAL"
            if t in CT["TPHASE"]:
                return {"TSVAL": t}
    if code == "RANDOM":
        return {"TSVAL": "Y"} if re.match(r"(y|yes|true)", v, re.I) else {"TSVAL": "N"} if re.match(r"(n|no|false)", v, re.I) else None
    if code in CT:
        flat = lambda s: re.sub(r"[^A-Z0-9]", "", s.upper())
        f = ct_fix(CT[code], v) or next((x for x in CT[code] if flat(x) == flat(v)), None) \
            or next((x for x in CT[code] if norm(x) in norm(v) or norm(v) in norm(x)), None)
        return {"TSVAL": f} if f else None
    return {"TSVAL": v}


def ts_code(word: str, study) -> str | None:
    w = re.sub(r"^the ", "", norm(word))
    up = w.upper().replace(" ", "")
    return up if up in PARM_NAMES or any(r.get("TSPARMCD") == up for r in study.data["TS"]) else ALIASES.get(w)


def set_ts(study, code: str, vals: dict, how: str = "Voice command") -> str:
    ts = study.data["TS"]
    i = next((k for k, r in enumerate(ts) if r.get("TSPARMCD") == code), -1)
    if i < 0:
        i = study.add_row("TS", {"TSPARMCD": code, "TSPARM": PARM_NAMES.get(code, "")})
    for k, v in vals.items():
        if ts[i].get(k, "") != v:
            study._log(how, "TS", i, k, ts[i].get(k, ""), v)
            ts[i][k] = v
    study._forget("TS")
    return f"Set {code} to {vals.get('TSVAL') or 'no value, null flavor ' + vals.get('TSVALNF', '')}."


def describe(study, issue, k: int, n: int) -> str:
    row = f" {_row_name(issue.domain, study.data[issue.domain][issue.row])}" if issue.row >= 0 else ""
    hint = "Say apply fix." if issue.level == "fix" else "Say mark reviewed." if issue.level == "review" else ""
    return f"Issue {k + 1} of {n}, {issue.level}, {issue.domain}{row}. {issue.message} {hint}".strip()


# Words speech-to-text often hears in place of review vocabulary
SOUNDS_LIKE = {r"\bfaze\b|\bface\b|\bfays\b": "phase", r"\bage ?max\b|\bajamax\b|\bh\.? ?amax\b|\bage mac?s\b": "agemax",
               r"\bage ?min\b|\bajamin\b": "agemin", r"\b(show|open) (the )?(tea|tee|t)\b": r"\1 te", r"\bt e\b": "te", r"\bt a\b": "ta",
               r"\bt v\b": "tv", r"\bt s\b": "ts", r"\bt i\b": "ti", r"\bfixed\b": "fixes", r"\bnext tissue\b": "next issue"}
FILLER = re.compile(r"\b(thank you|thanks|thanks for watching|bye)\b[.!]?", re.I)


def clean_heard(raw: str) -> list[str]:
    """Candidate commands from a transcription: whole text, then each sentence, with filler and sound-alikes fixed."""
    t = FILLER.sub("", str(raw)).strip()
    for pat, rep in SOUNDS_LIKE.items():
        t = re.sub(pat, rep, t, flags=re.I)
    parts = [x.strip() for x in re.split(r"(?<=[.!?])\s+", t) if x.strip()]
    return list(dict.fromkeys([t] + parts))


def local_command(study, raw: str, state: dict) -> dict | None:
    """Handle a command without a model. `state` keeps the cursor for "next issue". None means not recognized."""
    for cand in clean_heard(raw):
        r = _local(study, cand, state)
        if r:
            return r
    return None


def _local(study, raw: str, state: dict) -> dict | None:
    t = re.sub(r"^(please|ok|okay|hey)\s+", "", re.sub(r"[.!?]+$", "", raw.lower())).strip()
    if re.fullmatch(r"stop|quiet|be quiet|silence|stop talking", t):
        return {"text": "Stopped.", "stop": True}
    if re.search(r"(read|play|give|start).*(briefing|summary)|^brief(ing)?$", t):
        return {"text": "Playing the briefing.", "briefing": True}
    if re.fullmatch(r"(apply|accept) (all )?(the )?fixes|(apply|accept) all( the)? fix|fix (it )?all", t):
        n = study.apply_all_fixes()
        return {"text": f"Applied {n} fix{'es' if n != 1 else ''}." if n else "There are no automatic fixes left."}
    if re.fullmatch(r"next|next issue|next item|review next( issue)?|what'?s next", t):
        issues = open_issues(study)
        if not issues:
            return {"text": "There are no open issues."}
        k = state["cursor"] = (state.get("cursor", -1) + 1) % len(issues)
        return {"text": describe(study, issues[k], k, len(issues))}
    if re.fullmatch(r"(apply|accept) (the |this )?fix", t):
        issues = open_issues(study)
        c = issues[state["cursor"]] if 0 <= state.get("cursor", -1) < len(issues) else None
        if not c or c.level != "fix":
            return {"text": "The current issue has no automatic fix. Say next issue first."}
        study.apply_fix(c)
        return {"text": f"Set {c.fix['field']} to {c.fix['value']}."}
    m = re.match(r"^(?:show|open|go to)(?: the)? (ts|ta|te|tv|ti|trial summary|trial arms|trial elements|trial visits|criteria)\b", t)
    if m:
        d = NAMES.get(m.group(1), m.group(1).upper())
        return {"text": f"Showing {d}, {DOMAINS[d]['name']}.", "show": d}
    m = re.match(r"^(?:mark|sign off|sign)(?: (.+?))?(?: as)? (?:reviewed|ok|okay|checked|signed off)$", t) or re.match(r"^sign off(?: on)?(?: (.+))?$", t)
    if m:
        who = re.sub(r"^(the|this|it|that)( one| issue| item)?$", "", (m.group(1) or "")).strip()
        issues = open_issues(study)
        if not who:
            c = issues[state["cursor"]] if 0 <= state.get("cursor", -1) < len(issues) else None
            items = [c] if c and c.level == "review" else []
            if not items:
                return {"text": "Say next issue first, or name the item, such as mark AGEMAX reviewed."}
        else:
            code = ts_code(who, study) or who.upper().replace(" ", "")
            items = [i for i in issues if i.level == "review" and i.row >= 0
                     and re.sub(r"\s|#\d+", "", str(_row_name(i.domain, study.data[i.domain][i.row])).upper()).startswith(code)]
        if not items:
            return {"text": f"I couldn't find a review item for {who}."}
        for i in items:
            study.sign(i)
        first = items[0]
        return {"text": f"Marked {len(items)} item{'s' if len(items) > 1 else ''} reviewed for {first.domain} {_row_name(first.domain, study.data[first.domain][first.row])}."}
    m = re.match(r"^(?:set|change|make)(?: the)? (.+?) (?:to|=|as|is) (.+)$", t)
    if m and (code := ts_code(m.group(1), study)) and (v := spoken_value(code, m.group(2))):
        return {"text": set_ts(study, code, v)}
    return None


def command_prompt(study, text: str) -> str:
    issues = open_issues(study)[:25]
    rows = "\n".join(f"{d}: " + "; ".join(f"{i}={_row_name(d, r)}" + (f"({r.get('TSVAL') or r.get('TSVALNF') or ''})" if d == "TS" else "")
                                         for i, r in enumerate(study.data[d])) for d in ORDER)
    open_ = "\n".join(f"{k}: [{c.level}] {c.domain}" + (f" row {c.row} {_row_name(c.domain, study.data[c.domain][c.row])}" if c.row >= 0 else "") + f": {c.message}"
                      for k, c in enumerate(issues)) or "none"
    fields = "; ".join(d + " " + ",".join(c for c in DOMAINS[d]["cols"] if c != "TSSEQ") for d in ORDER)
    return f"""You turn a reviewer's spoken command into one edit of SDTM Trial Design datasets. The command came from speech-to-text, so allow for misheard words.
Datasets (domain: index=row name):
{rows}
Fields per domain: {fields}
Open issues (index: text):
{open_}
Use CDISC Controlled Terminology in upper case and ISO 8601 durations.
Return only JSON, one of:
{{"action":"set","d":"TS","row":0,"field":"TSVAL","value":"","say":"short spoken confirmation"}}
{{"action":"sign","issue":0,"say":""}}
{{"action":"none","say":"why it can't be done, or a short answer to a question about the data"}}
Command: "{text}\""""


def run_command(study, text: str, generator=None, state: dict | None = None) -> dict:
    """Run a spoken or typed command. Returns {"text": reply to show and speak, plus optional "show", "briefing", "stop"}."""
    state = {} if state is None else state
    text = str(text or "").strip()
    if not text:
        return {"text": "I didn't hear a command."}
    r = local_command(study, text, state)
    if r:
        return r | {"how": "local"}
    if generator is None:
        return {"text": "I didn't recognize that command, and no model is set up to interpret it. Try one of the examples.", "how": "none"}
    a = json_from(generator(command_prompt(study, text)))
    if a.get("action") == "set" and a.get("d") in ORDER and isinstance(a.get("row"), int) and 0 <= a["row"] < len(study.data[a["d"]]) \
            and a.get("field") in DOMAINS[a["d"]]["cols"] and a["field"] != "TSSEQ":
        n = len(study.log)
        study.edit_row(a["d"], a["row"], {a["field"]: a.get("value", "")})
        for e in study.log[n:]:
            e["action"] = "Voice command"
        study._forget(a["d"])
        return {"text": a.get("say") or f"Set {a['field']} to {a.get('value')}.", "how": "model"}
    if a.get("action") == "sign":
        issues = open_issues(study)[:25]
        k = a.get("issue")
        if isinstance(k, int) and 0 <= k < len(issues) and issues[k].level == "review":
            study.sign(issues[k])
            return {"text": a.get("say") or "Marked reviewed.", "how": "model"}
        return {"text": "That item can't be marked reviewed; it needs a fix or an edit.", "how": "model"}
    return {"text": a.get("say") or "I couldn't turn that into an edit.", "how": "model"}
