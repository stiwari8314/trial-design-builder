"""Writes the built-in SDTMIG profiles in tdb/profiles/. Re-run after editing; or use build_profiles.py to pull
the official definitions from the CDISC Library API, which overwrite these."""
import json
from pathlib import Path

V = lambda name, label, core, typ="Char": {"name": name, "label": label, "core": core, "type": typ}
ID = [V("STUDYID", "Study Identifier", "Req"), V("DOMAIN", "Domain Abbreviation", "Req")]

TS_312 = ID + [V("TSSEQ", "Sequence Number", "Req", "Num"), V("TSGRPID", "Group ID", "Perm"),
               V("TSPARMCD", "Trial Summary Parameter Short Name", "Req"), V("TSPARM", "Trial Summary Parameter", "Req"),
               V("TSVAL", "Parameter Value", "Req")]
TS_313 = ID + [V("TSSEQ", "Sequence Number", "Req", "Num"), V("TSGRPID", "Group ID", "Perm"),
               V("TSPARMCD", "Trial Summary Parameter Short Name", "Req"), V("TSPARM", "Trial Summary Parameter", "Req"),
               V("TSVAL", "Parameter Value", "Exp"), V("TSVALNF", "Parameter Null Flavor", "Perm"),
               V("TSVALCD", "Parameter Value Code", "Exp"), V("TSVCDREF", "Name of the Reference Terminology", "Exp"),
               V("TSVCDVER", "Version of the Reference Terminology", "Exp")]
TA = ID + [V("ARMCD", "Planned Arm Code", "Req"), V("ARM", "Description of Planned Arm", "Req"),
           V("TAETORD", "Planned Order of Element within Arm", "Req", "Num"), V("ETCD", "Element Code", "Req"),
           V("ELEMENT", "Description of Element", "Perm"), V("TABRANCH", "Branch", "Exp"), V("TATRANS", "Transition Rule", "Exp"),
           V("EPOCH", "Epoch", "Req")]
TE = ID + [V("ETCD", "Element Code", "Req"), V("ELEMENT", "Description of Element", "Req"), V("TESTRL", "Rule for Start of Element", "Req"),
           V("TEENRL", "Rule for End of Element", "Perm"), V("TEDUR", "Planned Duration of Element", "Perm")]
TV = ID + [V("VISITNUM", "Visit Number", "Req", "Num"), V("VISIT", "Visit Name", "Perm"), V("VISITDY", "Planned Study Day of Visit", "Perm", "Num"),
           V("ARMCD", "Planned Arm Code", "Exp"), V("ARM", "Description of Planned Arm", "Perm"),
           V("TVSTRL", "Visit Start Rule", "Req"), V("TVENRL", "Visit End Rule", "Perm")]
TI = ID + [V("IETESTCD", "Incl/Excl Criterion Short Name", "Req"), V("IETEST", "Inclusion/Exclusion Criterion", "Req"),
           V("IECAT", "Inclusion/Exclusion Category", "Req"), V("IESCAT", "Inclusion/Exclusion Subcategory", "Perm"),
           V("TIRL", "Inclusion/Exclusion Criterion Rules", "Perm"), V("TIVERS", "Protocol Criteria Versions", "Perm")]

PROFILES = {
    "3.1.2": {"sdtm": "1.2", "TS": TS_312, "other_trial_design": []},
    "3.1.3": {"sdtm": "1.3", "TS": TS_313, "other_trial_design": []},
    "3.2": {"sdtm": "1.4", "TS": TS_313, "other_trial_design": ["TD", "TM"]},
    "3.3": {"sdtm": "1.7", "TS": TS_313, "other_trial_design": ["TD", "TM"]},
    "3.4": {"sdtm": "2.0", "TS": TS_313, "other_trial_design": ["TD", "TM"]},
}
out = Path(__file__).resolve().parent.parent / "tdb" / "profiles"
out.mkdir(exist_ok=True)
for ver, p in PROFILES.items():
    prof = {"sdtmig": ver, "sdtm": p["sdtm"], "source": "built-in (check against the published SDTMIG, or rebuild with tools/build_profiles.py)",
            "datasets": {"TS": p["TS"], "TA": TA, "TE": TE, "TV": TV, "TI": TI}, "other_trial_design": p["other_trial_design"]}
    (out / f"sdtmig_{ver.replace('.', '_')}.json").write_text(json.dumps(prof, indent=1), encoding="utf-8")
    print("wrote", ver)
