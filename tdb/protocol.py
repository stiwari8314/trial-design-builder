"""Protocol text: PDF extraction, line model and source lookup (traceability)."""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

HEAD_RE = re.compile(r"^(\d+(\.\d+)*\.?|[IVX]+\.|Section \d+[:.]?|Appendix [A-Z0-9]+[:.]?)\s+\S")
BULLET_RE = re.compile(r"^([•▪◦●○■□\-–*]|\(?[a-z0-9]{1,3}\s?[.)])\s+", re.I)
PAGE_NUM_RE = re.compile(r"^(page\s*)?\d+(\s*(of|/)\s*\d+)?$", re.I)
TITLE_HEAD_RE = re.compile(r"^[A-Z][A-Za-z&,/ -]*[A-Za-z]$")
STOP = {"the", "and", "for", "with", "will", "from", "this", "that", "are", "was"}


def norm(s) -> str:
    s = str(s or "").replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", s).strip().lower()


@dataclass
class Line:
    i: int          # line number in the protocol text
    kind: str       # h3 (heading), li (list item), p (paragraph), blank
    text: str
    page: int | None = None
    section: str = ""


@dataclass
class Match:
    line: Line
    loose: bool     # True when the quote matched only after removing all spacing (PDF word-splitting artifacts)


class Protocol:
    """Protocol text in the light Markdown the generator sees: '# ' headings, '- ' list items, one paragraph per line."""

    def __init__(self, text: str, label: str = "protocol", pages: list[int | None] | None = None):
        self.text, self.label = text, label
        self.lines: list[Line] = []
        section = ""
        for i, raw in enumerate(text.split("\n")):
            t = raw.strip()
            if t.startswith("# "):
                kind, t = "h3", t[2:]
                section = t
            elif t.startswith("- "):
                kind, t = "li", t[2:]
            else:
                kind = "p" if t else "blank"
            page = pages[i] if pages and i < len(pages) else None
            self.lines.append(Line(i, kind, t, page, section))

    @property
    def sections(self) -> list[str]:
        return [l.text for l in self.lines if l.kind == "h3"]

    def find_source(self, quote: str) -> Match | None:
        """Where a quote appears verbatim (ignoring case and spacing). None means it may be invented."""
        q = norm(quote)
        if not q:
            return None
        for l in self.lines:
            if q in norm(l.text):
                return Match(l, False)
        tight = re.sub(r"\s+", "", q)
        if len(tight) < 12:
            return None
        for l in self.lines:
            if tight in re.sub(r"\s+", "", norm(l.text)):
                return Match(l, True)
        return None

    def suggest_source(self, row: dict) -> str | None:
        """The protocol sentence that shares the most content words with a row (used as a quick-fix suggestion)."""
        words = lambda t: {w for w in re.findall(r"[a-z0-9]+", norm(t)) if len(w) > 2 and w not in STOP}
        target = words(" ".join(str(v) for k, v in row.items() if k not in ("TSPARM", "TSSEQ")))
        best, score = None, 0.0
        for l in self.lines:
            if l.kind not in ("p", "li"):
                continue
            w = words(l.text)
            s = len(target & w)
            sc = s / math.sqrt(len(w) or 1)
            if s >= 2 and sc > score:
                best, score = l.text, sc
        return best


def _title_head(text: str, right: float, max_right: float) -> bool:
    w = text.split(" ")
    return (len(w) <= 7 and right < max_right * 0.85 and bool(TITLE_HEAD_RE.match(text))
            and all(len(x) <= 3 or x[0].isupper() or x[0] == "&" for x in w))


def _page_items(page):
    """A page's text lines (outside tables) and its real tables."""
    tables = [t for t in page.find_tables() if _real_table(t)]
    boxes = [t.bbox for t in tables]
    in_table = lambda l: any(b[1] - 1 <= l["top"] <= b[3] + 1 and l["x0"] >= b[0] - 1 for b in boxes)
    raw = [l for l in page.extract_text_lines(return_chars=False) if l["text"].strip() and not in_table(l)]
    return [l for l in raw if not PAGE_NUM_RE.match(l["text"].strip())], tables


def _page_lines(raw, tables, left: float, max_right: float) -> list[str]:
    """Group text lines into headings, list items and paragraphs; tables become '- a | b | c' rows in reading order."""
    blocks = [(l["top"], "line", l) for l in raw] + [(t.bbox[1], "table", t) for t in tables]
    out, cur, prev = [], None, None
    for _, kind, l in sorted(blocks, key=lambda x: x[0]):
        if kind == "table":
            rows = [[re.sub(r"\s+", " ", c or "").strip() for c in r] for r in l.extract()]
            keep = [k for k in range(len(rows[0])) if any(k < len(r) and r[k] for r in rows)]
            rows = [[r[k] if k < len(r) else "" for k in keep] for r in rows if any(r)]
            out.append("Table: " + " | ".join(rows[0]))
            out += ["- " + " | ".join(r) for r in rows[1:]]
            cur, prev = None, None
            continue
        text = re.sub(r"\s+", " ", l["text"]).strip()
        h = l["bottom"] - l["top"] or 10
        prev_short = prev is not None and prev["x1"] < max_right * 0.85
        gap = l["top"] - prev["bottom"] if prev else 0
        wraps = prev is not None and gap <= h * 0.8 and not re.search(r"[.;:!?]$", prev["text"].strip())  # continues the line above
        is_head = not wraps and l["x1"] < max_right * 0.85 and (
            (HEAD_RE.match(text) and len(text) < 90 and not re.search(r"[.;,]$", text)) or _title_head(text, l["x1"], max_right))
        centered = l["x0"] - left > 30 and abs((l["x0"] - left) - (max_right - l["x1"])) < 20
        ended = prev is not None and re.search(r"[.;]$", prev["text"].strip()) is not None
        in_list = cur is not None and cur["bullet"] and abs(prev["x0"] - l["x0"]) <= 2 and ended  # next item after a full-width one
        starts = prev is None or prev_short or abs(prev["x0"] - l["x0"]) > 2 or gap > h * 0.8 or in_list
        is_bullet = bool(BULLET_RE.match(text)) or (l["x0"] > left + 8 and not centered and starts and not is_head)  # graphic bullets leave only the indent
        if is_head:
            cur = None
            out.append("# " + text)
        elif cur is None or is_bullet or prev_short or gap > h * 0.8 or cur["text"].endswith(":"):
            cur = {"text": BULLET_RE.sub("", text) if BULLET_RE.match(text) else text, "bullet": is_bullet}
            out.append(cur)
        elif cur["text"].endswith("-"):
            cur["text"] = cur["text"][:-1] + text if text[:1].islower() else cur["text"] + text  # "treat-ment" vs "Two-Sequence"
        else:
            cur["text"] += " " + text
        prev = l
    return [x if isinstance(x, str) else ("- " if x["bullet"] else "") + x["text"] for x in out]


def _real_table(t) -> bool:
    """pdfplumber also reports boxed text as tables; keep grids with short cells in at least two filled columns."""
    rows = [r for r in t.extract() if any((c or "").strip() for c in r)]
    if len(rows) < 2:
        return False
    filled = lambda k: sum(1 for r in rows if k < len(r) and (r[k] or "").strip()) / len(rows)
    cols = [k for k in range(len(rows[0])) if filled(k) >= 0.6]
    cells = [(r[k] or "").strip() for r in rows for k in cols if k < len(r)]
    return len(cols) >= 2 and sum(map(len, cells)) / max(1, len(cells)) < 60


def parse_pages(spec: str | None, n: int) -> list[int]:
    """'1-5, 9' -> [1, 2, 3, 4, 5, 9]. Empty or 'all' means every page."""
    spec = (spec or "").strip().lower()
    if not spec or spec == "all":
        return list(range(1, n + 1))
    pages = set()
    for part in spec.split(","):
        m = re.match(r"^\s*(\d+)(?:\s*-\s*(\d+))?\s*$", part)
        if not m:
            raise ValueError(f'"{part.strip()}" is not a page or range. Use something like 1-12, 20.')
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        pages.update(range(max(1, min(a, b)), min(n, max(a, b)) + 1))
    if not pages:
        raise ValueError(f"No pages in that range. This PDF has {n} pages.")
    return sorted(pages)


def extract_pdf(path_or_file, pages: str | None = None, max_chars: int = 120_000) -> Protocol:
    """Read a protocol PDF into a Protocol. Running headers and footers repeated on most pages are removed."""
    import pdfplumber

    with pdfplumber.open(path_or_file) as pdf:
        nums = parse_pages(pages, len(pdf.pages))
        items = [(n, *_page_items(pdf.pages[n - 1])) for n in nums]
    all_lines = [l for _, raw, _ in items for l in raw]
    left = Counter(round(l["x0"]) for l in all_lines).most_common(1)[0][0] if all_lines else 0
    max_right = max((l["x1"] for l in all_lines), default=0)
    per = [(n, _page_lines(raw, tables, left, max_right)) for n, raw, tables in items]
    seen = Counter(l for _, ls in per for l in set(ls))
    repeated = lambda l: len(per) >= 3 and len(l) < 120 and seen[l] >= max(3, len(per) / 2)
    lines, page_of = [], []
    for n, ls in per:
        for l in ls:
            if not repeated(l):
                lines.append(l)
                page_of.append(n)
    text = "\n".join(lines)
    if len(re.sub(r"\s", "", text)) < 200:
        raise ValueError("Almost no text was found. The PDF may be scanned images; run OCR on it first.")
    if len(text) > max_chars:
        text = text[:max_chars]
    name = getattr(path_or_file, "name", str(path_or_file))
    label = f"{name.split('/')[-1]} · " + ("all pages" if not pages or pages.strip().lower() == "all" else f"pages {pages}")
    return Protocol(text, label, page_of)
