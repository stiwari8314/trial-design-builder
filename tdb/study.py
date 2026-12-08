"""A study being built: protocol, datasets, review sign-offs and the change log, with fixes and exports."""
from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import datetime, timezone

import pandas as pd

from .protocol import Protocol
from .spec import CT, DOMAINS, NUM_FIELDS, ORDER, PARM_NAMES, REQ_TS
from .validate import LEVELS, Issue, validate
from .versions import DEFAULT_VERSION, conform, derived_ts, load_profile, version_checks

LABELS = {
    "STUDYID": "Study Identifier", "DOMAIN": "Domain Abbreviation", "TSSEQ": "Sequence Number", "TSPARMCD": "Trial Summary Parameter Short Name",
    "TSPARM": "Trial Summary Parameter", "TSVAL": "Parameter Value", "TSVALNF": "Parameter Null Flavor", "ARMCD": "Planned Arm Code",
    "ARM": "Description of Planned Arm", "TAETORD": "Planned Order of Element within Arm", "ETCD": "Element Code", "ELEMENT": "Description of Element",
    "TABRANCH": "Branch", "EPOCH": "Epoch", "TESTRL": "Rule for Start of Element", "TEENRL": "Rule for End of Element", "TEDUR": "Planned Duration of Element",
    "VISITNUM": "Visit Number", "VISIT": "Visit Name", "VISITDY": "Planned Study Day of Visit", "TVSTRL": "Visit Start Rule",
    "IETESTCD": "Incl/Excl Criterion Short Name", "IETEST": "Inclusion/Exclusion Criterion", "IECAT": "Inclusion/Exclusion Category",
}


def _row_name(d, r):
    if not r:
        return ""
    return {"TS": lambda: f"{r.get('TSPARMCD')}" + (f" #{r.get('TSSEQ')}" if int(r.get("TSSEQ") or 1) > 1 else ""),
            "TA": lambda: f"{r.get('ARMCD')} / {r.get('TAETORD')}", "TE": lambda: r.get("ETCD"),
            "TV": lambda: r.get("VISIT"), "TI": lambda: r.get("IETESTCD")}[d]()


class Study:
    def __init__(self, protocol: Protocol, data: dict, version: str = DEFAULT_VERSION, ct_version: str = ""):
        self.protocol, self.data = protocol, data
        self.version, self.ct_version = version, ct_version
        self.reviewed: set[str] = set()
        self.log: list[dict] = []
        self._seq()

    # ---------- state ----------
    def _seq(self):
        seen = {}
        for r in self.data["TS"]:
            seen[r.get("TSPARMCD")] = seen.get(r.get("TSPARMCD"), 0) + 1
            r["TSSEQ"] = seen[r.get("TSPARMCD")]

    @property
    def profile(self) -> dict:
        return load_profile(self.version)

    def set_version(self, version: str, ct_version: str | None = None):
        load_profile(version)  # raises for an unknown version
        if version != self.version:
            self._log("Changed SDTMIG version", "TS", -1, "SDTMIG", self.version, version)
            self.version = version
        if ct_version is not None and ct_version != self.ct_version:
            self._log("Changed CT version", "TS", -1, "CT", self.ct_version, ct_version)
            self.ct_version = ct_version

    def issues(self) -> list[Issue]:
        self._seq()
        extra = version_checks(self.data, self.profile, self.ct_version)
        for x in extra:
            if x.level == "review" and x.key in self.reviewed:
                x.level, x.solution = "signed", "Signed off by a reviewer."
        return sorted(validate(self.data, self.protocol, self.reviewed) + extra, key=lambda x: LEVELS[x.level])

    def open_issues(self) -> list[Issue]:
        return [i for i in self.issues() if i.level != "signed"]

    def row_status(self, d: str, i: int, issues=None) -> str:
        mine = [x.level for x in (issues or self.issues()) if x.domain == d and x.row == i]
        return next((lv for lv in ("error", "fix", "review", "signed") if lv in mine), "pass")

    def metrics(self) -> dict:
        valued = [(d, r) for d in ORDER for r in self.data[d] if not (d == "TS" and not r.get("TSVAL"))]
        traced = sum(1 for d, r in valued if r.get("src") and self.protocol.find_source(r["src"]))
        coded = [(r.get("TSVAL"), CT[r["TSPARMCD"]]) for r in self.data["TS"] if r.get("TSPARMCD") in CT and r.get("TSVAL")]
        coded += [(r.get("EPOCH"), CT["EPOCH"]) for r in self.data["TA"] if r.get("EPOCH")] + [(r.get("IECAT"), CT["IECAT"]) for r in self.data["TI"]]
        have = {r.get("TSPARMCD") for r in self.data["TS"] if r.get("TSVAL") or r.get("TSVALNF")}
        issues = self.issues()
        return {
            "rows": sum(len(self.data[d]) for d in ORDER),
            "traceability": traced / len(valued) if valued else 0, "traced": traced, "valued": len(valued),
            "other_source": sum(1 for d, r in valued if not r.get("src") and r.get("alt")),
            "ct_compliance": sum(v in c for v, c in coded) / len(coded) if coded else 1, "coded": len(coded),
            "completeness": sum(p in have for p in REQ_TS), "required": len(REQ_TS),
            "errors": sum(i.level == "error" for i in issues), "fixable": sum(i.level == "fix" for i in issues),
            "review": sum(i.level == "review" for i in issues), "signed": sum(i.level == "signed" for i in issues),
        }

    # ---------- changes (all logged) ----------
    def _log(self, action, d, i, field="", old="", new=""):
        row = self.data[d][i] if 0 <= i < len(self.data[d]) else None
        self.log.append({"timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"), "action": action,
                         "row": f"{d} row {i + 1} ({_row_name(d, row)})" if row else d, "field": field, "from": "" if old is None else old, "to": "" if new is None else new})

    def _forget(self, d):
        self.reviewed = {k for k in self.reviewed if not k.startswith(d + "|")}

    def edit_row(self, d: str, i: int, changes: dict):
        for k, v in changes.items():
            if k in NUM_FIELDS and v not in ("", None):
                v = int(v) if float(v).is_integer() else float(v)
            old = self.data[d][i].get(k, "")
            if str(old) != str(v):
                self.data[d][i][k] = v
                self._log("Edited", d, i, k, old, v)

    def add_row(self, d: str, row: dict | None = None) -> int:
        self.data[d].append({c: "" for c in DOMAINS[d]["cols"]} | {"src": ""} | (row or {}))
        i = len(self.data[d]) - 1
        self._log("Added row", d, i)
        return i

    def delete_row(self, d: str, i: int):
        self._log("Deleted row", d, i, "", _row_name(d, self.data[d][i]), "")
        del self.data[d][i]
        self._forget(d)

    def sign(self, issue: Issue):
        self.reviewed.add(issue.key)
        self._log("Marked reviewed", issue.domain, issue.row, "", "", issue.message)

    def unsign(self, issue: Issue):
        self.reviewed.discard(issue.key)
        self._log("Review undone", issue.domain, issue.row, "", "", issue.message)

    def apply_fix(self, issue: Issue):
        f = issue.fix
        r = self.data[issue.domain][issue.row]
        self._log("Applied fix", issue.domain, issue.row, f["field"], r.get(f["field"]), f["value"])
        r[f["field"]] = f["value"]

    def apply_all_fixes(self) -> int:
        n = 0
        while (fx := next((i for i in self.issues() if i.level == "fix"), None)):
            self.apply_fix(fx)
            n += 1
        return n

    def sign_all(self) -> int:
        items = [i for i in self.issues() if i.level == "review"]
        for i in items:
            self.sign(i)
        return len(items)

    def apply_action(self, issue: Issue, choice: str | None = None):
        """Run an issue's quick action. `choice` is the picked value for a 'choose' action."""
        a, d, i = issue.action or {}, issue.domain, issue.row
        t = a.get("type")
        if t == "source":
            s = self.protocol.suggest_source(self.data[d][i])
            if not s:
                raise ValueError("No matching protocol sentence was found; edit the source or delete the row.")
            self._log("Quick fix", d, i, "source", self.data[d][i].get("src"), s)
            self.data[d][i]["src"] = s
        elif t in ("choose", "set"):
            v = choice if t == "choose" else a["value"]
            if t == "choose" and v not in a["options"]:
                raise ValueError(f"{v} is not one of {', '.join(a['options'])}.")
            self._log("Quick fix", d, i, a["field"], self.data[d][i].get(a["field"]), v)
            self.data[d][i][a["field"]] = v
        elif t == "addTS":
            self.add_row("TS", {"TSPARMCD": a["parmcd"], "TSPARM": PARM_NAMES.get(a["parmcd"], "")})
        elif t == "addTE":
            self.add_row("TE", {"ETCD": a["etcd"], "ELEMENT": a.get("element", ""), "src": a.get("src", "")})
        elif t == "delete":
            self.delete_row(d, i)
        elif t == "renumberTA":
            n = 0
            for k, r in enumerate(self.data["TA"]):
                if r.get("ARMCD") == a["arm"]:
                    n += 1
                    if int(r.get("TAETORD") or 0) != n:
                        self._log("Quick fix", "TA", k, "TAETORD", r.get("TAETORD"), n)
                        r["TAETORD"] = n
        elif t == "sortTV":
            self.data["TV"].sort(key=lambda r: float(r["VISITDY"]) if r.get("VISITDY") not in (None, "") else 1e9)
            for k, r in enumerate(self.data["TV"]):
                if int(float(r.get("VISITNUM") or 0)) != k + 1:
                    self._log("Quick fix", "TV", k, "VISITNUM", r.get("VISITNUM"), k + 1)
                    r["VISITNUM"] = k + 1
            self._forget("TV")
        else:
            raise ValueError("This issue has no quick action; edit the row instead.")

    # ---------- export ----------
    def export_rows(self, d: str) -> list[dict]:
        return derived_ts(self.data, self.profile, self.ct_version) if d == "TS" else self.data[d]

    def frame(self, d: str) -> pd.DataFrame:
        """The dataset as it is exported for the selected SDTMIG version."""
        cols, rows, _ = conform(d, self.export_rows(d), self.data["studyid"], self.profile)
        df = pd.DataFrame(rows, columns=cols)
        types = {v["name"]: v["type"] for v in self.profile["datasets"][d]}
        for c in cols:
            if types.get(c) == "Num":
                df[c] = pd.to_numeric(df[c], errors="coerce")
            else:
                df[c] = df[c].fillna("").astype(str)
        return df

    def version_notes(self) -> list[str]:
        return [n for d in ORDER for n in conform(d, self.export_rows(d), self.data["studyid"], self.profile)[2]]

    def metadata(self) -> pd.DataFrame:
        """Variable-level metadata for the exported datasets (a starting point for define.xml)."""
        out = []
        for d in ORDER:
            df = self.frame(d)
            spec = {v["name"]: v for v in self.profile["datasets"][d]}
            for k, c in enumerate(df.columns, 1):
                v = spec[c]
                width = int(df[c].astype(str).str.len().max() or 1) if v["type"] == "Char" and len(df) else 8
                out.append({"DATASET": d, "ORDER": k, "VARIABLE": c, "LABEL": v["label"], "TYPE": v["type"], "LENGTH": max(1, width), "CORE": v["core"],
                            "SDTMIG": self.version})
        return pd.DataFrame(out)

    def traceability(self) -> pd.DataFrame:
        out = []
        for d in ORDER:
            for i, r in enumerate(self.data[d]):
                m = self.protocol.find_source(r.get("src", "")) if r.get("src") else None
                out.append({"DOMAIN": d, "ROW": i + 1, "KEY": _row_name(d, r), "SOURCE_QUOTE": r.get("src", ""), "OTHER_SOURCE": r.get("alt", ""),
                            "FOUND": "Y" if m else "N", "SECTION": m.line.section if m else "", "PAGE": (m.line.page or "") if m else "",
                            "STATUS": self.row_status(d, i)})
        return pd.DataFrame(out)

    def csv_bytes(self, d: str) -> bytes:
        return self.frame(d).to_csv(index=False, lineterminator="\r\n").encode("utf-8")

    def xpt_bytes(self, d: str) -> bytes:
        """SAS transport v5 (the FDA submission format), written with pyreadstat."""
        import os
        import tempfile

        import pyreadstat

        df = self.frame(d)
        for c in df.columns:  # transport v5 is ASCII
            if df[c].dtype == object or str(df[c].dtype).startswith("str"):
                df[c] = df[c].map(lambda s: str(s).replace("±", "+/-").replace("≥", ">=").replace("≤", "<=").encode("ascii", "replace").decode())
        fd, path = tempfile.mkstemp(suffix=".xpt")
        os.close(fd)
        try:
            pyreadstat.write_xport(df, path, file_label=DOMAINS[d]["name"][:40], table_name=d,
                                   column_labels=[{v["name"]: v["label"] for v in self.profile["datasets"][d]}.get(c, LABELS.get(c, c))[:40] for c in df.columns],
                                   file_format_version=5)
            return open(path, "rb").read()
        finally:
            os.remove(path)

    def xlsx_bytes(self) -> bytes:
        """One Excel workbook: a tab per dataset, then the traceability, validation, metadata and change-log tabs."""
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        sheets = [(d, self.frame(d)) for d in ORDER] + [
            ("Traceability", self.traceability()),
            ("Validation", pd.DataFrame([i.as_dict() for i in self.issues()])),
            ("Metadata", self.metadata()),
            ("Version notes", pd.DataFrame({"NOTE": [f"SDTMIG {self.version} (SDTM {self.profile['sdtm']}), Controlled Terminology {self.ct_version or 'not set'}",
                                                     f"Profile source: {self.profile['source']}"] + self.version_notes()}))]
        if self.log:
            sheets.append(("Change log", pd.DataFrame(self.log)))
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as xw:
            for name, df in sheets:
                df.to_excel(xw, sheet_name=name, index=False)
                ws = xw.sheets[name]
                ws.freeze_panes = "A2"
                ws.auto_filter.ref = ws.dimensions
                for c in ws[1]:
                    c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="DCE6F1")
                for k, col in enumerate(df.columns, 1):
                    width = max([len(str(col))] + [len(str(v)) for v in df[col].tolist()]) + 2
                    ws.column_dimensions[get_column_letter(k)].width = min(60, max(8, width))
                    if width > 60:
                        for cell in ws[get_column_letter(k)][1:]:
                            cell.alignment = Alignment(wrap_text=True, vertical="top")
        return buf.getvalue()

    def zip_bytes(self, fmt: str = "csv") -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for d in ORDER:
                z.writestr(f"{d.lower()}.{fmt}", self.xpt_bytes(d) if fmt == "xpt" else self.csv_bytes(d))
            z.writestr("traceability.csv", self.traceability().to_csv(index=False))
            z.writestr("dataset_metadata.csv", self.metadata().to_csv(index=False))
            notes = [f"SDTMIG {self.version} (SDTM {self.profile['sdtm']}), Controlled Terminology {self.ct_version or 'not set'}",
                     f"Profile source: {self.profile['source']}"] + self.version_notes()
            z.writestr("version_notes.txt", "\n".join(notes) + "\n")
            z.writestr("validation_report.csv", pd.DataFrame([i.as_dict() for i in self.issues()]).to_csv(index=False))
            if self.log:
                s = io.StringIO()
                w = csv.DictWriter(s, ["timestamp", "action", "row", "field", "from", "to"])
                w.writeheader()
                w.writerows(self.log)
                z.writestr("change_log.csv", s.getvalue())
        return buf.getvalue()

    # ---------- save / load a working session ----------
    def to_json(self) -> str:
        return json.dumps({"protocol": {"text": self.protocol.text, "label": self.protocol.label, "pages": [l.page for l in self.protocol.lines]},
                           "data": self.data, "reviewed": sorted(self.reviewed), "log": self.log,
                           "sdtmig": self.version, "ct_version": self.ct_version}, indent=1)

    @classmethod
    def from_json(cls, s: str) -> "Study":
        o = json.loads(s)
        st = cls(Protocol(o["protocol"]["text"], o["protocol"]["label"], o["protocol"].get("pages")), o["data"],
                 o.get("sdtmig", DEFAULT_VERSION), o.get("ct_version", ""))
        st.reviewed, st.log = set(o.get("reviewed", [])), o.get("log", [])
        return st
