"""Visual input: a vision model reads the protocol's schema figure, compares it with the datasets, and can build missing arms.

    png = render_page("protocol.pdf", 22)                    # a PDF page as an image (PyMuPDF)
    result = read_figure(study, png, ClaudeGenerator())      # Claude vision
    build_arms(study, result, "schema figure, page 22")      # arms the figure has and TA lacks
"""
from __future__ import annotations

import re

from .diagram import arm_list, diagram_svg, svg_to_png
from .generate import json_from
from .spec import CT, ISO_DUR, ct_fix

PROMPT = """You are an SDTM programmer checking a trial design against the protocol.
Image 1 is the study schema figure from the protocol. Image 2 is a diagram drawn automatically from the generated TA and TE datasets listed below.
1. Read image 1. List every arm and, in order, each element (period) a subject in that arm passes through, with its CDISC epoch (SCREENING, RUN-IN, TREATMENT, WASHOUT, FOLLOW-UP, EXTENSION) and any duration shown, as ISO 8601 (for example P2W) or "".
2. For each arm give the matching ARMCD below, or "". For each element give the matching ETCD from TE below, or "" if none fits; for those, suggest "new_etcd" of at most 8 characters.
3. Compare image 1 with the datasets and image 2. List each difference: missing or extra arms, elements or epochs, wrong order, durations that disagree. Use "error" for structure that is missing or wrong and "review" for anything to check.
Return only JSON: {{"figure":"one-sentence description","arms":[{{"arm":"","armcd":"","elements":[{{"element":"","etcd":"","new_etcd":"","epoch":"","duration":""}}]}}],"differences":[{{"severity":"error","text":""}}]}}

TA (arm: elements in order, [epoch]):
{ta}
TE:
{te}"""


def render_page(pdf, page: int, dpi: int = 144) -> bytes:
    """One page (1-based) of a PDF, as PNG bytes. `pdf` is a path, bytes or a file-like object."""
    import pymupdf

    if hasattr(pdf, "read"):
        pdf = pdf.read()
    doc = pymupdf.open(stream=pdf, filetype="pdf") if isinstance(pdf, (bytes, bytearray)) else pymupdf.open(pdf)
    if not 1 <= page <= doc.page_count:
        raise ValueError(f"Enter a page from 1 to {doc.page_count}.")
    return doc[page - 1].get_pixmap(dpi=dpi).tobytes("png")


def figure_pages(pdf, words=("schema", "study design", "figure")) -> list[int]:
    """Pages that probably hold the schema figure: a drawing or image plus a caption word. Saves the reviewer a search."""
    import pymupdf

    doc = pymupdf.open(pdf) if isinstance(pdf, str) else pymupdf.open(stream=pdf, filetype="pdf")
    hits = []
    for i, p in enumerate(doc):
        text = p.get_text().lower()
        if any(w in text for w in words) and (p.get_images() or len(p.get_drawings()) > 20):
            hits.append(i + 1)
    return hits


def vision_prompt(data: dict) -> str:
    ta = "\n".join(f"{a} ({next(r for r in data['TA'] if r.get('ARMCD') == a).get('ARM')}): "
                   + " > ".join(f"{r.get('ETCD')}[{r.get('EPOCH')}]" for r in sorted((r for r in data["TA"] if r.get("ARMCD") == a), key=lambda r: float(r.get("TAETORD") or 0)))
                   for a in arm_list(data))
    te = "\n".join(f"{r.get('ETCD')}: {r.get('ELEMENT')}" + (f" ({r['TEDUR']})" if r.get("TEDUR") else "") for r in data.get("TE", []))
    return PROMPT.format(ta=ta or "(no arms yet)", te=te or "(no elements yet)")


def read_figure(study, figure_png: bytes, generator) -> dict:
    """Send the figure and the generated diagram to the vision model. Returns {"figure", "arms", "differences"}."""
    images = [figure_png]
    d = diagram_svg(study.data)
    if d:
        images.append(svg_to_png(d["svg"]))
    out = json_from(generator(vision_prompt(study.data), images=images))
    out.setdefault("figure", "")
    out["arms"] = [a for a in out.get("arms") or [] if isinstance(a, dict)]
    out["differences"] = [x for x in out.get("differences") or [] if isinstance(x, dict)]
    return out


def new_arms(study, result: dict) -> list[dict]:
    """Arms in the figure that TA does not have."""
    have = set(arm_list(study.data))
    return [a for a in result.get("arms", []) if a.get("armcd") not in have and a.get("elements")]


def missing_elements(study, result: dict) -> list[dict]:
    """Elements the figure shows in arms TA has, but TE lacks. One entry per element with the arms it belongs to."""
    known, have, out = {r.get("ETCD") for r in study.data["TE"]}, set(arm_list(study.data)), {}
    for a in result.get("arms", []):
        for i, el in enumerate(a.get("elements") or []):
            if el.get("etcd") in known:
                continue
            code = _code(el.get("new_etcd") or el.get("element"))
            g = out.setdefault(code, {"etcd": code, "element": el.get("element") or code, "epoch": _epoch(el.get("epoch")),
                                      "tedur": el.get("duration") if ISO_DUR.match(el.get("duration") or "") else "", "arms": []})
            if a.get("armcd") in have:
                prev = (a["elements"][i - 1].get("etcd") if i else None)
                g["arms"].append({"armcd": a["armcd"], "after": prev, "first": i == 0})
    return list(out.values())


def _code(s, n=8):
    return re.sub(r"[^A-Z0-9]", "", str(s or "EL").upper())[:n] or "EL"


def _epoch(e):
    return (ct_fix(CT["EPOCH"], e or "") or e or "").upper()


def add_element(study, el: dict, alt: str) -> int:
    """Add an element to TE (if new) and to the listed arms in TA, after `after` (or first, or at the end). Returns rows added."""
    data, n = study.data, 0
    if not any(r.get("ETCD") == el["etcd"] for r in data["TE"]):
        study.add_row("TE", {"ETCD": el["etcd"], "ELEMENT": el.get("element") or el["etcd"], "TESTRL": el.get("testrl", ""),
                             "TEENRL": el.get("teenrl", ""), "TEDUR": el.get("tedur", ""), "alt": alt})
        study.log[-1]["action"] = f"Added from {alt}"
        n += 1
    for a in el.get("arms", []):
        rows = [r for r in data["TA"] if r.get("ARMCD") == a["armcd"]]
        if not rows or any(r.get("ETCD") == el["etcd"] for r in rows):
            continue
        rows.sort(key=lambda r: float(r.get("TAETORD") or 0))
        if a.get("first"):
            pos = data["TA"].index(rows[0])
        else:
            prev = next((r for r in rows if a.get("after") and r.get("ETCD") == a["after"]), rows[-1])
            pos = data["TA"].index(prev) + 1
        data["TA"].insert(pos, {"ARMCD": a["armcd"], "ARM": rows[0].get("ARM", ""), "TAETORD": 0, "ETCD": el["etcd"], "ELEMENT": el.get("element", ""),
                                "TABRANCH": "", "TATRANS": "", "EPOCH": el.get("epoch", ""), "src": "", "alt": alt})
        k = 0
        for r in data["TA"]:
            if r.get("ARMCD") == a["armcd"]:
                k += 1
                r["TAETORD"] = k
        study._log(f"Added from {alt}", "TA", pos, "ETCD", "", el["etcd"])
        n += 1
    study._forget("TA")
    study._forget("TE")
    return n


def build_arms(study, result: dict, alt: str = "schema figure") -> int:
    """Create the arms the figure shows and TA lacks, with any elements TE lacks. The rows cite `alt` and are marked for review."""
    data, used, made = study.data, set(arm_list(study.data)), 0
    arms = new_arms(study, result)
    total = len(arms) + len(used)
    for a in arms:
        code, k = re.sub(r"^_|_$", "", re.sub(r"[^A-Za-z0-9]+", "_", str(a.get("armcd") or a.get("arm") or "ARM")))[:20] or "ARM", 2
        while code in used:
            code = f"{code[:18]}_{k}"
            k += 1
        used.add(code)
        els = a.get("elements") or []
        first_trt = next((i for i, el in enumerate(els) if "TREATMENT" in str(el.get("epoch", "")).upper()), -1)
        for i, el in enumerate(els):
            known = {r.get("ETCD") for r in data["TE"]}
            etcd = el["etcd"] if el.get("etcd") in known else _code(el.get("new_etcd") or el.get("etcd") or el.get("element"))
            if etcd not in known:
                dur = el.get("duration") if ISO_DUR.match(el.get("duration") or "") else ""
                study.add_row("TE", {"ETCD": etcd, "ELEMENT": el.get("element") or etcd, "TEDUR": dur, "alt": alt})
                study.log[-1]["action"] = f"Added from {alt}"
            branch = f"Randomized to {a.get('arm') or code}" if first_trt > 0 and i == first_trt - 1 and total > 1 else ""
            study.add_row("TA", {"ARMCD": code, "ARM": a.get("arm") or code, "TAETORD": i + 1, "ETCD": etcd, "ELEMENT": el.get("element") or etcd,
                                 "TABRANCH": branch, "EPOCH": _epoch(el.get("epoch")), "alt": alt})
            study.log[-1]["action"] = f"Added from {alt}"
        made += 1
    study._forget("TA")
    study._forget("TE")
    return made
