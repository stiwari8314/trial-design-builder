"""Tests that run offline (no API key): a saved answer replaces the model call."""
import copy
import io
import json
import logging
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from tdb import ReplayGenerator, Study, extract_pdf, generate
from tdb.generate import build_prompt, parse_json
from tdb.protocol import Protocol, parse_pages
from tdb.spec import ct_fix, iso_guess

logging.getLogger("pdfminer").setLevel(logging.ERROR)
FIX = Path(__file__).parent / "fixtures"
SAMPLES = Path(__file__).parent.parent / "sample_protocols"


@pytest.fixture(scope="module")
def protocol():
    return extract_pdf(FIX / "nct04342663_protocol.pdf")


@pytest.fixture
def study(protocol):
    return Study(protocol, generate(protocol.text, ReplayGenerator(FIX / "nct04342663_answer.json")), version="3.4", ct_version="2024-03-29")


# ---------- extract ----------
def test_extract_real_protocol(protocol):
    assert "Study Design" in protocol.sections and "Inclusion and Exclusion Criteria" in protocol.sections
    assert "- Able to provide informed consent." in protocol.text
    assert "double-blind" in protocol.text  # no "double - blind" spacing artifacts


@pytest.mark.parametrize("pdf", sorted(SAMPLES.glob("sample_*.pdf")), ids=lambda p: p.stem[:9])
def test_extract_samples(pdf):
    p = extract_pdf(pdf)
    assert any(s.startswith("4.") or "Eligibility" in s for s in p.sections)
    assert p.text.count("\n- ") >= 8  # visits and criteria come out as list items


def test_extract_table():
    p = extract_pdf(SAMPLES / "sample_04_pediatric_vaccine_with_table.pdf")
    assert "Table: Visit | Study day | Window" in p.text and "- Visit 3 (Day 29) | 29 | ±3 days" in p.text


def test_parse_pages():
    assert parse_pages("1-3, 5", 9) == [1, 2, 3, 5]
    assert parse_pages("", 3) == [1, 2, 3]
    with pytest.raises(ValueError):
        parse_pages("abc", 3)


# ---------- generate ----------
def test_prompt_and_parse():
    assert "TSPARMCD" in build_prompt("hello") and '"""\nhello\n"""' in build_prompt("hello")
    out = parse_json('Here you go: {"studyid": "S1", "TS": [{"TSPARMCD": "TPHASE", "TSVAL": null}]} thanks')
    assert out["studyid"] == "S1" and out["TS"][0]["TSVAL"] == "" and out["TA"] == []
    with pytest.raises(ValueError):
        parse_json("no json here")


# ---------- traceability ----------
def test_source_matching(protocol):
    assert protocol.find_source("This study will randomize approximately n=152 participants.")
    assert protocol.find_source("THIS STUDY WILL   randomize approximately n=152") is not None  # case and spacing
    assert protocol.find_source("Patients will receive 500 mg of aspirin daily.") is None


def test_real_protocol_metrics(study):
    m = study.metrics()
    assert m["traceability"] == 1.0 and m["completeness"] == 16 and m["ct_compliance"] == 1.0 and m["errors"] == 1


def test_hallucinated_source_is_an_error_with_suggestion(study):
    study.data["TS"][0]["src"] = "A trial of fluvoxamine in people with COVID-19 that we made up"
    i = next(x for x in study.issues() if x.domain == "TS" and x.row == 0)
    assert i.level == "error" and i.action["type"] == "source"
    study.apply_action(i)
    assert study.protocol.find_source(study.data["TS"][0]["src"])
    assert study.log[-1]["action"] == "Quick fix"


# ---------- validation and fixes ----------
def test_ct_fix_and_iso():
    assert ct_fix(["DOUBLE BLIND"], "double-blind") == "DOUBLE BLIND"
    assert iso_guess("26 weeks") == "P26W" and iso_guess("45 days") == "P45D" and iso_guess("6-7 days") is None


def test_quick_actions(study):
    d = study.data
    tph = next(r for r in d["TS"] if r["TSPARMCD"] == "TPHASE")
    tph.update(TSVAL="Stage 2", TSVALNF="")
    tb = next(r for r in d["TS"] if r["TSPARMCD"] == "TBLIND")
    tb["TSVAL"] = "double-blind"
    d["TS"] = [r for r in d["TS"] if r["TSPARMCD"] != "SEXPOP"]
    d["TE"] = [r for r in d["TE"] if r["ETCD"] != "FU"]
    next(r for r in d["TS"] if r["TSPARMCD"] == "NARMS")["TSVAL"] = "3"
    issues = study.issues()
    kinds = {(i.level, (i.action or {}).get("type")) for i in issues}
    assert {("error", "choose"), ("review", "addTS"), ("error", "addTE"), ("error", "set")} <= kinds
    assert any(i.level == "fix" and i.fix["value"] == "DOUBLE BLIND" for i in issues)
    assert all(i.solution for i in issues)

    study.apply_all_fixes()
    study.apply_action(next(i for i in study.issues() if (i.action or {}).get("type") == "choose"), "PHASE II TRIAL")
    study.apply_action(next(i for i in study.issues() if (i.action or {}).get("type") == "addTE"))
    study.apply_action(next(i for i in study.issues() if (i.action or {}).get("type") == "set"))
    study.apply_action(next(i for i in study.issues() if (i.action or {}).get("type") == "addTS"))
    assert d["TS"][-1]["TSPARM"] == "Sex of Participants"
    i = next(i for i in study.issues() if i.domain == "TS" and "SEXPOP has no value" in i.message)
    study.edit_row("TS", i.row, {"TSVAL": "BOTH", "src": "Both genders will be enrolled without regard to race, ethnicity, or religion."})
    study.edit_row("TE", len(d["TE"]) - 1, {"TEDUR": "P30D"})
    assert [i.message for i in study.issues() if i.level == "error"][-1] == "TESTRL is Required in SDTMIG 3.4 but is empty."
    study.edit_row("TE", len(d["TE"]) - 1, {"TESTRL": "End of randomized phase"})
    left = [i for i in study.open_issues() if i.level in ("error", "fix")]
    assert [i.message for i in left] == ["TEDUR 6-7 days must be an ISO 8601 duration."]
    with pytest.raises(ValueError):
        study.apply_action(next(i for i in study.issues() if i.level == "review" and i.domain == "TS"), "x")


def test_review_signoff(study):
    n = study.sign_all()
    assert n == 4 and study.metrics()["review"] == 0 and study.metrics()["signed"] == 4  # TPHASE, AGEMAX, TSVALCD, TEDUR value check
    study.unsign(next(i for i in study.issues() if i.level == "signed"))
    assert study.metrics()["review"] == 1


def test_value_must_appear_in_its_quote(study):
    i = next(k for k, r in enumerate(study.data["TS"]) if r["TSPARMCD"] == "PLANSUB")
    assert not [x for x in study.issues() if x.domain == "TS" and x.row == i]
    study.data["TS"][i]["TSVAL"] = str(int(study.data["TS"][i]["TSVAL"]) * 2 + 1)  # a wrong value pasted onto a real quote
    assert any("does not appear in its source quote" in x.message for x in study.issues() if x.domain == "TS" and x.row == i)


def test_structure_checks(protocol):
    data = {"studyid": "S", "TS": [], "TE": [{"ETCD": "A", "src": ""}],
            "TA": [{"ARMCD": "X", "TAETORD": 1, "ETCD": "A"}, {"ARMCD": "X", "TAETORD": 3, "ETCD": "A"}],
            "TV": [{"VISITNUM": 1, "VISITDY": 10}, {"VISITNUM": 2, "VISITDY": 5}], "TI": [{"IETESTCD": "I1", "IECAT": "INCL"}, {"IETESTCD": "I1", "IECAT": "INCLUSION"}]}
    st = Study(protocol, data)
    msgs = " ".join(i.message for i in st.issues())
    assert "TAETORD for arm X" in msgs and "VISITDY is not after" in msgs and "used twice" in msgs
    assert any(i.fix == {"field": "IECAT", "value": "INCLUSION"} for i in st.issues()) is False  # INCL is not a near-match
    st.apply_action(next(i for i in st.issues() if (i.action or {}).get("type") == "renumberTA"))
    st.apply_action(next(i for i in st.issues() if (i.action or {}).get("type") == "sortTV"))
    assert [r["TAETORD"] for r in st.data["TA"]] == [1, 2] and [r["VISITDY"] for r in st.data["TV"]] == [5, 10]


# ---------- export ----------
def test_export_zip_and_xpt(study):
    study.sign_all()
    z = zipfile.ZipFile(io.BytesIO(study.zip_bytes("xpt")))
    assert {"ts.xpt", "ta.xpt", "te.xpt", "tv.xpt", "ti.xpt", "traceability.csv", "validation_report.csv", "change_log.csv"} <= set(z.namelist())
    ts = pd.read_sas(io.BytesIO(z.read("ts.xpt")), format="xport", encoding="ascii")
    assert list(ts.columns[:4]) == ["STUDYID", "DOMAIN", "TSSEQ", "TSPARMCD"] and len(ts) == 21
    assert list(ts.TSPARMCD[-2:]) == ["SDTMVER", "SDTIGVER"] and list(ts.TSVAL[-2:]) == ["2.0", "3.4"]
    assert ts.loc[ts.TSPARMCD == b"TBLIND", "TSVCDVER"].item() == "2024-03-29"
    tr = pd.read_csv(io.BytesIO(z.read("traceability.csv")))
    assert {"dataset_metadata.csv", "version_notes.txt"} <= set(z.namelist())
    assert (tr.FOUND == "Y").sum() == 45 and tr.PAGE.notna().sum() == 45


def test_session_roundtrip(study):
    study.sign_all()
    st2 = Study.from_json(study.to_json())
    assert st2.metrics() == study.metrics() and st2.log == study.log


# ---------- SDTMIG versions ----------
def test_versions_listed():
    from tdb.versions import list_versions
    assert list_versions() == ["3.1.2", "3.1.3", "3.2", "3.3", "3.4"]


def test_version_312_has_no_null_flavor(study):
    study.set_version("3.1.2")
    errs = [i for i in study.issues() if i.level == "error" and i.domain == "TS"]
    assert {study.data["TS"][i.row]["TSPARMCD"] for i in errs} == {"TPHASE", "AGEMAX"}
    assert "TSVALNF" not in study.frame("TS").columns and "TSVALCD" not in study.frame("TS").columns
    assert study.frame("TS").TSVAL.iloc[-1] == "3.1.2" and study.frame("TS").TSVAL.iloc[-2] == "1.2"
    assert not any("TSVALCD" in i.message for i in study.issues())
    assert study.log[-1]["action"] == "Changed SDTMIG version"


def test_version_columns_follow_core(study):
    ta, tv, ti = study.frame("TA"), study.frame("TV"), study.frame("TI")
    assert "TATRANS" in ta.columns and "TABRANCH" in ta.columns         # Expected: kept even when empty
    assert "TVENRL" not in tv.columns and "IESCAT" not in ti.columns     # Permissible and empty: left out
    study.edit_row("TV", 0, {"TVENRL": "End of screening"})
    assert "TVENRL" in study.frame("TV").columns
    md = study.metadata()
    assert set(md.CORE) <= {"Req", "Exp", "Perm"} and (md.SDTMIG == "3.4").all()


def test_unknown_version(study):
    with pytest.raises(ValueError):
        study.set_version("9.9")


def test_xlsx_has_a_tab_per_dataset(study):
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(study.xlsx_bytes()))
    assert wb.sheetnames[:5] == ["TS", "TA", "TE", "TV", "TI"]
    assert {"Traceability", "Validation", "Metadata"} <= set(wb.sheetnames)
    assert wb["TS"]["A1"].value == "STUDYID" and wb["TS"].max_row == len(study.frame("TS")) + 1
