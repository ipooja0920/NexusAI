"""BridgeAI - companies shared by several faculty members.

Start it from the project folder:

    python -m streamlit run app.py

It opens in your browser at http://localhost:8501. Upload match workbooks
(data/output/<Name> Match <date>.xlsx) or use the ones already in
data/output, and it lists every company matched by two or more faculty.
Runs only on this computer: files are read in memory, nothing is uploaded
anywhere, and .streamlit/config.toml turns off Streamlit's usage statistics.
"""
from io import BytesIO
from pathlib import Path

import pandas as pd
import streamlit as st

from nexus.overlap import (LISTS, VERDICTS, NotAMatchWorkbook, latest_per_faculty,
                           read_match_workbook, shared_companies, to_excel)
from nexus.overlap_check import read_raw, verify

try:
    from streamlit.errors import StreamlitAPIException
except ImportError:                                   # pragma: no cover
    StreamlitAPIException = Exception


def _box():
    """A bordered box (Streamlit 1.29+), or a plain one on older versions."""
    try:
        return st.container(border=True)
    except TypeError:
        return st.container()


OUTPUT_DIR = Path(__file__).resolve().parent / "data" / "output"

st.set_page_config(page_title="BridgeAI - Shared companies", page_icon="🔗", layout="wide")


@st.cache_data(show_spinner=False)
def _read_bytes(data: bytes, name: str):
    return read_match_workbook(BytesIO(data), name=name)


@st.cache_data(show_spinner=False)
def _read_path(path: str, mtime: float):          # mtime: re-read a changed file
    return read_match_workbook(path)


# the same workbooks read a second time, independently, for the QA checks
@st.cache_data(show_spinner=False)
def _raw_bytes(data: bytes, name: str):
    return read_raw(name, data)


@st.cache_data(show_spinner=False)
def _raw_path(path: str, mtime: float):
    return read_raw(Path(path).name, path)


def load_uploads(files):
    books, raw, errors = [], [], []
    for f in files:
        try:
            books.append(_read_bytes(f.getvalue(), f.name))
            raw.append(_raw_bytes(f.getvalue(), f.name))
        except NotAMatchWorkbook as e:
            errors.append(str(e))
    return books, raw, errors


def load_folder(paths):
    books, raw, errors = [], [], []
    for p in paths:
        try:
            books.append(_read_path(str(p), p.stat().st_mtime))
            raw.append(_raw_path(str(p), p.stat().st_mtime))
        except NotAMatchWorkbook as e:
            errors.append(str(e))
    return books, raw, errors


st.title("BridgeAI — companies shared by several faculty")
st.caption("Finds companies listed for two or more faculty members in their match "
           "workbooks (the top-50 tabs, Hospitals & Clinics and Researcher's leads). "
           "Everything stays on this computer.")

# ---------------------------------------------------------------- input
source = st.radio("Workbooks", ["Upload files", "Use the ones in data/output"],
                  horizontal=True, label_visibility="collapsed")
books, raw, errors = [], [], []
if source == "Upload files":
    files = st.file_uploader("Faculty match workbooks (.xlsx)", type=["xlsx"],
                             accept_multiple_files=True)
    if files:
        books, raw, errors = load_uploads(files)
else:
    found = sorted(OUTPUT_DIR.glob("* Match *.xlsx")) if OUTPUT_DIR.exists() else []
    found = [p for p in found if not p.name.startswith("~$")]      # Excel lock files
    if not found:
        st.info(f"No match workbooks in {OUTPUT_DIR}.")
    else:
        books, raw, errors = load_folder(found)

for e in errors:
    st.warning(e)

books, set_aside = latest_per_faculty(books)
all_books = list(books)
if set_aside:
    with st.expander(f"{len(set_aside)} older run(s) set aside - the newest run per faculty is used"):
        for n in set_aside:
            st.write("- " + n)

if not books:
    st.stop()

# ---------------------------------------------------------------- filters
with st.sidebar:
    st.header("Filters")
    chosen = st.multiselect("Faculty", [b.faculty for b in books],
                            default=[b.faculty for b in books])
    books = [b for b in books if b.faculty in chosen]
    max_n = max(2, len(books))
    min_faculty = st.slider("Shared by at least", 2, max_n, 2,
                            help="Number of faculty members a company must be listed for.") \
        if max_n > 2 else 2
    verdicts = st.multiselect("Verdicts that count", VERDICTS, default=VERDICTS,
                              help="Best fit = research fit 7-9, Better 5-6, Good 1-4.")
    lists = st.multiselect("Lists that count", LISTS, default=LISTS)
    search = st.text_input("Search company")

if len(books) < 2:
    st.info("Add at least two faculty members' workbooks to compare.")
    st.stop()

summary, detail = shared_companies(books, min_faculty=min_faculty,
                                   verdicts=verdicts, lists=lists)


def excel_bytes(summary, detail) -> bytes:
    buf = BytesIO()
    to_excel(summary, detail, [b.label for b in books], buf)
    return buf.getvalue()


# ---------------------------------------------------------------- QA gate
# The result is checked against the workbooks, read again independently
# (nexus/overlap_check.py); it is shown only if every check passes.
checks = verify([], all_books, summary, detail, faculty=chosen, min_faculty=min_faculty,
                verdicts=verdicts, lists=lists, excel=excel_bytes(summary, detail),
                raw_books=raw)
failed = [c for c in checks if not c.ok]
if failed:
    st.error(f"QA failed: {len(failed)} of {len(checks)} checks against the workbooks did "
             "not pass, so the result is not shown. Please send this to whoever maintains "
             "BridgeAI.")
    for c in failed:
        st.write(f"- **{c.name}**: {c.info}")
    with st.expander("All checks"):
        for c in checks:
            st.write(("✅ " if c.ok else "❌ ") + c.name)
    st.stop()
st.success(f"QA passed: {len(checks)}/{len(checks)} checks against the workbooks "
           "(companies, faculty, verdicts, scores, justifications, download).")
with st.expander("What was checked"):
    for c in checks:
        st.write("✅ " + c.name)

if search.strip():
    s = search.strip().casefold()
    summary = summary[summary["Company"].str.casefold().str.contains(s, regex=False)]
    detail = detail[detail["Company"].isin(set(summary["Company"]))]

c1, c2, c3 = st.columns(3)
c1.metric("Faculty compared", len(books))
c2.metric("Shared companies", len(summary))
c3.metric("Shared by 3 or more", int((summary["Faculty count"] >= 3).sum()) if len(summary) else 0)

if summary.empty:
    st.info("No company is listed for that many faculty members with these filters.")
    st.stop()

# ---------------------------------------------------------------- results
st.subheader("Shared companies")
table_columns = {
                 "Faculty count": st.column_config.NumberColumn(),
                 "Best fits": st.column_config.NumberColumn(
                     width="small", help="How many of these faculty have it as a Best fit"),
                 "Faculty": st.column_config.TextColumn(width="large"),
}
try:                       # Streamlit 1.4x and later: width="stretch"
    st.dataframe(summary, hide_index=True, width="stretch", column_config=table_columns)
except (TypeError, ValueError, StreamlitAPIException):
    # older Streamlit (e.g. the one in Anaconda) only takes a number here
    st.dataframe(summary, hide_index=True, use_container_width=True,
                 column_config=table_columns)

d1, d2 = st.columns([1, 5])
d1.download_button("Download Excel", excel_bytes(summary, detail), "BridgeAI shared companies.xlsx",
                   "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
d2.download_button("Download CSV", summary.to_csv(index=False).encode("utf-8"),
                   "BridgeAI shared companies.csv", "text/csv")

st.subheader("Company detail")
company = st.selectbox("Company", list(summary["Company"]))
rows = detail[detail["Company"] == company]
for _, r in rows.iterrows():
    fit = r["Alignment (1-9)"]
    overall = r["Overall score"]
    with _box():
        st.markdown(f"**{r['Faculty']}** — {r['Verdict']}"
                    + (f" (research fit {int(fit)}/9)" if pd.notna(fit) else "")
                    + f" · listed on {r['Listed on']}"
                    + (f" · overall score {overall:.2f}" if pd.notna(overall) else ""))
        if isinstance(r["Justification"], str) and r["Justification"].strip():
            # "$185m ... $395m" would otherwise be read as a formula
            st.markdown(r["Justification"].replace("$", "\\$"))

with st.expander("Faculty included"):
    for b in books:
        st.write(f"- {b.label} — {len(b.rows['key'].unique())} companies listed ({b.source})")
