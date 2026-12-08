"""Command line runner: protocol PDF in, SDTM Trial Design datasets and a validation report out.

    python cli.py protocol.pdf --out output/            # calls Claude (needs ANTHROPIC_API_KEY)
    python cli.py protocol.pdf --pages 1-15 --format xpt
    python cli.py protocol.pdf --replay answer.json     # offline: use a saved model answer
    python cli.py protocol.txt --format xlsx            # protocol text instead of a PDF
"""
import argparse
import logging
import sys
from pathlib import Path

from tdb import ClaudeGenerator, ReplayGenerator, Study, extract_pdf, generate
from tdb.protocol import Protocol
from tdb.versions import DEFAULT_VERSION, list_versions


def main(argv=None):
    ap = argparse.ArgumentParser(description="Draft SDTM TS, TA, TE, TV and TI from a protocol PDF (or a .txt of its text).")
    ap.add_argument("pdf", help="protocol .pdf, or a .txt file holding the protocol text")
    ap.add_argument("--pages", default="", help="pages to read, such as 1-15,20 (default: all)")
    ap.add_argument("--out", default="output", help="output folder")
    ap.add_argument("--format", choices=["csv", "xpt", "xlsx"], default="csv")
    ap.add_argument("--model", default=None, help="Claude model (default claude-opus-5-5, or TDB_MODEL)")
    ap.add_argument("--replay", default=None, help="saved JSON answer to use instead of calling a model")
    ap.add_argument("--fix", action="store_true", help="apply all safe automatic fixes before export")
    ap.add_argument("--sdtmig", default=DEFAULT_VERSION, choices=list_versions(), help="target SDTMIG version (default %(default)s)")
    ap.add_argument("--ct", default="", help="Controlled Terminology package date, such as 2024-03-29")
    a = ap.parse_args(argv)
    logging.getLogger("pdfminer").setLevel(logging.ERROR)

    if a.pdf.lower().endswith(".txt"):
        protocol = Protocol(Path(a.pdf).read_text(encoding="utf-8"), Path(a.pdf).name)
    else:
        protocol = extract_pdf(a.pdf, a.pages)
    print(f"Read {len(protocol.text):,} characters, {len(protocol.sections)} sections from {protocol.label}")
    gen = ReplayGenerator(a.replay) if a.replay else ClaudeGenerator(model=a.model)
    study = Study(protocol, generate(protocol.text, gen), a.sdtmig, a.ct)
    print(f"Target: SDTMIG {study.version} (SDTM {study.profile['sdtm']}), CT {a.ct or 'not set'}")
    if a.fix:
        print(f"Applied {study.apply_all_fixes()} automatic fixes")

    m = study.metrics()
    print(f"{m['rows']} rows | traceability {m['traceability']:.0%} ({m['traced']}/{m['valued']}) | "
          f"terminology {m['ct_compliance']:.0%} | completeness {m['completeness']}/{m['required']} | "
          f"{m['errors']} errors, {m['fixable']} fixable, {m['review']} for review")
    for i in study.issues():
        print(f"  [{i.level.upper():6}] {i.domain}{'' if i.row < 0 else ' row ' + str(i.row + 1)}: {i.message}\n           Solution: {i.solution}")

    for note in study.version_notes():
        print("  note:", note)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    name = "trial_design.xlsx" if a.format == "xlsx" else f"trial_design_{a.format}.zip"
    (out / name).write_bytes(study.xlsx_bytes() if a.format == "xlsx" else study.zip_bytes(a.format))
    (out / "session.json").write_text(study.to_json(), encoding="utf-8")
    print(f"Wrote {out / name} and {out / 'session.json'} (open the session in the Streamlit app to review)")
    return 1 if m["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
