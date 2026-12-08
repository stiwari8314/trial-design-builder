"""Validate step: traceability, Controlled Terminology and structural checks. Every issue carries a solution."""
from __future__ import annotations

import re

from dataclasses import dataclass, field

from .protocol import Protocol
from .spec import CT, ISO_DUR, ORDER, REQ_TS, ct_fix, iso_guess

LEVELS = {"error": 0, "fix": 1, "review": 2, "signed": 3}


@dataclass
class Issue:
    level: str                      # error | fix (safe automatic fix) | review (needs a person) | signed (reviewed)
    domain: str
    row: int                        # -1 means the whole dataset
    message: str
    fix: dict | None = None         # {"field", "value"}: a safe correction
    action: dict | None = None      # quick action, see Study.apply_action
    solution: str = ""

    @property
    def key(self) -> str:
        return f"{self.domain}|{self.row}|{self.message}"

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in ("level", "domain", "row", "message", "fix", "action", "solution")}


def _solution(i: Issue, has_suggestion: bool) -> str:
    a = (i.action or {}).get("type")
    if i.fix:
        return f"Apply the fix to change it to {i.fix['value']}. It is a spelling or format correction, so the meaning does not change."
    if a == "source":
        return ("Use the suggested protocol sentence if it supports this value; if nothing in the protocol does, delete the row."
                if has_suggestion else "Nothing in the protocol matches this row. Paste the supporting sentence, or delete the row.")
    if a == "choose":
        return "Pick the matching value from Controlled Terminology: " + ", ".join(i.action["options"]) + "."
    if a == "set":
        return f"{i.action['label']} so the datasets agree; check it against the protocol first."
    if a == "addTS":
        return "Add the parameter with its value from the protocol, or with a null flavor (NA, UNK or PINF) if it is not stated."
    if a == "addTE":
        return "Add the element to TE and fill in its start and end rules from the study design section."
    if a == "delete":
        return "Delete the element if it is not part of any arm, or mark this reviewed if it is intentional."
    if a == "renumberTA":
        return "Renumber the elements of this arm 1, 2, 3… in their current order."
    if a == "sortTV":
        return "Sort the visits by planned study day and renumber VISITNUM 1, 2, 3…."
    if "ISO 8601" in i.message:  # checked before the generic edit text
        return "Enter an ISO 8601 duration: P7D is 7 days, P2W is 2 weeks, P6M is 6 months. For a range, use the planned or maximum value."
    if a == "edit" and "no value" in i.message:
        return "Enter the value the protocol gives, or set TSVALNF to NA, UNK or PINF and quote the sentence that shows it is missing."
    if a == "edit":
        return "Change the code: codes must be unique and at most 8 characters."
    if i.level == "review":
        return "Check this against the protocol. If the value really is not stated, mark it reviewed; otherwise enter the value and its source."
    return "Correct the value in the row."


WORDNUM = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())} | {
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "eighteen": 18, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "hundred": 100}


def quote_numbers(q: str) -> set:
    """Numbers stated in a quote, as digits or words (ignores thousands separators)."""
    q = re.sub(r"(\d),(\d{3})", r"\1\2", str(q).lower())
    return {int(n) for n in re.findall(r"\d+", q)} | {WORDNUM[w] for w in re.findall(r"[a-z]+", q) if w in WORDNUM}


def validate(data: dict, protocol: Protocol, reviewed: set[str] | None = None) -> list[Issue]:
    issues: list[Issue] = []
    push = lambda *a, **k: issues.append(Issue(*a, **k))
    ts, ta, te, tv, ti = (data.get(d, []) for d in ORDER)

    # traceability
    for d in ORDER:
        for i, r in enumerate(data.get(d, [])):
            if d == "TS" and not r.get("TSVAL") and r.get("TSVALNF"):
                push("review", d, i, f"{r['TSPARMCD']} has no value; null flavor {r['TSVALNF']} was used because the protocol does not state it. Confirm with the study team.")
            elif not r.get("src") and r.get("alt"):
                push("review", d, i, f"Source: {r['alt']}. This row did not come from the protocol text, so check it before sign-off.")
            elif not r.get("src"):
                push("review", d, i, "No protocol source given for this row.", action={"type": "source"})
            elif not protocol.find_source(r["src"]):
                q = str(r["src"])
                push("error", d, i, f'The quoted source was not found in the protocol, so this value may be invented: "{q[:90]}{"…" if len(q) > 90 else ""}"', action={"type": "source"})

    # controlled terminology
    def ct_check(d, i, field, codelist, label):
        v = data[d][i].get(field)
        if not v or v in codelist:
            return
        f = ct_fix(codelist, v)
        if f:
            push("fix", d, i, f"{label} value {v} is not in Controlled Terminology. Use {f}.", fix={"field": field, "value": f})
        else:
            push("error", d, i, f"{label} value {v} is not in Controlled Terminology.", action={"type": "choose", "field": field, "options": codelist})

    for i, r in enumerate(ts):
        if r.get("TSPARMCD") in CT:
            ct_check("TS", i, "TSVAL", CT[r["TSPARMCD"]], r["TSPARMCD"])
        if r.get("TSPARMCD") in ("LENGTH", "AGEMIN", "AGEMAX") and r.get("TSVAL") and not ISO_DUR.match(str(r["TSVAL"])):
            g = iso_guess(r["TSVAL"])
            push("fix" if g else "error", "TS", i, f"{r['TSPARMCD']} must be an ISO 8601 duration such as P26W, not {r['TSVAL']}." + (f" Use {g}." if g else ""),
                 fix={"field": "TSVAL", "value": g} if g else None, action=None if g else {"type": "edit", "field": "TSVAL"})
        if r.get("TSVALNF") and r["TSVALNF"] not in CT["TSVALNF"]:
            push("error", "TS", i, f"Null flavor {r['TSVALNF']} is not valid.", action={"type": "choose", "field": "TSVALNF", "options": CT["TSVALNF"]})
        if len(str(r.get("TSPARMCD", ""))) > 8:
            push("error", "TS", i, f"TSPARMCD {r['TSPARMCD']} is longer than 8 characters.", action={"type": "edit", "field": "TSPARMCD"})
    for i, r in enumerate(ta):
        ct_check("TA", i, "EPOCH", CT["EPOCH"], "EPOCH")
    for i, r in enumerate(ti):
        if r.get("IECAT") not in CT["IECAT"]:
            ct_check("TI", i, "IECAT", CT["IECAT"], "IECAT")

    # required TS parameters
    have = {r.get("TSPARMCD") for r in ts if r.get("TSVAL") or r.get("TSVALNF")}
    for p in REQ_TS:
        if p in have:
            continue
        at = next((i for i, r in enumerate(ts) if r.get("TSPARMCD") == p), -1)
        if at >= 0:
            push("error", "TS", at, f"Required parameter {p} has no value. Enter TSVAL, or a null flavor if the protocol does not state it.", action={"type": "edit", "field": "TSVAL"})
        else:
            push("review", "TS", -1, f"Required parameter {p} is missing. Add it, or record why it does not apply.", action={"type": "addTS", "parmcd": p})

    # cross-domain structure
    te_codes, arms = {r.get("ETCD") for r in te}, list(dict.fromkeys(r.get("ARMCD") for r in ta))
    seen = set()
    for i, r in enumerate(ta):
        if r.get("ETCD") not in te_codes and r.get("ETCD") not in seen:
            seen.add(r.get("ETCD"))
            n = sum(1 for x in ta if x.get("ETCD") == r.get("ETCD"))
            push("error", "TA", i, f"Element {r.get('ETCD')} is used in TA{f' ({n} rows)' if n > 1 else ''} but not defined in TE.",
                 action={"type": "addTE", "etcd": r.get("ETCD"), "element": r.get("ELEMENT", ""), "src": r.get("src", "")})
    for i, r in enumerate(te):
        if not any(a.get("ETCD") == r.get("ETCD") for a in ta):
            push("review", "TE", i, f"Element {r.get('ETCD')} is defined but never used in TA.", action={"type": "delete"})
        if len(str(r.get("ETCD", ""))) > 8:
            push("error", "TE", i, f"ETCD {r.get('ETCD')} is longer than 8 characters.", action={"type": "edit", "field": "ETCD"})
        if r.get("TEDUR") and not ISO_DUR.match(str(r["TEDUR"])):
            g = iso_guess(r["TEDUR"])
            push("fix" if g else "error", "TE", i, f"TEDUR {r['TEDUR']} must be an ISO 8601 duration." + (f" Use {g}." if g else ""),
                 fix={"field": "TEDUR", "value": g} if g else None, action=None if g else {"type": "edit", "field": "TEDUR"})
    narms = next((r for r in ts if r.get("TSPARMCD") == "NARMS"), None)
    if narms and ta and str(narms.get("TSVAL")) != str(len(arms)):
        push("error", "TS", ts.index(narms), f"NARMS is {narms.get('TSVAL')} but TA defines {len(arms)} arms.",
             action={"type": "set", "field": "TSVAL", "value": str(len(arms)), "label": f"Set NARMS to {len(arms)}"})
    for a in arms:
        orders = [int(r.get("TAETORD") or 0) for r in ta if r.get("ARMCD") == a]
        if orders != list(range(1, len(orders) + 1)):
            push("error", "TA", next(i for i, r in enumerate(ta) if r.get("ARMCD") == a), f"TAETORD for arm {a} should run 1, 2, 3… without gaps.",
                 action={"type": "renumberTA", "arm": a})
    codes = {}
    for i, r in enumerate(ti):
        c = r.get("IETESTCD")
        if len(str(c or "")) > 8:
            push("error", "TI", i, f"IETESTCD {c} is longer than 8 characters.", action={"type": "edit", "field": "IETESTCD"})
        if c in codes:
            push("error", "TI", i, f"IETESTCD {c} is used twice.", action={"type": "edit", "field": "IETESTCD"})
        codes[c] = i
        if len(str(r.get("IETEST", ""))) > 200:
            push("error", "TI", i, f"IETEST is {len(str(r['IETEST']))} characters; SAS transport files hold at most 200. Shorten it and keep the full text in the protocol.",
                 action={"type": "edit", "field": "IETEST"})
    for d in ("TA", "TE", "TV", "TI"):  # SAS transport v5 holds at most 200 characters per value (long TSVAL is split on export)
        for i, r in enumerate(data.get(d, [])):
            for k, val in r.items():
                if k not in ("src", "alt", "IETEST") and isinstance(val, str) and len(val) > 200:
                    push("error", d, i, f"{k} is {len(val)} characters; SAS transport files hold at most 200.", action={"type": "edit", "field": k})
    for i, r in enumerate(tv):
        if r.get("ARMCD") and r["ARMCD"] not in arms:
            push("error", "TV", i, f"Visit {r.get('VISIT')} is planned for arm {r['ARMCD']}, which is not in TA.", action={"type": "edit", "field": "ARMCD"})
    for i in range(1, len(tv)):
        a, b = tv[i - 1], tv[i]
        if a.get("ARMCD") and b.get("ARMCD") and a.get("VISITNUM") == b.get("VISITNUM") and a.get("VISIT") == b.get("VISIT") and a["ARMCD"] != b["ARMCD"]:
            continue  # the same visit, repeated once for each arm that has it
        if not float(b.get("VISITNUM") or 0) > float(a.get("VISITNUM") or 0):
            push("error", "TV", i, "VISITNUM must increase from one visit to the next.", action={"type": "sortTV"})
        if b.get("VISITDY") not in (None, "") and a.get("VISITDY") not in (None, "") and float(b["VISITDY"]) <= float(a["VISITDY"]):
            push("error", "TV", i, "VISITDY is not after the previous visit.", action={"type": "sortTV"})

    # value consistency: a number in the value should appear in its own source quote (catches a wrong value pasted onto a real quote)
    checked = {("TS", "PLANSUB"), ("TS", "NARMS"), ("TS", "AGEMIN"), ("TS", "AGEMAX"), ("TS", "LENGTH"), ("TS", "DOSE")}
    for d, field in (("TS", "TSVAL"), ("TE", "TEDUR"), ("TV", "VISITDY")):
        for i, r in enumerate(data.get(d, [])):
            if d == "TS" and (d, r.get("TSPARMCD")) not in checked:
                continue
            nums = [int(n) for n in re.findall(r"\d+", str(r.get(field) or ""))]
            if not nums or not r.get("src") or not protocol.find_source(r["src"]):
                continue
            said = quote_numbers(r["src"])
            spans = {b - a for a in said for b in said if b > a} | {b - a + 1 for a in said for b in said if b > a}  # "Week 2 through Week 26" -> 24
            monthly = "month" in str(r["src"]).lower()
            ratio = re.search(r"\b\d+(?::\d+)+\b", str(r["src"]))
            ok = lambda n: n in said or n in spans \
                or (d == "TV" and (n == 1 or (n - 1) / 7 in said or n / 7 in said or (monthly and n % 30 == 0))) \
                or (d != "TV" and n % 52 == 0 and n // 52 in said) or (d != "TV" and n % 4 == 0 and n // 4 in said) \
                or (r.get("TSPARMCD") == "NARMS" and ratio and n == ratio.group(0).count(":") + 1)
            if not any(ok(n) for n in nums):
                push("review", d, i, f"{field} {r.get(field)} does not appear in its source quote. Check the value against the protocol.",
                     action={"type": "edit", "field": field})

    reviewed = reviewed or set()
    for x in issues:
        row = data[x.domain][x.row] if x.row >= 0 else None
        x.solution = _solution(x, bool(row and (x.action or {}).get("type") == "source" and protocol.suggest_source(row)))
        if x.level == "review" and x.key in reviewed:
            x.level, x.solution = "signed", "Signed off by a reviewer."
    return sorted(issues, key=lambda x: LEVELS[x.level])
