"""SDTM Trial Design dataset specs and a small embedded subset of CDISC Controlled Terminology."""
import re

DOMAINS = {
    "TS": {"name": "Trial Summary", "cols": ["TSSEQ", "TSPARMCD", "TSPARM", "TSVAL", "TSVALNF"]},
    "TA": {"name": "Trial Arms", "cols": ["ARMCD", "ARM", "TAETORD", "ETCD", "ELEMENT", "TABRANCH", "TATRANS", "EPOCH"]},
    "TE": {"name": "Trial Elements", "cols": ["ETCD", "ELEMENT", "TESTRL", "TEENRL", "TEDUR"]},
    "TV": {"name": "Trial Visits", "cols": ["VISITNUM", "VISIT", "VISITDY", "ARMCD", "TVSTRL", "TVENRL"]},
    "TI": {"name": "Trial Inclusion/Exclusion Criteria", "cols": ["IETESTCD", "IETEST", "IECAT", "IESCAT"]},
}
ORDER = ["TS", "TA", "TE", "TV", "TI"]
NUM_FIELDS = {"TSSEQ", "TAETORD", "VISITNUM", "VISITDY"}

# Subset of CDISC CT used for the grounding check. Replace with the full NCI EVS release for production use.
CT = {
    "TPHASE": ["PHASE 0 TRIAL", "PHASE I TRIAL", "PHASE I/II TRIAL", "PHASE II TRIAL", "PHASE IIA TRIAL", "PHASE IIB TRIAL",
               "PHASE II/III TRIAL", "PHASE III TRIAL", "PHASE IIIA TRIAL", "PHASE IIIB TRIAL", "PHASE IV TRIAL", "NOT APPLICABLE"],
    "STYPE": ["INTERVENTIONAL", "OBSERVATIONAL", "EXPANDED ACCESS"],
    "TBLIND": ["DOUBLE BLIND", "OPEN LABEL", "SINGLE BLIND"],
    "TCNTRL": ["PLACEBO", "ACTIVE", "DOSE RESPONSE", "HISTORICAL", "NONE"],
    "INTMODEL": ["PARALLEL", "CROSSOVER", "FACTORIAL", "SINGLE GROUP", "SEQUENTIAL"],
    "RANDOM": ["Y", "N"], "ADAPT": ["Y", "N"], "HLTSUBJI": ["Y", "N"],
    "SEXPOP": ["BOTH", "F", "M"],
    "ROUTE": ["TRANSDERMAL", "ORAL", "INTRAVENOUS", "SUBCUTANEOUS", "INTRAMUSCULAR", "TOPICAL", "INHALATION", "INTRAVITREAL"],
    "DOSFRQ": ["QD", "BID", "TID", "QID", "QW", "Q2W", "Q4W", "ONCE", "PRN"],
    "DOSU": ["mg", "g", "ug", "mg/kg", "mL", "IU"],
    "EPOCH": ["SCREENING", "RUN-IN", "BASELINE", "TREATMENT", "BLINDED TREATMENT", "OPEN LABEL TREATMENT", "WASHOUT",
              "FOLLOW-UP", "LONG-TERM FOLLOW-UP", "EXTENSION"],
    "IECAT": ["INCLUSION", "EXCLUSION"],
    "TSVALNF": ["PINF", "NINF", "NA", "UNK", "NI"],
}
REQ_TS = ["TITLE", "TPHASE", "STYPE", "INDIC", "TRT", "RANDOM", "TBLIND", "TCNTRL", "INTMODEL", "NARMS", "PLANSUB",
          "AGEMIN", "AGEMAX", "SEXPOP", "LENGTH", "OBJPRIM"]
PARM_NAMES = {
    "TITLE": "Trial Title", "TPHASE": "Trial Phase Classification", "STYPE": "Study Type", "INDIC": "Trial Disease/Condition Indication",
    "TRT": "Investigational Therapy or Treatment", "RANDOM": "Trial is Randomized", "TBLIND": "Trial Blinding Schema",
    "TCNTRL": "Control Type", "INTMODEL": "Intervention Model", "NARMS": "Planned Number of Arms", "PLANSUB": "Planned Number of Subjects",
    "AGEMIN": "Planned Minimum Age of Subjects", "AGEMAX": "Planned Maximum Age of Subjects", "SEXPOP": "Sex of Participants",
    "LENGTH": "Trial Length", "OBJPRIM": "Trial Primary Objective", "ROUTE": "Route of Administration", "DOSE": "Dose per Administration",
    "DOSU": "Dose Units", "DOSFRQ": "Dosing Frequency", "ADAPT": "Adaptive Design", "HLTSUBJI": "Healthy Subject Indicator",
}
ISO_DUR = re.compile(r"^P(?:\d+Y)?(?:\d+M)?(?:\d+W)?(?:\d+D)?$")
_UNITS = {"year": "Y", "yr": "Y", "y": "Y", "month": "M", "mo": "M", "week": "W", "wk": "W", "w": "W", "day": "D", "d": "D"}


def ct_fix(codelist, value):
    """The CT term that matches value after fixing case, hyphens and spacing, or None."""
    n = re.sub(r"\s+", " ", re.sub(r"[-_]+", " ", str(value).upper())).strip()
    return next((x for x in codelist if x.upper() == n), None)


def iso_guess(value):
    """'26 weeks' -> 'P26W'. None for ranges such as '6-7 days' (a person picks the value) or when no unit is found."""
    if re.search(r"\d\s*(-|–|to)\s*\d", str(value or "")):
        return None
    m = re.search(r"(\d+)\s*(year|yr|month|mo|week|wk|day|y|w|d)s?\b", str(value or "").lower())
    return f"P{m.group(1)}{_UNITS[m.group(2)]}" if m else None
