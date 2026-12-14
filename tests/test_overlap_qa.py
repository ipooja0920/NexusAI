"""QA of the shared-companies screen (app.py, nexus/overlap.py).

1. Cross-check: random sets of match workbooks, the app's answer compared
   with a separate, deliberately simple implementation written here.
2. Edge cases in reading workbooks and in counting.
3. The page itself (Streamlit AppTest): metrics, table, filters, messages,
   the company detail, and older Streamlit versions.
"""
import importlib.util
import os
import random
import re
import sys
import tempfile
import unittest
from collections import defaultdict
from datetime import datetime
from io import BytesIO
from pathlib import Path

import openpyxl
import pandas as pd

from nexus.overlap import (LISTS, VERDICTS, NotAMatchWorkbook, company_key, latest_per_faculty,
                           list_of, read_match_workbook, relabel, shared_companies, to_excel,
                           verdict)

ROOT = Path(__file__).resolve().parent.parent
HEADER = ["Rank", "Company", "Size", "Organisation Type", "Justification", "Overall Score",
          "Sector Match", "Website", "Distance (mi)", "Alignment Score (1-9)"]
TAB = {"Small": "Small - top 50 (pre-filter)", "Mid": "Mid ($100m-$1bn) - top 50",
       "Large": "Large ($1bn+) - top 50", "Hospitals & Clinics": "Hospitals & Clinics - top 50",
       "Researcher's leads": "Researcher's leads"}


def write_book(path, faculty, tabs, run_date="2026-11-20 13:07:06", header=HEADER,
               run_info=True, extra_sheets=()):
    """tabs: {list name: [(company, score, overall, justification)]}"""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in tabs.items():
        ws = wb.create_sheet(TAB.get(name, name))
        ws.append(header)
        for rank, (company, score, overall, just) in enumerate(rows, start=1):
            values = {"Rank": rank, "Company": company, "Size": "Mid", "Organisation Type": "Company",
                      "Justification": just, "Overall Score": overall, "Website": "www.x.com",
                      "Distance (mi)": 40.0, "Alignment Score (1-9)": score}
            ws.append([values.get(h) for h in header])
    for title in extra_sheets:
        wb.create_sheet(title).append(["Stage", "Company"])
    if run_info:
        ri = wb.create_sheet("Run Info")
        if faculty is not None:
            ri.append(["Faculty", faculty])
        ri.append(["Run date", run_date])
    wb.save(path)
    return Path(path)


# ----------------------------------------------------------------------
# 1. Cross-check against a simple implementation
# ----------------------------------------------------------------------

def simple_expected(books_spec, min_faculty=2, verdicts=None, lists=None):
    """{company key: {faculty: verdict}} for companies shared by >= min_faculty.
    books_spec: {faculty: {list: [(company, score, ...)]}}. A tier tab's score
    wins over the leads sheet's."""
    def band(s):
        if s is None or s == "NA":
            return "Fit unclear"
        return "Best fit" if s >= 7 else "Better fit" if s >= 5 else "Good fit"
    per = defaultdict(dict)                    # key -> faculty -> (is_lead, verdict)
    for fac, tabs in books_spec.items():
        for lst, rows in tabs.items():
            if lists is not None and lst not in lists:
                continue
            for company, score, *_ in rows:
                v = band(score)
                if verdicts is not None and v not in verdicts:
                    continue
                k = re.sub(r"\s*\([A-Za-z]+:[^)]*\)\s*$", "", company).strip().casefold()
                k = re.sub(r"\s+", " ", k)
                cur = per[k].get(fac)
                mine = (lst == "Researcher's leads", v)
                if cur is None or (cur[0] and not mine[0]):
                    per[k][fac] = mine
    return {k: {f: v for f, (_, v) in fs.items()} for k, fs in per.items()
            if len(fs) >= max(1, min_faculty)}


POOL = ["Bruker Corporation", "Agilent Technologies, Inc.", "Revvity, Inc.", "Acme Bio LLC",
        "Zeta Clinic", "Novo Nordisk A/S", "Kopin Corporation", "Thermo Fisher Scientific Inc.",
        "Small Co", "Jazz Pharmaceuticals plc", "AbbVie Inc.", "Hartford HealthCare",
        "Colón Labs", "Quanterix Corporation", "Waters Corporation", "Delta Devices"]


def random_spec(rng, n_faculty):
    spec = {}
    for i in range(n_faculty):
        fac = rng.choice(["Na Li", "Sharon Casavant", "Necmi Biyikli", "Cristina Colón-Semenza",
                          "Md Elias Uddin", "Tolga Turker", "Julia Burkett"])
        while fac in spec:
            fac = fac + " II"
        tabs = {}
        used = set()
        for lst in rng.sample(LISTS, rng.randint(1, len(LISTS))):
            rows = []
            for name in rng.sample(POOL, rng.randint(0, 8)):
                if lst != "Researcher's leads" and name in used:
                    continue                         # one tier tab per company (as match_faculty)
                if lst != "Researcher's leads":
                    used.add(name)
                shown = name + (" (NasdaqGS:XYZ)" if rng.random() < 0.3 else "")
                score = rng.choice([1, 2, 3, 4, 5, 6, 7, 8, 9, "NA"])
                overall = None if lst == "Researcher's leads" and rng.random() < 0.5 \
                    else round(rng.random(), 3)
                rows.append((shown, score, overall, f"{verdict(score)}: about {name}."))
            tabs[lst] = rows
        spec[fac] = tabs
    return spec


class TestCrossCheck(unittest.TestCase):
    """200 random cases: every count, faculty list and verdict equals the
    simple implementation, for every filter combination tried."""

    def test_random_cases(self):
        rng = random.Random(20261205)
        for case in range(200):
            spec = random_spec(rng, rng.randint(2, 6))
            with tempfile.TemporaryDirectory() as d:
                books = [read_match_workbook(write_book(Path(d) / f"{i}.xlsx", fac, tabs))
                         for i, (fac, tabs) in enumerate(spec.items())]
            min_f = rng.choice([1, 2, 2, 3])
            vs = rng.choice([None, ["Best fit"], ["Best fit", "Better fit"], ["Good fit", "Fit unclear"]])
            ls = rng.choice([None, ["Small", "Mid", "Large"], ["Researcher's leads"],
                             ["Hospitals & Clinics", "Researcher's leads"]])
            want = simple_expected(spec, min_f, vs, ls)
            summary, detail = shared_companies(books, min_faculty=min_f, verdicts=vs, lists=ls)
            msg = f"case {case}: min={min_f} verdicts={vs} lists={ls}"
            got = {company_key(c): dict(x.split(": ") for x in v.split("; "))
                   for c, v in zip(summary["Company"], summary["Verdicts"])}
            self.assertEqual(got, want, msg)
            for _, r in summary.iterrows():
                fs = r["Faculty"].split(", ")
                self.assertEqual(int(r["Faculty count"]), len(fs), msg)
                self.assertEqual(set(fs), set(want[company_key(r["Company"])]), msg)
                self.assertEqual(int(r["Best fits"]),
                                 list(want[company_key(r["Company"])].values()).count("Best fit"), msg)
            self.assertEqual(len(detail), sum(len(v) for v in want.values()), msg)
            # the detail rows are found by the name the table shows
            for _, r in summary.iterrows():
                rows = detail[detail["Company"] == r["Company"]]
                self.assertEqual(sorted(rows["Faculty"]), sorted(r["Faculty"].split(", ")), msg)
            # most shared first, then most Best fits, then name
            keys = [(-int(a), -int(b), c.casefold()) for a, b, c in
                    zip(summary["Faculty count"], summary["Best fits"], summary["Company"])]
            self.assertEqual(keys, sorted(keys), msg)


# ----------------------------------------------------------------------
# 2. Edge cases
# ----------------------------------------------------------------------

class TestReading(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_sheet_names(self):
        for title, want in [("Small - top 50 (pre-filter)", "Small"),
                            ("Small - top 50 (all companies)", "Small"),
                            ("Small - top 50 (sample)", "Small"),
                            ("Mid ($100m-$1bn) - top 50", "Mid"), ("Large ($1bn+) - top 50", "Large"),
                            ("Hospitals & Clinics - top 50", "Hospitals & Clinics"),
                            ("Researcher's leads", "Researcher's leads"),
                            ("All Companies", None), ("Run Info", None), ("Notes", None),
                            ("Smallholders", None), ("", None)]:
            self.assertEqual(list_of(title), want, title)

    def test_other_sheets_ignored(self):
        p = write_book(self.d / "a.xlsx", "A", {"Mid": [("X Co", 8, 0.5, "")]},
                       extra_sheets=["All Companies", "Notes"])
        self.assertEqual(list(read_match_workbook(p).rows["company"]), ["X Co"])

    def test_columns_in_any_order_and_missing_optional(self):
        header = ["Alignment Score (1-9)", "Company", "Rank"]       # no Overall / Justification
        p = write_book(self.d / "a.xlsx", "A", {"Mid": [("X Co", 6, 0.5, "j")]}, header=header)
        r = read_match_workbook(p).rows.iloc[0]
        self.assertEqual((r["company"], r["verdict"], r["rank"]), ("X Co", "Better fit", 1))
        self.assertIsNone(r["overall"])
        self.assertIsNone(r["justification"])

    def test_blank_rows_and_header_only_sheets(self):
        p = write_book(self.d / "a.xlsx", "A", {"Mid": [("X Co", 8, 0.5, ""), (None, 5, 0.4, ""),
                                                        ("  ", 5, 0.4, "")], "Large": []})
        self.assertEqual(list(read_match_workbook(p).rows["company"]), ["X Co"])

    def test_faculty_from_file_name_when_missing(self):
        p = write_book(self.d / "Cristina Colón-Semenza Match 20261030_152358.xlsx", None,
                       {"Mid": [("X Co", 8, 0.5, "")]})
        self.assertEqual(read_match_workbook(p).faculty, "Cristina Colón-Semenza")

    def test_run_date_string_or_datetime_or_missing(self):
        p = write_book(self.d / "a.xlsx", "A", {"Mid": [("X", 8, 0.5, "")]},
                       run_date=datetime(2026, 11, 2, 22, 27, 2))
        self.assertEqual(read_match_workbook(p).run_date, datetime(2026, 11, 2, 22, 27, 2))
        p = write_book(self.d / "b.xlsx", "B", {"Mid": [("X", 8, 0.5, "")]}, run_date="not a date")
        self.assertIsNone(read_match_workbook(p).run_date)

    def test_not_match_workbooks(self):
        csv_bytes = BytesIO(b"Name,Title\nNa Li,A paper\n")              # a CSV renamed .xlsx
        with self.assertRaises(NotAMatchWorkbook):
            read_match_workbook(csv_bytes, name="pubs.xlsx")
        with self.assertRaises(NotAMatchWorkbook):                       # lists but no Run Info
            read_match_workbook(write_book(self.d / "a.xlsx", "A", {"Mid": []}, run_info=False))
        with self.assertRaises(NotAMatchWorkbook):                       # Run Info but no lists
            read_match_workbook(write_book(self.d / "b.xlsx", "B", {}, extra_sheets=["All Companies"]))

    def test_names_not_merged(self):
        self.assertEqual(company_key("Bruker Corporation (NasdaqGS:BRKR)"),
                         company_key("bruker   corporation"))
        self.assertEqual(company_key("Bruker Corporation (NYSE:BRKR)"),
                         company_key("Bruker Corporation (NasdaqGS:BRKR)"))
        for a, b in [("Merck KGaA", "Merck & Co., Inc."), ("Novartis AG", "Novartis Corporation"),
                     ("Zoetis Inc.", "Zoetis LLC")]:
            self.assertNotEqual(company_key(a), company_key(b), (a, b))   # separate records

    def test_relabel(self):
        for text, score, want in [("Strong fit: x.", 8, "Best fit: x."),
                                  ("**Moderate fit** - x.", 5, "Better fit: x."),
                                  ("weak fit. x.", 2, "Good fit: x."),
                                  ("Best fit: x.", 3, "Good fit: x."),
                                  ("Fit unclear: x.", "NA", "Fit unclear: x."),
                                  ("No label here.", 8, "No label here."),
                                  ("A strong fit overall.", 8, "A strong fit overall."),
                                  ("", 8, ""), (None, 8, None)]:
            self.assertEqual(relabel(text, verdict(score)), want, text)


class TestCounting(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def book(self, name, faculty, tabs, **kw):
        return read_match_workbook(write_book(self.d / name, faculty, tabs, **kw))

    def test_tier_tab_wins_over_leads(self):
        a = self.book("a.xlsx", "A", {"Mid": [("X Co", 3, 0.6, "Weak fit: mid.")],
                                      "Researcher's leads": [("X Co", 3, None, "Weak fit: lead.")]})
        b = self.book("b.xlsx", "B", {"Large": [("X Co", 8, 0.7, "")]})
        s, d = shared_companies([a, b])
        row = d[d["Faculty"] == "A"].iloc[0]
        self.assertEqual(row["Listed on"], "Mid #1, Researcher's leads #1")
        self.assertEqual(row["Justification"], "Good fit: mid.")
        self.assertEqual(int(s.iloc[0]["Faculty count"]), 2)

    def test_ticker_spelling_differs_between_faculty(self):
        a = self.book("a.xlsx", "A", {"Mid": [("X Co (NYSE:X)", 8, 0.6, "")]})
        b = self.book("b.xlsx", "B", {"Mid": [("X Co", 5, 0.5, "")]})
        s, d = shared_companies([a, b])
        self.assertEqual(list(s["Company"]), ["X Co (NYSE:X)"])
        self.assertEqual(sorted(d[d["Company"] == "X Co (NYSE:X)"]["Faculty"]), ["A", "B"])

    def test_lead_only_with_no_score(self):
        a = self.book("a.xlsx", "A", {"Researcher's leads": [("X Co", "NA", None, "Fit unclear: x")]})
        b = self.book("b.xlsx", "B", {"Mid": [("X Co", 7, 0.7, "")]})
        s, d = shared_companies([a, b])
        self.assertEqual(s.iloc[0]["Verdicts"], "B: Best fit; A: Fit unclear")
        self.assertTrue(pd.isna(d[d["Faculty"] == "A"].iloc[0]["Overall score"]))
        s, _ = shared_companies([a, b], verdicts=["Best fit", "Better fit", "Good fit"])
        self.assertTrue(s.empty)

    def test_one_faculty_never_shares_with_itself(self):
        a = self.book("a.xlsx", "A", {"Mid": [("X Co", 8, 0.5, "")],
                                      "Researcher's leads": [("X Co (NYSE:X)", 8, None, "")]})
        s, _ = shared_companies([a])
        self.assertTrue(s.empty)
        s, _ = shared_companies([a], min_faculty=1)
        self.assertEqual(list(s["Faculty count"]), [1])

    def test_min_faculty_bounds(self):
        a = self.book("a.xlsx", "A", {"Mid": [("X", 8, 0.5, "")]})
        b = self.book("b.xlsx", "B", {"Mid": [("X", 8, 0.5, "")]})
        self.assertEqual(len(shared_companies([a, b], min_faculty=0)[0]), 1)   # treated as 1
        self.assertTrue(shared_companies([a, b], min_faculty=3)[0].empty)
        self.assertTrue(shared_companies([], min_faculty=2)[0].empty)
        self.assertTrue(shared_companies([a, b], lists=[])[0].empty)

    def test_newest_run_per_faculty(self):
        old = self.book("old.xlsx", "Na Li", {"Mid": [("Old", 8, 0.5, "")]}, run_date="2026-10-30 17:27:13")
        new = self.book("new.xlsx", "na li", {"Mid": [("New", 8, 0.5, "")]}, run_date="2026-11-20 13:07:06")
        nodate = self.book("nd.xlsx", "Na Li", {"Mid": [("ND", 8, 0.5, "")]}, run_date="?")
        kept, notes = latest_per_faculty([old, nodate, new])
        self.assertEqual(len(kept), 1)
        self.assertIs(kept[0], new)                       # case of the name does not matter
        self.assertEqual(len(notes), 2)
        kept, _ = latest_per_faculty([new, old])          # order of files does not matter
        self.assertIs(kept[0], new)

    def test_faculty_names_kept_exactly(self):
        a = self.book("a.xlsx", "Cristina Colón-Semenza", {"Mid": [("X", 8, 0.5, "")]})
        b = self.book("b.xlsx", "Md Elias Uddin", {"Mid": [("X", 8, 0.5, "")]})
        s, _ = shared_companies([a, b])
        self.assertEqual(s.iloc[0]["Faculty"], "Cristina Colón-Semenza, Md Elias Uddin")

    def test_excel_round_trip(self):
        a = self.book("a.xlsx", "A", {"Mid": [("X Co", 8, 0.5, "Best fit: " + "long " * 40)]})
        b = self.book("b.xlsx", "B", {"Mid": [("X Co", 5, 0.4, "")]})
        s, d = shared_companies([a, b])
        path = self.d / "out.xlsx"
        to_excel(s, d, [a.label, b.label], path)
        back = pd.read_excel(path, sheet_name=None)
        self.assertEqual(list(back["Shared companies"]["Company"]), list(s["Company"]))
        self.assertEqual(list(back["Shared companies"]["Faculty"]), list(s["Faculty"]))
        self.assertEqual(len(back["Details"]), len(d))
        self.assertEqual(len(back["Faculty"]), 2)
        ws = openpyxl.load_workbook(path)["Details"]
        self.assertEqual(ws.freeze_panes, "A2")
        self.assertTrue(all(ws.column_dimensions[c].width <= 60 for c in ws.column_dimensions))


# ----------------------------------------------------------------------
# 3. The page
# ----------------------------------------------------------------------

class _Page(unittest.TestCase):
    """app.py driven like a user, pointed at a temporary data/output."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.cwd = os.getcwd()
        sys.path.insert(0, str(ROOT))
        os.chdir(ROOT)

    def tearDown(self):
        os.chdir(self.cwd)
        sys.path.remove(str(ROOT))
        self.tmp.cleanup()

    def books(self):
        write_book(self.d / "Na Li Match 20261120_130654.xlsx", "Na Li", {
            "Mid": [("Shared A (NYSE:A)", 8, 0.8, "Strong fit: a."), ("Li Only", 9, 0.9, "")],
            "Researcher's leads": [("Shared C", 4, None, "Weak fit: c.")]})
        write_book(self.d / "Sharon Casavant Match 20261030_142252.xlsx", "Sharon Casavant", {
            "Large": [("Shared A", 3, 0.5, "Weak fit: a."), ("Shared B", 6, 0.6, "")],
            "Small": [("Shared C", 7, 0.7, "")]})
        write_book(self.d / "Necmi Biyikli Match 20261103_131028.xlsx", "Necmi Biyikli", {
            "Hospitals & Clinics": [("Shared A", 5, 0.4, ""), ("Shared B", 9, 0.9, "")]})

    def page(self, extra_code=""):
        from streamlit.testing.v1 import AppTest
        code = (ROOT / "app.py").read_text(encoding="utf-8")
        old = 'OUTPUT_DIR = Path(__file__).resolve().parent / "data" / "output"'
        self.assertIn(old, code)
        code = extra_code + code.replace(old, f"OUTPUT_DIR = Path({str(self.d)!r})")
        at = AppTest.from_string(code, default_timeout=60)
        at.run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        at.radio[0].set_value("Use the ones in data/output").run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        return at

    def metrics(self, at):
        return [m.value for m in at.metric]


@unittest.skipUnless(importlib.util.find_spec("streamlit"), "streamlit not installed")
class TestPage(_Page):
    """The page: metrics, table, filters, detail, messages."""

    def test_table_and_metrics(self):
        self.books()
        at = self.page()
        self.assertEqual(self.metrics(at), ["3", "3", "1"])
        df = at.dataframe[0].value
        self.assertEqual(list(df["Company"]), ["Shared A (NYSE:A)", "Shared B", "Shared C"])
        # faculty by overall score for the company: 0.8, 0.5, 0.4
        self.assertEqual(df.iloc[0]["Faculty"], "Na Li, Sharon Casavant, Necmi Biyikli")
        self.assertEqual(df.iloc[0]["Verdicts"],
                         "Na Li: Best fit; Sharon Casavant: Good fit; Necmi Biyikli: Better fit")
        self.assertEqual(list(df.columns), ["Company", "Faculty count", "Faculty", "Verdicts", "Best fits"])

    def test_filters(self):
        self.books()
        at = self.page()
        at.sidebar.slider[0].set_value(3).run()
        self.assertEqual(list(at.dataframe[0].value["Company"]), ["Shared A (NYSE:A)"])
        at.sidebar.slider[0].set_value(2).run()
        at.sidebar.multiselect[1].set_value(["Best fit"]).run()          # no two share a Best fit
        self.assertEqual(len(at.dataframe), 0)
        at.sidebar.multiselect[1].set_value(["Best fit", "Better fit"]).run()
        self.assertEqual(list(at.dataframe[0].value["Company"]), ["Shared A (NYSE:A)", "Shared B"])
        at.sidebar.multiselect[1].set_value(list(VERDICTS)).run()
        at.sidebar.multiselect[2].set_value(["Small", "Mid", "Large", "Hospitals & Clinics"]).run()
        self.assertNotIn("Shared C", list(at.dataframe[0].value["Company"]))   # Na Li: lead only
        at.sidebar.multiselect[2].set_value(list(LISTS)).run()
        at.sidebar.text_input[0].input("shared b").run()
        self.assertEqual(list(at.dataframe[0].value["Company"]), ["Shared B"])
        at.sidebar.text_input[0].input("").run()
        at.sidebar.multiselect[0].set_value(["Na Li", "Sharon Casavant"]).run()
        self.assertEqual(self.metrics(at)[:2], ["2", "2"])
        self.assertEqual(len(at.sidebar.slider), 0)        # only two faculty: no slider

    def test_nothing_matches_filters(self):
        self.books()
        at = self.page()
        at.sidebar.multiselect[1].set_value([]).run()
        self.assertFalse(at.exception)
        self.assertEqual(len(at.dataframe), 0)
        self.assertTrue(any("No company is listed" in i.value for i in at.info))

    def test_company_detail(self):
        self.books()
        at = self.page()
        at.selectbox[0].set_value("Shared A (NYSE:A)").run()
        text = " ".join(m.value for m in at.markdown)
        for bit in ["**Na Li** — Best fit (research fit 8/9) · listed on Mid #1",
                    "**Necmi Biyikli** — Better fit", "**Sharon Casavant** — Good fit",
                    "listed on Hospitals & Clinics #1"]:
            self.assertIn(bit, text)
        self.assertIn("Best fit: a.", text)                   # old label shown as the new one
        self.assertNotIn("Strong fit", text)
        cards = [m.value for m in at.markdown if m.value.startswith("**")]
        self.assertEqual([c.split("**")[1] for c in cards],   # highest overall score first
                         ["Na Li", "Sharon Casavant", "Necmi Biyikli"])

    def test_dollar_amounts_not_read_as_a_formula(self):
        """'$185m cash ...; $395m R&D' once showed as a maths formula on the
        page (Streamlit reads text between two $ as one)."""
        write_book(self.d / "Na Li Match 20261120_130654.xlsx", "Na Li", {
            "Mid": [("Shared A", 8, 0.8, "Best fit: $185m cash + short-term investments; $395m R&D.")]})
        write_book(self.d / "Sharon Casavant Match 20261030_142252.xlsx", "Sharon Casavant", {
            "Large": [("Shared A", 3, 0.5, "Good fit: a.")]})
        at = self.page()
        at.selectbox[0].set_value("Shared A").run()
        text = [m.value for m in at.markdown if "185m" in m.value]
        self.assertEqual(text, ["Best fit: \\$185m cash + short-term investments; \\$395m R&D."])

    def test_fewer_than_two_faculty(self):
        write_book(self.d / "Na Li Match 1.xlsx", "Na Li", {"Mid": [("X", 8, 0.5, "")]})
        at = self.page()
        self.assertEqual(len(at.dataframe), 0)
        self.assertTrue(any("at least two" in i.value for i in at.info))

    def test_empty_folder(self):
        at = self.page()
        self.assertEqual(len(at.dataframe), 0)
        self.assertTrue(any("No match workbooks" in i.value for i in at.info))

    def test_bad_and_lock_files(self):
        self.books()
        (self.d / "Broken Match 1.xlsx").write_bytes(b"not a workbook")
        (self.d / "~$Na Li Match 20261120_130654.xlsx").write_bytes(b"excel lock file")
        (self.d / "Old_scholarly-contributions.csv").write_text("Name,Title\n")
        at = self.page()
        self.assertEqual([w.value for w in at.warning],
                         ["Broken Match 1.xlsx: not a readable .xlsx file (BadZipFile)"])
        self.assertEqual(self.metrics(at)[0], "3")

    def test_older_run_set_aside(self):
        self.books()
        write_book(self.d / "Na Li Match 20261030_172713.xlsx", "Na Li",
                   {"Mid": [("Old Only", 8, 0.5, "")]}, run_date="2026-10-30 17:27:13")
        at = self.page()
        self.assertEqual(self.metrics(at)[0], "3")
        self.assertTrue(any("older run" in e.label for e in at.expander))
        self.assertNotIn("Old Only", list(at.dataframe[0].value["Company"]))

    def test_older_streamlit_table_width(self):
        """Streamlit before width="stretch" (Anaconda's) raises TypeError on
        it - the page must fall back instead of failing."""
        self.books()
        import streamlit
        from unittest import mock
        original = streamlit.dataframe

        def old_dataframe(*a, **k):
            if isinstance(k.get("width"), str):
                raise TypeError("'str' object cannot be interpreted as an integer")
            return original(*a, **k)

        with mock.patch.object(streamlit, "dataframe", old_dataframe):
            at = self.page()
        self.assertEqual(len(at.dataframe), 1)
        self.assertEqual(len(at.dataframe[0].value), 3)


# ----------------------------------------------------------------------
# 4. The QA gate (nexus/overlap_check.py): passes on a right result, fails
#    on every kind of wrong one
# ----------------------------------------------------------------------

from nexus.overlap_check import verify  # noqa: E402


def _run(d, spec, faculty=None, min_f=2, vs=None, ls=None, dated=None):
    """Write the workbooks, compute the result as the app does, return
    (sources, books, summary, detail, kwargs for verify)."""
    paths = [write_book(Path(d) / f"{i} Match.xlsx", fac, tabs,
                        run_date=(dated or {}).get(fac, "2026-11-20 13:07:06"))
             for i, (fac, tabs) in enumerate(spec.items())]
    sources = [(p.name, str(p)) for p in paths]
    books, _ = latest_per_faculty([read_match_workbook(p) for p in paths])
    faculty = faculty or [b.faculty for b in books]
    vs, ls = vs or list(VERDICTS), ls or list(LISTS)
    chosen = [b for b in books if b.faculty in faculty]
    summary, detail = shared_companies(chosen, min_faculty=min_f, verdicts=vs, lists=ls)
    buf = BytesIO()
    to_excel(summary, detail, [b.label for b in chosen], buf)
    kw = dict(faculty=faculty, min_faculty=min_f, verdicts=vs, lists=ls, excel=buf.getvalue())
    return sources, books, summary, detail, kw


SPEC = {
    "Na Li": {"Mid": [("Shared A (NYSE:A)", 8, 0.8, "Strong fit: a."), ("Li Only", 9, 0.9, "")],
              "Researcher's leads": [("Shared C", 4, None, "Weak fit: c.")]},
    "Sharon Casavant": {"Large": [("Shared A", 3, 0.5, "Weak fit: a."), ("Shared B", 6, 0.6, "b")],
                        "Small": [("Shared C", 7, 0.7, "c")]},
    "Necmi Biyikli": {"Hospitals & Clinics": [("Shared A", 5, 0.4, "a"), ("Shared B", 9, 0.9, "b")]},
}


class TestQAGate(unittest.TestCase):

    def failed(self, checks):
        return [c.name for c in checks if not c.ok]

    def test_passes_on_random_right_results(self):
        rng = random.Random(7)
        for case in range(60):
            spec = random_spec(rng, rng.randint(2, 6))
            names = list(spec)
            faculty = rng.sample(names, rng.randint(2, len(names)))
            with tempfile.TemporaryDirectory() as d:
                src, books, s, det, kw = _run(
                    d, spec, faculty=faculty, min_f=rng.choice([1, 2, 3]),
                    vs=rng.choice([None, ["Best fit"], ["Best fit", "Better fit", "Fit unclear"]]),
                    ls=rng.choice([None, ["Small", "Mid"], ["Researcher's leads", "Large"]]))
                checks = verify(src, books, s, det, **kw)
            self.assertEqual(self.failed(checks), [], f"case {case}")
            self.assertGreaterEqual(len(checks), 18)

    def test_every_wrong_result_is_caught(self):
        with tempfile.TemporaryDirectory() as d:
            src, books, s, det, kw = _run(d, SPEC)
            self.assertEqual(self.failed(verify(src, books, s, det, **kw)), [])

            def caught(expect, summary=None, detail=None, books_=None, excel=None):
                k = dict(kw)
                if excel is not None:
                    k["excel"] = excel
                got = self.failed(verify(src, books_ or books,
                                         s if summary is None else summary,
                                         det if detail is None else detail, **k))
                self.assertIn(expect, got, got)

            caught("Same shared companies (3)", summary=s.iloc[1:])
            t = s.copy(); t.loc[0, "Faculty"] = "Na Li, Necmi Biyikli"
            caught("Same faculty listed for every company", summary=t)
            t = s.copy(); t.loc[0, "Faculty count"] = 2
            caught("Faculty count column", summary=t)
            t = s.copy(); t.loc[0, "Verdicts"] = t.loc[0, "Verdicts"].replace("Good fit", "Best fit")
            caught("Verdict for every faculty (from the research-fit score)", summary=t)
            t = s.copy(); t.loc[1, "Best fits"] = 0
            caught("Best fits column", summary=t)
            caught("Most shared first, then most Best fits", summary=s.iloc[::-1].reset_index(drop=True))
            t = s.copy(); t.loc[0, "Faculty"] = ", ".join(reversed(t.loc[0, "Faculty"].split(", ")))
            caught("Each company's faculty by overall score, highest first", summary=t)
            t = det.iloc[::-1].reset_index(drop=True)
            caught("Each company's faculty by overall score, highest first", detail=t)
            caught("One detail row per company per faculty (7)", detail=det.iloc[1:])
            t = det.copy(); t.loc[0, "Listed on"] = "Small #9"
            caught("Detail: where it is listed", detail=t)
            t = det.copy(); t.loc[0, "Verdict"] = "Good fit"
            caught("Detail: verdict", detail=t)
            t = det.copy(); t.loc[0, "Alignment (1-9)"] = 2.0
            caught("Detail: research-fit score", detail=t)
            t = det.copy(); t.loc[0, "Overall score"] = 0.123
            caught("Detail: overall score", detail=t)
            t = det.copy(); t.loc[0, "Justification"] = "Best fit: something else."
            caught("Detail: justification", detail=t)
            t = det.copy(); t.loc[0, "Company"] = "Shared A"          # not the table's name
            caught("Company detail found under the name in the table", detail=t)
            caught("Excel download matches the table", excel=b"not a workbook")
            buf = BytesIO(); to_excel(s.iloc[:1], det, ["x"], buf)
            caught("Excel download matches the table", excel=buf.getvalue())
            broken = [b for b in books]
            b0 = broken[0]
            from nexus.overlap import MatchWorkbook
            broken[0] = MatchWorkbook(b0.faculty, b0.run_date, b0.source, b0.rows.iloc[1:])
            caught("Every listed company read (8 faculty-company pairs)", books_=broken)

    def test_older_run_used_is_caught(self):
        spec = dict(SPEC)
        with tempfile.TemporaryDirectory() as d:
            src, books, s, det, kw = _run(d, spec)
            old = write_book(Path(d) / "old Match.xlsx", "Na Li", {"Mid": [("Old", 8, 0.5, "")]},
                             run_date="2026-10-01 09:00:00")
            src2 = src + [(old.name, str(old))]
            self.assertEqual(self.failed(verify(src2, books, s, det, **kw)), [])
            stale = [read_match_workbook(old) if b.faculty == "Na Li" else b for b in books]
            got = self.failed(verify(src2, stale, s, det, **kw))
            self.assertIn("Newest workbook used for each of the 3 faculty", got)


@unittest.skipUnless(importlib.util.find_spec("streamlit"), "streamlit not installed")
class TestPageGate(_Page):
    """The page shows the result only after the QA passes."""

    def test_qa_passed_shown_with_table(self):
        self.books()
        at = self.page()
        self.assertTrue(any(x.value.startswith("QA passed: ") for x in at.success))
        self.assertEqual(len(at.error), 0)
        self.assertEqual(len(at.dataframe), 1)

    def test_wrong_result_is_not_shown(self):
        self.books()
        import nexus.overlap
        from unittest import mock
        right = nexus.overlap.shared_companies

        def wrong(*a, **k):                      # drops a faculty member from the first row
            s, d = right(*a, **k)
            if len(s):
                s = s.copy()
                s.loc[0, "Faculty"] = ", ".join(s.loc[0, "Faculty"].split(", ")[1:])
            return s, d

        with mock.patch.object(nexus.overlap, "shared_companies", wrong):
            at = self.page()
        self.assertEqual(len(at.dataframe), 0)
        self.assertEqual(len(at.success), 0)
        self.assertTrue(at.error and at.error[0].value.startswith("QA failed: "))
        self.assertIn("Same faculty listed for every company", " ".join(m.value for m in at.markdown))

if __name__ == "__main__":
    unittest.main()
