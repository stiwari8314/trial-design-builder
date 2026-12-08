"""Rebuild tdb/profiles/ from the CDISC Library API (official, machine-readable SDTMIG metadata).

    export CDISC_API_KEY=...          # free account at library.cdisc.org
    python tools/build_profiles.py 3-2 3-3 3-4

Each version's TS, TA, TE, TV and TI variables (order, label, core, type) replace the built-in profile.
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

BASE = "https://api.library.cdisc.org/api/mdr/sdtmig/{ver}/datasets/{ds}"
SDTM_FOR = {"3-1-2": "1.2", "3-1-3": "1.3", "3-2": "1.4", "3-3": "1.7", "3-4": "2.0"}
OUT = Path(__file__).resolve().parent.parent / "tdb" / "profiles"


def get(url, key):
    req = urllib.request.Request(url, headers={"api-key": key, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def main(versions):
    key = os.environ.get("CDISC_API_KEY")
    if not key:
        sys.exit("Set CDISC_API_KEY (from your CDISC Library account) first.")
    for ver in versions:
        datasets = {}
        for ds in ("TS", "TA", "TE", "TV", "TI"):
            meta = get(BASE.format(ver=ver, ds=ds), key)
            rows = sorted(meta.get("datasetVariables", []), key=lambda v: int(v.get("ordinal", 0)))
            datasets[ds] = [{"name": v["name"], "label": v.get("label", v["name"]), "core": v.get("core", "Perm"),
                             "type": "Num" if v.get("simpleDatatype") == "Num" else "Char"} for v in rows]
        dotted = ver.replace("-", ".")
        old = OUT / f"sdtmig_{ver.replace('-', '_')}.json"
        other = json.loads(old.read_text())["other_trial_design"] if old.exists() else []
        prof = {"sdtmig": dotted, "sdtm": SDTM_FOR.get(ver, ""), "source": "CDISC Library API", "datasets": datasets, "other_trial_design": other}
        old.write_text(json.dumps(prof, indent=1), encoding="utf-8")
        print(f"SDTMIG {dotted}: " + ", ".join(f"{d} {len(v)} vars" for d, v in datasets.items()))


if __name__ == "__main__":
    main(sys.argv[1:] or ["3-2", "3-3", "3-4"])
