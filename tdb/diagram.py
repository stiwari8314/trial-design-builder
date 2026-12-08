"""Visual output: a trial design diagram (arms x epochs x elements) drawn as SVG from TA and TE.

The diagram is drawn the way protocol schema figures are, so a reviewer, or a vision model, can put the two side by side.
"""
from __future__ import annotations

import re
from html import escape

FILLS = ["#dce6fb", "#dff1e6", "#fbe9d4", "#ebe1f6", "#fbdfdc", "#d9eff1", "#f1edd3"]
PAPER, INK, MUTED, LINE, ACCENT = "#ffffff", "#16202c", "#5a6676", "#8d99a8", "#2c4fc4"


def iso_days(v) -> int | None:
    m = re.match(r"^P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)W)?(?:(\d+)D)?$", str(v or ""))
    if not m or m.group(0) == "P":
        return None
    y, mo, w, d = (int(x or 0) for x in m.groups())
    return y * 365 + mo * 30 + w * 7 + d


def arm_list(data: dict) -> list[str]:
    return list(dict.fromkeys(r.get("ARMCD") for r in data.get("TA", []) if r.get("ARMCD")))


def _order(r):
    try:
        return float(r.get("TAETORD") or 0)
    except (TypeError, ValueError):
        return 0


def diagram_svg(data: dict) -> dict | None:
    """Return {"svg", "arms", "epochs", "elements"}, or None when TA has no rows."""
    arms = arm_list(data)
    if not arms:
        return None
    ta, te = data.get("TA", []), data.get("TE", [])
    seqs = [sorted((r for r in ta if r.get("ARMCD") == a), key=_order) for a in arms]
    epochs: list[str] = []
    for seq in seqs:  # merge each arm's epoch order into one sequence
        prev = -1
        for r in seq:
            e = r.get("EPOCH") or "NO EPOCH"
            if e not in epochs:
                epochs.insert(prev + 1, e)
            prev = max(prev, epochs.index(e))
    cell = lambda ai, e: [r for r in seqs[ai] if (r.get("EPOCH") or "NO EPOCH") == e]
    etcds = list(dict.fromkeys([r.get("ETCD") for r in te] + [r.get("ETCD") for r in ta]))
    fill = lambda c: FILLS[max(0, etcds.index(c) if c in etcds else 0) % len(FILLS)]
    te_of = lambda c: next((r for r in te if r.get("ETCD") == c), None)

    W, LX, GUT, HEAD, RH, GAP = 780, 146, 10, 30, 38, 10
    H = HEAD + len(arms) * (RH + GAP) + 26
    short = lambda e: not re.search("TREATMENT|EXTENSION", e)
    wts = [max([1 if short(e) else 3] + [len(cell(ai, e)) * 1.3 for ai in range(len(arms))]) for e in epochs]
    free, tot = W - LX - 6 - GUT * (len(epochs) - 1), sum(wts)
    xs, x = [], LX
    for w in wts:
        cw = free * w / tot
        xs.append((x, cw))
        x += cw + GUT
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="Helvetica, Arial, sans-serif" '
         f'font-size="11.5" role="img" aria-label="Trial design diagram: {len(arms)} arms across {len(epochs)} epochs">',
         f'<rect width="{W}" height="{H}" fill="{PAPER}"/>']
    for k, e in enumerate(epochs):
        o.append(f'<text x="{xs[k][0] + xs[k][1] / 2:.1f}" y="18" text-anchor="middle" font-weight="600" font-size="10.5" fill="{ACCENT}">{escape(e)}</text>')
    row_y = lambda ai: HEAD + ai * (RH + GAP)
    for ai, a in enumerate(arms):
        nm = seqs[ai][0].get("ARM") or a
        label = nm if len(nm) <= 21 else nm[:20] + "…"
        o.append(f'<text x="4" y="{row_y(ai) + RH / 2 + 4}" font-weight="600" font-size="11" fill="{INK}"><title>{escape(nm)} ({escape(a)})</title>{escape(label)}</text>')

    def box(bx, by, bw, bh, r):
        t = te_of(r.get("ETCD"))
        name = r.get("ELEMENT") or (t or {}).get("ELEMENT") or r.get("ETCD")
        full = f"{name} ({r.get('ETCD')})"
        label = full if len(full) * 6.1 < bw - 8 else r.get("ETCD", "") if len(r.get("ETCD", "")) * 6.1 < bw - 6 else ""
        dur = f" · {t['TEDUR']}" if t and t.get("TEDUR") else ""
        o.append(f'<g><title>{escape(full)}{escape(dur)}</title><rect x="{bx:.1f}" y="{by}" width="{bw:.1f}" height="{bh}" rx="5" fill="{fill(r.get("ETCD"))}" stroke="{LINE}"/>'
                 + (f'<text x="{bx + bw / 2:.1f}" y="{by + bh / 2 + 4}" text-anchor="middle" fill="{INK}">{escape(label)}</text>' if label else "") + "</g>")

    for k, e in enumerate(epochs):
        cx, cw = xs[k]
        ai = 0
        while ai < len(arms):
            c = cell(ai, e)
            if len(c) == 1:  # merge the same element across neighbouring arms
                bj = ai
                while bj + 1 < len(arms):
                    n = cell(bj + 1, e)
                    if len(n) == 1 and n[0].get("ETCD") == c[0].get("ETCD"):
                        bj += 1
                    else:
                        break
                box(cx, row_y(ai), cw, row_y(bj) + RH - row_y(ai), c[0])
                ai = bj + 1
                continue
            if len(c) > 1:  # several elements in one epoch: widths follow TEDUR
                d = [iso_days((te_of(r.get("ETCD")) or {}).get("TEDUR")) for r in c]
                known = [v for v in d if v is not None]
                unk = max(known) * 0.25 if known else 1
                ws = [v if v is not None else unk for v in d]
                bx = cx
                for j, r in enumerate(c):
                    bw = (cw - 4 * (len(c) - 1)) * ws[j] / sum(ws)
                    box(bx, row_y(ai), bw, RH, r)
                    bx += bw + 4
            ai += 1
    br = next((r for r in ta if str(r.get("TABRANCH") or "").strip()), None)
    bk = epochs.index(br.get("EPOCH") or "NO EPOCH") if br else -1
    if 0 <= bk < len(epochs) - 1:  # R marks randomization
        rx, by = xs[bk][0] + xs[bk][1] + GUT / 2, HEAD + len(arms) * (RH + GAP) - GAP
        o.append(f'<line x1="{rx:.1f}" y1="{HEAD - 4}" x2="{rx:.1f}" y2="{by + 4}" stroke-dasharray="3 3" stroke="{MUTED}"/>'
                 f'<circle cx="{rx:.1f}" cy="{by + 13}" r="9" fill="{PAPER}" stroke="{MUTED}"/>'
                 f'<text x="{rx:.1f}" y="{by + 17}" text-anchor="middle" font-weight="700" font-size="10.5" fill="{INK}">R</text>')
    o.append("</svg>")
    return {"svg": "".join(o), "arms": len(arms), "epochs": len(epochs), "elements": len(etcds)}


def svg_to_png(svg: str, dpi: int = 144) -> bytes:
    """Rasterize an SVG with PyMuPDF, for sending to a vision model or putting in a document."""
    import pymupdf

    doc = pymupdf.open(stream=svg.encode("utf-8"), filetype="svg")
    return doc[0].get_pixmap(dpi=dpi).tobytes("png")
