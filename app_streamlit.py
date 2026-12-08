"""Streamlit UI for the Trial Design Builder.  Run:  streamlit run app_streamlit.py"""
import hashlib
import logging
import os
from pathlib import Path

import pandas as pd
import streamlit as st

from tdb import ClaudeGenerator, ReplayGenerator, Study, extract_pdf, generate
from tdb.generate import parse_json
from tdb.protocol import Protocol
from tdb.spec import CT, DOMAINS, ORDER
from tdb.versions import DEFAULT_VERSION, list_versions, load_profile

logging.getLogger("pdfminer").setLevel(logging.ERROR)
SAMPLES = Path(__file__).parent / "sample_protocols"
BADGE = {"error": "🔴 Error", "fix": "🟠 Fix", "review": "🟡 Review", "signed": "🟢 Reviewed", "pass": "✅ Verified"}

st.set_page_config(page_title="Trial Design Builder", page_icon="🧪", layout="wide")
ss = st.session_state
ss.setdefault("protocol", None)
ss.setdefault("study", None)
ss.setdefault("flash", "")
ss.setdefault("pdf_bytes", None)
ss.setdefault("replay", None)
# Text protocols that ship with a saved model answer, so the whole app can be shown offline.
TEXT_SAMPLES = {"Example study: CDISC pilot, Alzheimer's (text)": ("pilot_example/pilot_protocol.txt", "pilot_example/pilot_answer.json"),
                "ORION-1, inclisiran, Amendment 3 (text)": ("orion1/orion1_protocol_amendment3_only.txt", "orion1/orion1_answer.json")}


def flash(msg):
    ss.flash = msg


# ---------------- sidebar: protocol and generation ----------------
with st.sidebar:
    st.header("1. Protocol")
    samples = [k for k, (t, _) in TEXT_SAMPLES.items() if (SAMPLES / t).exists()] + (sorted(p.name for p in SAMPLES.glob("*.pdf")) if SAMPLES.exists() else [])
    src = st.radio("Source", ["Upload a PDF", "Sample protocol"] if samples else ["Upload a PDF"], horizontal=True)
    pdf = st.file_uploader("Protocol PDF", type="pdf") if src == "Upload a PDF" else None
    sample = st.selectbox("Sample", samples) if src == "Sample protocol" else None
    pages = st.text_input("Pages (blank = all)", placeholder="1-15, 20", help="For long protocols, pick the synopsis, design, schedule and eligibility pages.")
    if st.button("Read protocol", width="stretch", disabled=not (pdf or sample)):
        try:
            if sample in TEXT_SAMPLES:
                txt, ans = TEXT_SAMPLES[sample]
                p, ss.pdf_bytes, ss.replay = Protocol((SAMPLES / txt).read_text(encoding="utf-8"), sample), None, SAMPLES / ans
            else:
                ss.pdf_bytes = pdf.getvalue() if pdf else (SAMPLES / sample).read_bytes()
                p, ss.replay = extract_pdf(pdf if pdf else SAMPLES / sample, pages), None
                p.label = f"{pdf.name if pdf else sample} · " + (f"pages {pages}" if pages else "all pages")
            ss.protocol, ss.study, ss.vision, ss.changes = p, None, None, None
            flash(f"Read {len(p.text):,} characters in {len(p.sections)} sections. Check the text, then generate.")
        except ValueError as e:
            st.error(str(e))

    st.header("2. Generate")
    key = st.text_input("Anthropic API key", type="password", value="", help="Or set ANTHROPIC_API_KEY before starting the app.")
    if key:
        os.environ["ANTHROPIC_API_KEY"] = key
    if ss.replay and not os.environ.get("ANTHROPIC_API_KEY"):
        st.caption("No API key: this sample uses its saved answer.")
    model = st.text_input("Model", value=os.environ.get("TDB_MODEL", "claude-opus-5-5"))
    ss.model = model
    answer = st.file_uploader("Or use a saved answer (JSON, offline)", type="json")
    if st.button("Generate datasets", type="primary", width="stretch", disabled=ss.protocol is None):
        try:
            with st.spinner("Claude is reading the protocol… this can take a minute or two."):
                if answer:
                    data = parse_json(answer.getvalue().decode("utf-8"))
                elif ss.replay and not os.environ.get("ANTHROPIC_API_KEY"):
                    data = generate(ss.protocol.text, ReplayGenerator(ss.replay))
                else:
                    data = generate(ss.protocol.text, ClaudeGenerator(model=model))
            ss.study = Study(ss.protocol, data, ss.get("version", DEFAULT_VERSION), ss.get("ctv", ""))
            m = ss.study.metrics()
            flash(f"Generated {m['rows']} rows. {m['errors']} errors, {m['fixable']} fixable, {m['review']} for review.")
        except Exception as e:  # shown to the user, not swallowed
            st.error(f"Generation failed: {e}")

    st.header("3. SDTMIG version")
    versions = list_versions()
    cur = ss.study.version if ss.study else DEFAULT_VERSION
    ver = st.selectbox("Target version", versions, index=versions.index(cur),
                       format_func=lambda v: f"SDTMIG {v} (SDTM {load_profile(v)['sdtm']})")
    ctv = st.text_input("CT package date", value=ss.study.ct_version if ss.study else "", placeholder="2024-03-29",
                        help="The CDISC Controlled Terminology release the study uses. Written to TSVCDVER.")
    if ss.study and (ver != ss.study.version or ctv != ss.study.ct_version):
        ss.study.set_version(ver, ctv)
        flash(f"Now validating and exporting for SDTMIG {ver}.")
        st.rerun()
    ss.version, ss.ctv = ver, ctv

    st.header("Saved session")
    up = st.file_uploader("Open session.json", type="json", key="sess")
    if up and st.button("Open session", width="stretch"):
        ss.study = Study.from_json(up.getvalue().decode("utf-8"))
        ss.protocol = ss.study.protocol
        flash("Session opened.")

# ---------------- main ----------------
st.title("Trial Design Builder")
st.caption("Drafts the SDTM Trial Design datasets TS, TA, TE, TV and TI from a protocol. Every value links to its source sentence, "
           "and each dataset is checked against CDISC Controlled Terminology and structural rules before export.")
if ss.flash:
    st.success(ss.flash)
    ss.flash = ""

if ss.protocol is None:
    st.info("Load a protocol PDF in the sidebar to begin.")
    st.stop()

study: Study = ss.study
if study is None:
    st.subheader(ss.protocol.label)
    st.markdown("**Sections found:** " + (", ".join(ss.protocol.sections) or "none"))
    st.text_area("Extracted text (this is what the model reads)", ss.protocol.text, height=520)
    st.stop()

issues = study.issues()
m = study.metrics()
c = st.columns(4)
for col, label, value, note in (
        (c[0], "Traceability", f"{m['traceability']:.0%}", f"{m['traced']} of {m['valued']} values quote the protocol" + (f"; {m['other_source']} cite a figure or meeting" if m.get("other_source") else "")),
        (c[1], "Terminology", f"{m['ct_compliance']:.0%}", f"{m['coded']} coded values checked against CT"),
        (c[2], "Completeness", f"{m['completeness']}/{m['required']}", "required TS parameters present"),
        (c[3], "Open items", m["errors"] + m["fixable"] + m["review"],
         f"{m['errors']} errors to fix before export" if m["errors"] else "No errors; review items need sign-off")):
    with col.container(border=True):
        st.metric(label, value)
        st.caption(note)

t_data, t_val, t_vis, t_meet, t_voice, t_proto, t_log, t_exp = st.tabs(
    ["Datasets", "Validation", "Visual: diagram and figure", "Aural: meeting", "Aural: voice and briefing", "Protocol", "Change log", "Export"],
    key="main_tab", on_change="rerun")


def ukey(*parts):
    return hashlib.md5("|".join(map(str, parts)).encode()).hexdigest()[:10]


# ---------- datasets ----------
with t_data:
    st.caption(f"Study {study.data['studyid']} · SDTMIG {study.version}. Edit cells directly; every change is validated again and logged. "
               "The Export tab shows the columns each version keeps.")
    for d, tab in zip(ORDER, st.tabs(ORDER, key="ds_tab", on_change="rerun")):
        with tab:
            st.caption(f"{DOMAINS[d]['name']} · {len(study.data[d])} rows")
            cols = DOMAINS[d]["cols"] + ["src", "alt"]
            df = pd.DataFrame([{c: r.get(c, "") for c in cols} for r in study.data[d]], columns=cols)
            df.insert(0, "Check", [BADGE[study.row_status(d, i, issues)] for i in range(len(df))])
            colcfg = {"Check": st.column_config.TextColumn(disabled=True, width="small"), "src": st.column_config.TextColumn("Source quote", width="large"),
                      "alt": st.column_config.TextColumn("Other source", help="Schema figure or meeting time stamp, for rows that did not come from the protocol text.")}
            for cname, codelist in (("EPOCH", CT["EPOCH"]), ("IECAT", CT["IECAT"])):
                if cname in cols:
                    colcfg[cname] = st.column_config.SelectboxColumn(options=codelist)
            if d == "TS":
                colcfg["TSSEQ"] = st.column_config.NumberColumn(disabled=True, width="small")
            edited = st.data_editor(df, column_config=colcfg, hide_index=False, width="stretch", key=f"ed_{d}_{len(study.log)}")
            changed = False
            for i in range(len(df)):
                diff = {c: edited.at[i, c] for c in cols if str(edited.at[i, c]) != str(df.at[i, c]) and not (pd.isna(edited.at[i, c]) and df.at[i, c] in ("", None))}
                if diff:
                    study.edit_row(d, i, {k: ("" if pd.isna(v) else v) for k, v in diff.items()})
                    changed = True
            if changed:
                st.rerun()
            a, b, _ = st.columns([1, 2, 3])
            if a.button("Add row", key=f"add_{d}"):
                study.add_row(d)
                st.rerun()
            with b:
                if len(df):
                    k = st.selectbox("Delete row", range(1, len(df) + 1), key=f"delsel_{d}", label_visibility="collapsed")
                    if st.button(f"Delete row {k}", key=f"del_{d}"):
                        study.delete_row(d, k - 1)
                        st.rerun()


# ---------- validation ----------
def show_issue(n, i):
    row = study.data[i.domain][i.row] if i.row >= 0 else None
    with st.container(border=True):
        where = f"{i.domain}" + (f" row {i.row + 1}" if i.row >= 0 else "")
        st.markdown(f"**{BADGE[i.level]}** · `{where}` · {i.message}")
        st.markdown(f"**Solution:** {i.solution}")
        act = (i.action or {}).get("type")
        sug = study.protocol.suggest_source(row) if act == "source" and row is not None and i.level != "signed" else None
        if sug:
            st.markdown(f"> {sug}")
        k = ukey(n, i.key)
        cols = st.columns(5)
        slot = iter(cols)
        if i.level == "signed":
            if next(slot).button("Undo review", key="u" + k):
                study.unsign(i); st.rerun()
            return
        if i.fix and next(slot).button(f"Apply fix: {i.fix['value']}", key="f" + k, type="primary"):
            study.apply_fix(i); st.rerun()
        if act == "source" and sug and next(slot).button("Use suggested source", key="s" + k, type="primary"):
            study.apply_action(i); st.rerun()
        if act == "choose":
            pick = next(slot).selectbox("Value", i.action["options"], key="c" + k, label_visibility="collapsed")
            if next(slot).button("Apply", key="a" + k, type="primary"):
                study.apply_action(i, pick); st.rerun()
        if act in ("set", "addTS", "addTE", "renumberTA", "sortTV"):
            label = {"set": i.action.get("label"), "addTS": f"Add {i.action.get('parmcd')}", "addTE": f"Add {i.action.get('etcd')} to TE",
                     "renumberTA": "Renumber arm", "sortTV": "Sort visits"}[act]
            if next(slot).button(label, key="x" + k, type="primary"):
                study.apply_action(i); st.rerun()
        if act == "edit" and i.action.get("field") and row is not None:
            f = i.action["field"]
            new = next(slot).text_input(f"New {f}", value=str(row.get(f, "")), key="e" + k, label_visibility="collapsed", placeholder=f"New {f}")
            if next(slot).button(f"Save {f}", key="v" + k, type="primary"):
                study.edit_row(i.domain, i.row, {f: new.strip()}); st.rerun()
        if (act == "delete" or (act == "source" and i.level == "error")) and next(slot).button("Delete row", key="d" + k):
            study.delete_row(i.domain, i.row); st.rerun()
        if i.level == "review" and next(slot).button("Mark reviewed", key="r" + k):
            study.sign(i); st.rerun()


with t_val:
    nf, nr = m["fixable"], m["review"]
    a, b, c3 = st.columns([1, 1, 2])
    if a.button(f"Apply all fixes ({nf})", disabled=not nf, width="stretch"):
        flash(f"Applied {study.apply_all_fixes()} fixes."); st.rerun()
    sure = c3.checkbox(f"I checked all {nr} review items against the protocol", disabled=not nr)
    if b.button(f"Mark all reviewed ({nr})", disabled=not (nr and sure), width="stretch"):
        flash(f"Signed off {study.sign_all()} review items."); st.rerun()
    show = st.multiselect("Show", ["error", "fix", "review", "signed"], default=["error", "fix", "review", "signed"], format_func=lambda x: BADGE[x])
    if not issues:
        st.success("Every value traces to the protocol and passes the terminology and structure checks.")
    for n, i in enumerate(issues):
        if i.level in show:
            show_issue(n, i)

from multimodal_tabs import render_meeting, render_visual, render_voice  # noqa: E402

with t_vis:
    render_visual(study, ss)
with t_meet:
    render_meeting(study, ss)
with t_voice:
    render_voice(study, ss)

# ---------- protocol ----------
with t_proto:
    q = st.text_input("Find a source quote or word")
    hit = study.protocol.find_source(q) if q else None
    if q:
        st.write(f"Found in section **{hit.line.section or 'none'}**, page {hit.line.page}" if hit else "Not found in the protocol.")
    md = []
    for l in study.protocol.lines:
        t = l.text.replace("*", "\\*")
        if hit and l.i == hit.line.i:
            t = f":orange-background[{t}]"
        md.append(f"#### {t}" if l.kind == "h3" else f"- {t}" if l.kind == "li" else t if l.kind == "p" else "")
    st.markdown("\n\n".join(x for x in md if x))

# ---------- change log ----------
with t_log:
    if study.log:
        st.dataframe(pd.DataFrame(study.log[::-1]), width="stretch", hide_index=True)
    else:
        st.info("Fixes, edits, added or deleted rows and review sign-offs appear here and are exported as change_log.csv.")

# ---------- export ----------
with t_exp:
    if m["errors"]:
        st.warning(f"{m['errors']} errors are still open. You can export, but fix them before submission.")
    prof = study.profile
    st.markdown(f"**Target:** SDTMIG {study.version} (SDTM {prof['sdtm']}), Controlled Terminology {study.ct_version or 'not set'}. "
                f"Profile source: {prof['source']}.")
    for note in study.version_notes():
        st.info(note)
    with st.expander("Exported variables for this version (dataset metadata)"):
        st.dataframe(study.metadata(), hide_index=True, width="stretch")
    fmt = st.radio("Format", ["csv", "xpt"], horizontal=True, format_func=lambda f: "CSV" if f == "csv" else "SAS transport v5 (.xpt)")
    st.download_button(f"Download all 5 datasets + traceability + reports (.zip)", study.zip_bytes(fmt), f"trial_design_{fmt}.zip", type="primary")
    cols = st.columns(5)
    for d, col in zip(ORDER, cols):
        col.download_button(f"{d}.{fmt}", study.xpt_bytes(d) if fmt == "xpt" else study.csv_bytes(d), f"{d.lower()}.{fmt}", key=f"dl_{d}")
    st.download_button("Download one Excel workbook, a tab per dataset (.xlsx)", study.xlsx_bytes(), "trial_design.xlsx")
    st.download_button("Save session (session.json)", study.to_json(), "session.json")
