"""SDTMIG version profiles: which variables each version has, their core status and labels.

The datasets are built once in an internal model (the union of variables). A profile decides what is exported and
which version-specific checks run, so the same study can be exported for SDTMIG 3.1.2 through 3.4.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from .spec import CT

PROFILE_DIR = Path(__file__).parent / "profiles"
DEFAULT_VERSION = "3.4"
SYSTEM_VARS = {"STUDYID", "DOMAIN", "TSSEQ"}  # filled by the tool, never by the protocol


def list_versions() -> list[str]:
    vers = [json.loads(p.read_text())["sdtmig"] for p in PROFILE_DIR.glob("sdtmig_*.json")]
    return sorted(vers, key=lambda v: [int(x) for x in v.split(".")])


@lru_cache
def load_profile(version: str) -> dict:
    path = PROFILE_DIR / f"sdtmig_{version.replace('.', '_')}.json"
    if not path.exists():
        raise ValueError(f"No profile for SDTMIG {version}. Available: {', '.join(list_versions())}")
    p = json.loads(path.read_text())
    p["vars"] = {d: {v["name"]: v for v in vs} for d, vs in p["datasets"].items()}
    return p


def split_200(text: str, width: int = 200) -> list[str]:
    """Split text into pieces of at most width characters, breaking at a space where possible."""
    parts = []
    while len(text) > width:
        cut = text.rfind(" ", 0, width + 1)
        cut = cut if cut > width // 2 else width
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    return parts + [text]


def derived_ts(data: dict, profile: dict, ct_version: str = "") -> list[dict]:
    """TS rows as exported: reference terminology filled in, plus SDTMVER and SDTIGVER rows recording the target version."""
    rows = []
    for r in data["TS"]:
        r = dict(r)
        if len(str(r.get("TSVAL") or "")) > 200:  # SDTMIG: TSVAL holds 200 characters; the rest goes in TSVAL1, TSVAL2...
            parts = split_200(str(r["TSVAL"]))
            r["TSVAL"] = parts[0]
            for n, part in enumerate(parts[1:], 1):
                r[f"TSVAL{n}"] = part
        if "TSVCDREF" in profile["vars"]["TS"] and not r.get("TSVCDREF") and r.get("TSVAL"):
            if r.get("TSPARMCD") in CT:
                r["TSVCDREF"], r["TSVCDVER"] = "CDISC CT", r.get("TSVCDVER") or ct_version
            elif r.get("TSPARMCD") in ("LENGTH", "AGEMIN", "AGEMAX"):
                r["TSVCDREF"] = "ISO 8601"
        rows.append(r)
    have = {r.get("TSPARMCD") for r in rows}
    for code, name, val in (("SDTMVER", "SDTM Version", profile["sdtm"]), ("SDTIGVER", "SDTM IG Version", profile["sdtmig"])):
        if code not in have and val:
            rows.append({"TSPARMCD": code, "TSPARM": name, "TSVAL": val, "src": "(added by the tool for the selected version)"})
    seen = {}
    for r in rows:
        seen[r.get("TSPARMCD")] = seen.get(r.get("TSPARMCD"), 0) + 1
        r["TSSEQ"] = seen[r.get("TSPARMCD")]
    return rows


def conform(d: str, rows: list[dict], studyid: str, profile: dict) -> tuple[list[str], list[dict], list[str]]:
    """Columns, rows and notes for one dataset in the profile's version. Perm variables with no values are left out."""
    spec = profile["datasets"][d]
    filled = lambda name: any(str(r.get(name, "") or "").strip() for r in rows)
    cols = [v["name"] for v in spec if v["core"] in ("Req", "Exp") or v["name"] in SYSTEM_VARS or filled(v["name"])]
    out = [{c: (studyid if c == "STUDYID" else d if c == "DOMAIN" else r.get(c, "")) for c in cols} for r in rows]
    dropped = sorted({k for r in rows for k, v in r.items() if k != "src" and str(v or "").strip() and k not in profile["vars"][d]})
    notes = [f"{d}.{k} is not in SDTMIG {profile['sdtmig']} and was left out." for k in dropped]
    return cols, out, notes


def version_checks(data: dict, profile: dict, ct_version: str = ""):
    """Issues that depend on the version: required variables left empty, values the version cannot hold, expected codes missing."""
    from .validate import Issue

    ver, issues = profile["sdtmig"], []
    for d, vars_ in profile["vars"].items():
        req = [n for n, v in vars_.items() if v["core"] == "Req" and n not in SYSTEM_VARS]
        for i, r in enumerate(data.get(d, [])):
            for n in req:
                if str(r.get(n, "") or "").strip():
                    continue
                if d == "TS" and n == "TSVAL" and r.get("TSVALNF"):
                    issues.append(Issue("error", d, i, f"SDTMIG {ver} has no TSVALNF, so TSVAL is required: {r.get('TSPARMCD')} has only the null flavor {r['TSVALNF']}.",
                                        action={"type": "edit", "field": "TSVAL"},
                                        solution="Enter the value the protocol gives, or delete the row if the parameter does not apply. Later versions (3.1.3+) keep the null flavor instead."))
                else:
                    issues.append(Issue("error", d, i, f"{n} is Required in SDTMIG {ver} but is empty.", action={"type": "edit", "field": n},
                                        solution=f"Fill {n} from the protocol. Required variables cannot be null in any row."))
    if "TSVALCD" in profile["vars"]["TS"]:
        n = sum(1 for r in data["TS"] if r.get("TSPARMCD") in CT and r.get("TSVAL") and not r.get("TSVALCD"))
        if n:
            issues.append(Issue("review", "TS", -1, f"TSVALCD is Expected in SDTMIG {ver} and is empty for {n} coded values.",
                                solution="Add the NCI C-codes for the coded values from the CT package, or mark this reviewed to export them blank."))
        if not ct_version:
            issues.append(Issue("review", "TS", -1, "No Controlled Terminology version is set, so TSVCDVER will be blank.",
                                solution="Enter the CT package date the study uses (for example 2024-03-29) in the version settings."))
    return issues
