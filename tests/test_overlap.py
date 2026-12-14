"""Companies shared by several faculty (nexus/overlap.py, app.py): read the
match workbooks, count a company once per faculty member, and list those
matched by two or more."""
import importlib.util
import tempfile
import unittest
from datetime import datetime
from io import BytesIO
from pathlib import Path

import openpyxl

from nexus.overlap import (NotAMatchWorkbook, company_key, latest_per_faculty, list_of,
                           read_match_workbook, shared_companies, to_excel, verdict)

HEADER = ["Rank", "Company", "Size", "Organisation Type", "Justification", "Overall Score",
          "Sector Match", "Website", "Distance (mi)", "Alignment Score (1-9)"]
SMALL, MID, LARGE = "Small - top 50 (pre-filter)", "Mid ($100m-$1bn) - top 50", "Large ($1bn+) - top 50"
HOSP, LEADS = "Hospitals & Clinics - top 50", "Researcher's leads"


def make_book(folder, faculty, tabs, run_date="2026-11-20 13:07:06", all_companies=()):
    """A workbook laid out like match_faculty.py's: {sheet: [(company, score, overall)]}."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, rows in tabs.items():
        ws = wb.create_sheet(title)
        ws.append(HEADER)
        for rank, (company, score, overall) in enumerate(rows, start=1):
            ws.append([rank, company, "Mid", "Company", f"{verdict(score)}: overlap with {faculty}.",
                       overall, None, "www.x.com", 50.0, score])
    ws = wb.create_sheet("All Companies")
    ws.append(["Stage", "Rank", "Company", "Alignment Score (1-9)"])
    for c in all_companies:
        ws.append(["Alignment scored", None, c, 2])
    ri = wb.create_sheet("Run Info")
    ri.append(["Faculty", faculty])
    ri.append(["Run date", run_date])
    path = Path(folder) / f"{faculty} Match {run_date[:10].replace('-', '')}.xlsx"
    wb.save(path)
    return path


class TestBasics(unittest.TestCase):

    def test_verdict_bands(self):
        self.assertEqual([verdict(s) for s in (9, "7", 6, "5", 4, 1, "NA", None)],
                         ["Best fit", "Best fit", "Better fit", "Better fit", "Good fit",
                          "Good fit", "Fit unclear", "Fit unclear"])

    def test_list_of(self):
        self.assertEqual([list_of(t) for t in (SMALL, MID, LARGE, HOSP, LEADS,
                                               "Small - top 50 (all companies)",
                                               "All Companies", "Run Info")],
                         ["Small", "Mid", "Large", "Hospitals & Clinics", "Researcher's leads",
                          "Small", None, None])

    def test_company_key(self):
        self.assertEqual(company_key("Jazz Pharmaceuticals plc (NasdaqGS:JAZZ)"),
                         company_key("Jazz  Pharmaceuticals plc"))
        self.assertNotEqual(company_key("Merck KGaA"), company_key("Merck & Co., Inc."))


class TestShared(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.a = read_match_workbook(make_book(d, "Na Li", {
            MID: [("Jazz Pharmaceuticals plc (NasdaqGS:JAZZ)", 8, 0.71), ("Only Li Inc.", 9, 0.8)],
            LEADS: [("Jazz Pharmaceuticals plc (NasdaqGS:JAZZ)", 8, None), ("AbbVie Inc.", 3, None)],
        }, all_companies=["Hidden Co"]))
        self.b = read_match_workbook(make_book(d, "Sharon Casavant", {
            LARGE: [("Jazz Pharmaceuticals plc", 3, 0.55), ("AbbVie Inc.", 6, 0.5)],
            SMALL: [("Hidden Co", 8, 0.6)],
        }))
        self.c = read_match_workbook(make_book(d, "Necmi Biyikli", {
            HOSP: [("Jazz Pharmaceuticals plc (NasdaqGS:JAZZ)", 5, 0.4)],
        }))

    def tearDown(self):
        self.tmp.cleanup()

    def test_read(self):
        self.assertEqual(self.a.faculty, "Na Li")
        self.assertEqual(self.a.run_date, datetime(2026, 11, 20, 13, 7, 6))
        self.assertEqual(set(self.a.rows["list"]), {"Mid", "Researcher's leads"})
        self.assertNotIn("Hidden Co", set(self.a.rows["company"]))    # All Companies not used

    def test_shared_list(self):
        s, d = shared_companies([self.a, self.b, self.c])
        got = dict(zip(s["Company"], s["Faculty"]))
        # faculty by their overall score for the company, highest first
        self.assertEqual(got["Jazz Pharmaceuticals plc (NasdaqGS:JAZZ)"],
                         "Na Li, Sharon Casavant, Necmi Biyikli")          # 0.71, 0.55, 0.40
        self.assertEqual(got["AbbVie Inc."], "Sharon Casavant, Na Li")   # 0.5; a lead has no score
        self.assertNotIn("Only Li Inc.", got)
        self.assertNotIn("Hidden Co", got)
        self.assertEqual(list(s["Company"])[0], "Jazz Pharmaceuticals plc (NasdaqGS:JAZZ)")
        self.assertEqual(int(s.iloc[0]["Faculty count"]), 3)
        self.assertIn("Na Li: Best fit", s.iloc[0]["Verdicts"])

    def test_faculty_in_order_of_overall_score(self):
        """Within a company, highest overall score first - not by verdict:
        Sharon's Good fit (0.55) comes before Necmi's Better fit (0.40); the
        detail rows (the page's cards) are in the same order."""
        s, d = shared_companies([self.a, self.b, self.c])
        jazz = s.loc[s["Company"].str.startswith("Jazz")].iloc[0]
        self.assertEqual(jazz["Faculty"], "Na Li, Sharon Casavant, Necmi Biyikli")
        self.assertEqual(jazz["Verdicts"],
                         "Na Li: Best fit; Sharon Casavant: Good fit; Necmi Biyikli: Better fit")
        rows = d[d["Company"] == jazz["Company"]]
        self.assertEqual(list(rows["Faculty"]), ["Na Li", "Sharon Casavant", "Necmi Biyikli"])
        self.assertEqual(list(rows["Overall score"]), sorted(rows["Overall score"], reverse=True))

    def test_once_per_faculty_with_where(self):
        s, d = shared_companies([self.a, self.b])
        jazz = d[(d["Faculty"] == "Na Li") & d["Company"].str.startswith("Jazz")]
        self.assertEqual(len(jazz), 1)
        self.assertEqual(jazz.iloc[0]["Listed on"], "Mid #1, Researcher's leads #1")
        self.assertEqual(jazz.iloc[0]["Overall score"], 0.71)

    def test_verdict_from_score_not_text(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = MID
        ws.append(HEADER)
        ws.append([1, "Old Label Co", "Mid", "Company", "Strong fit: old wording.", 0.5, None,
                   None, 10, 3])
        ri = wb.create_sheet("Run Info")
        ri.append(["Faculty", "Old Run"])
        buf = BytesIO()
        wb.save(buf)
        buf.seek(0)
        book = read_match_workbook(buf, name="Old Run Match 20261101.xlsx")
        self.assertEqual(book.rows.iloc[0]["verdict"], "Good fit")
        self.assertEqual(book.rows.iloc[0]["justification"], "Good fit: old wording.")
        self.assertIsNone(book.run_date)

    def test_filters(self):
        s, _ = shared_companies([self.a, self.b, self.c], verdicts=["Best fit", "Better fit"])
        self.assertEqual(dict(zip(s["Company"], s["Faculty"])),
                         {"Jazz Pharmaceuticals plc (NasdaqGS:JAZZ)": "Na Li, Necmi Biyikli"})
        s, _ = shared_companies([self.a, self.b], lists=["Small", "Mid", "Large", "Hospitals & Clinics"])
        self.assertNotIn("AbbVie Inc.", set(s["Company"]))          # Na Li had it only as a lead
        s, _ = shared_companies([self.a, self.b, self.c], min_faculty=3)
        self.assertEqual(list(s["Company"]), ["Jazz Pharmaceuticals plc (NasdaqGS:JAZZ)"])
        s, d = shared_companies([self.a, self.b], verdicts=[])
        self.assertTrue(s.empty and d.empty)

    def test_newest_run_kept(self):
        older = read_match_workbook(make_book(self.tmp.name, "Na Li", {MID: [("Old Co", 8, 0.5)]},
                                              run_date="2026-10-01 09:00:00"))
        kept, notes = latest_per_faculty([older, self.a, self.b])
        self.assertEqual([b.faculty for b in kept], ["Na Li", "Sharon Casavant"])
        self.assertIs(kept[0], self.a)
        self.assertEqual(len(notes), 1)
        self.assertIn("newer run for Na Li", notes[0])

    def test_excel(self):
        s, d = shared_companies([self.a, self.b, self.c])
        path = Path(self.tmp.name) / "out.xlsx"
        to_excel(s, d, [b.label for b in (self.a, self.b, self.c)], path)
        wb = openpyxl.load_workbook(path)
        self.assertEqual(wb.sheetnames, ["Shared companies", "Details", "Faculty"])
        self.assertEqual(wb["Shared companies"].max_row, len(s) + 1)


class TestNotAWorkbook(unittest.TestCase):

    def test_bad_files(self):
        with self.assertRaises(NotAMatchWorkbook):
            read_match_workbook(BytesIO(b"not excel"), name="x.xlsx")
        wb = openpyxl.Workbook()
        buf = BytesIO()
        wb.save(buf)
        buf.seek(0)
        with self.assertRaises(NotAMatchWorkbook):
            read_match_workbook(buf, name="empty.xlsx")


class TestRealOutput(unittest.TestCase):
    """A workbook written by match_faculty.py itself reads correctly."""

    def test_match_faculty_output(self):
        try:
            from tests.harness import TempProject, install_fake_openai
        except ImportError:
            self.skipTest("test harness not available")
        install_fake_openai()
        with TempProject() as p:
            p.seed_geocodes()
            p.run_enrich()
            self.assertEqual(p.run_match(["--faculty", "Ioulia Valla"]), 0)
            book = read_match_workbook(p.outputs()[0])
        self.assertEqual(book.faculty, "Ioulia Valla")
        self.assertIsNotNone(book.run_date)
        self.assertGreater(len(book.rows), 0)
        self.assertTrue(set(book.rows["list"]) <= {"Small", "Mid", "Large",
                                                   "Hospitals & Clinics", "Researcher's leads"})
        self.assertTrue(set(book.rows["verdict"]) <= {"Best fit", "Better fit", "Good fit",
                                                      "Fit unclear"})


@unittest.skipUnless(importlib.util.find_spec("streamlit"), "streamlit not installed")
class TestApp(unittest.TestCase):
    """The page itself, run headless with two workbooks in data/output."""

    def test_page(self):
        import os
        import sys
        from streamlit.testing.v1 import AppTest
        root = Path(__file__).resolve().parent.parent
        code = (root / "app.py").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as d:
            make_book(d, "Na Li", {MID: [("Shared Co", 8, 0.7), ("Li Only", 9, 0.8)]})
            make_book(d, "Sharon Casavant", {LARGE: [("Shared Co", 5, 0.5)]})
            code = code.replace('OUTPUT_DIR = Path(__file__).resolve().parent / "data" / "output"',
                                f"OUTPUT_DIR = Path({d!r})")
            self.assertIn(repr(d), code)
            cwd = os.getcwd()
            sys.path.insert(0, str(root))
            os.chdir(root)
            try:
                at = AppTest.from_string(code, default_timeout=60)
                at.run()
                self.assertFalse(at.exception)
                at.radio[0].set_value("Use the ones in data/output").run()
                self.assertFalse(at.exception, [e.value for e in at.exception])
                self.assertEqual(at.metric[1].value, "1")             # one shared company
                df = at.dataframe[0].value
                self.assertEqual(list(df["Company"]), ["Shared Co"])
                self.assertEqual(df.iloc[0]["Faculty"], "Na Li, Sharon Casavant")
            finally:
                os.chdir(cwd)
                sys.path.remove(str(root))


if __name__ == "__main__":
    unittest.main()
