"""Aural output: a short spoken briefing of the design and its open issues, for a reviewer who is listening rather than reading."""
from __future__ import annotations

import re

from .diagram import arm_list
from .study import _row_name

ORD = ["First", "Second", "Third"]


def _low(s: str) -> str:
    s = re.sub(r"\b(IV|III|II|I)(?=\b|/|A\b|B\b)", lambda m: str({"I": 1, "II": 2, "III": 3, "IV": 4}[m.group(1)]), str(s))
    return re.sub(r" trial$", "", s.lower())


def briefing_lines(study) -> list[str]:
    d = study.data
    one = lambda c: next((r.get("TSVAL") for r in d["TS"] if r.get("TSPARMCD") == c and r.get("TSVAL")), "")
    lines = [f"Study {d.get('studyid') or 'without an identifier'}." + (f" {one('TITLE')}." if one("TITLE") else "")]
    bits = [x for x in (one("TPHASE") and _low(one("TPHASE")), one("TBLIND") and _low(one("TBLIND")),
                        one("TCNTRL") and _low(one("TCNTRL")) + "-controlled", one("INTMODEL") and _low(one("INTMODEL")) + " group") if x]
    lines.append(f"This is a {', '.join(bits) or 'trial'} study" + (f" with {one('NARMS')} arms" if one("NARMS") else "")
                 + (f" and about {one('PLANSUB')} subjects" if one("PLANSUB") else "") + (f", in {one('INDIC')}" if one("INDIC") else "") + ".")
    for a in arm_list(d):
        rows = sorted((r for r in d["TA"] if r.get("ARMCD") == a), key=lambda r: float(r.get("TAETORD") or 0))
        lines.append(f"{rows[0].get('ARM') or a}: " + ", then ".join(r.get("ELEMENT") or r.get("ETCD") for r in rows) + ".")
    if d["TV"]:
        first, last = d["TV"][0], d["TV"][-1]
        lines.append(f"{len(d['TV'])} planned visits, from {str(first.get('VISIT')).lower()} on day {first.get('VISITDY')} to {str(last.get('VISIT')).lower()} on day {last.get('VISITDY')}.")
    inc = sum(r.get("IECAT") == "INCLUSION" for r in d["TI"])
    lines.append(f"{inc} inclusion and {len(d['TI']) - inc} exclusion criteria.")
    issues = study.open_issues()
    n = lambda lv: sum(i.level == lv for i in issues)
    if issues:
        lines.append(f"Validation has {len(issues)} open item{'s' if len(issues) > 1 else ''}: {n('error')} error{'s' if n('error') != 1 else ''}, "
                     f"{n('fix')} automatic fix{'es' if n('fix') != 1 else ''} and {n('review')} to review.")
        for k, i in enumerate(issues[:3]):
            row = f" {_row_name(i.domain, d[i.domain][i.row])}" if i.row >= 0 else ""
            lines.append(f"{ORD[k]}: {i.domain}{row}. {i.message}")
    else:
        lines.append("Validation has no open items. The datasets are ready to export.")
    return lines
