"""The automatic QA at the end of match_faculty.py and enrich_companies.py
(nexus/output_check.py): it passes on a right run, and each kind of wrong
output - tampered with on purpose - fails the check that should catch it."""
import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

import openpyxl
import pandas as pd

from nexus import output_check as oc
from tests.harness import TempProject, install_fake_openai


def failed(checks):
    return [c.name for c in checks if not c.ok]


class _Run(unittest.TestCase):
    """One real enrichment + match run (stubbed AI), shared by the tests."""

    @classmethod
    def setUpClass(cls):
        install_fake_openai()
        cls.p = TempProject()
        cls.p.__enter__()
        cls.p.seed_geocodes()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert cls.p.run_enrich() == 0
        cls.enrich_log = out.getvalue()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert cls.p.run_match(["--faculty", "Ioulia Valla"]) == 0
        cls.match_log = out.getvalue()
        cls.out = cls.p.outputs()[0]
        cls.cfg = cls.p.settings() if hasattr(cls.p, "settings") else None
        from nexus.settings import Settings
        cls.cfg = Settings(cls.p.dir / "config.yaml")
        cls.tmp = tempfile.TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
        cls.p.__exit__(None, None, None)


class TestMatchQA(_Run):

    def copy(self):
        dst = Path(self.tmp.name) / f"copy{len(list(Path(self.tmp.name).iterdir()))}.xlsx"
        shutil.copy(self.out, dst)
        return dst

    def tamper(self, fn):
        """Change a copy of the workbook with fn(workbook); return failed checks."""
        path = self.copy()
        wb = openpyxl.load_workbook(path)
        fn(wb)
        wb.save(path)
        return failed(oc.check_match_workbook(path, self.cfg))

    def first_tab(self, wb, size_only=False):
        for ws in wb.worksheets:
            if ws.title in ("All Companies", "Run Info", "Researcher's leads"):
                continue
            if size_only and ws.title.startswith("Hospitals"):
                continue
            if ws.max_row >= 3:
                return ws
        self.skipTest("no tab with two companies")

    def col(self, ws, header):
        return [c.value for c in ws[1]].index(header) + 1

    def test_real_run_passes_and_is_reported(self):
        self.assertEqual(failed(oc.check_match_workbook(self.out, self.cfg)), [])
        self.assertIn("[QA] Ioulia Valla match workbook: passed", self.match_log)
        info = {r[0]: r[1] for r in openpyxl.load_workbook(self.out)["Run Info"].iter_rows(values_only=True)}
        self.assertTrue(str(info.get("Output QA", "")).startswith("passed "))
        ws = openpyxl.load_workbook(self.out).worksheets[0]               # still hidden after QA wrote
        self.assertTrue(ws.column_dimensions["D"].hidden)

    def test_each_mistake_is_caught(self):
        def setcell(header, value, row=2, size_only=False):
            def f(wb):
                ws = self.first_tab(wb, size_only)
                ws.cell(row, self.col(ws, header)).value = value
            return f
        cases = [
            ("Justification starts with the verdict its score gives",
             lambda wb: (lambda ws: ws.cell(2, self.col(ws, "Justification")).__setattr__(
                 "value", "Fit unclear: " + str(ws.cell(2, self.col(ws, "Justification")).value)))(self.first_tab(wb))),
            ("Every listed company has a justification", setcell("Justification", None)),
            ("Justifications speak about the researcher (no 'my work')",
             lambda wb: (lambda ws: ws.cell(2, self.col(ws, "Justification")).__setattr__(
                 "value", str(ws.cell(2, self.col(ws, "Justification")).value) + " It fits my work."))(self.first_tab(wb))),
            ("Ranks run 1, 2, 3 ... on every tab", setcell("Rank", 7)),
            ("Tabs in the configured order (overall); leads by research fit", setcell("Overall Score", 0.0001)),
            ("No Acquired / Out of Business / Liquidating company listed", setcell("Status", "Acquired")),
            ("Scores in range (0-1, research fit 1-9)", setcell("Distance Score", 1.7)),
            ("Partnership score present for every listed company", setcell("Partnership Score (1-9)", None)),
            ("Funding score present for every listed company", setcell("Funding Score (0-1)", None)),
            ("'No website' note exactly where Capital IQ has no website", setcell("Website", "-")),
            ("Organisation type is a known label", setcell("Organisation Type", "Spaceship")),
            ("No hospital or clinic on a size tab", setcell("Organisation Type", "Clinic / care provider", size_only=True)),
            ("No unscored (NA) company on a size tab", setcell("Alignment Score (1-9)", "NA", size_only=True)),
            ("Hidden columns as in config.yaml",
             lambda wb: setattr(wb.worksheets[0].column_dimensions["F"], "hidden", False)),
            ("Run Info weights equal config.yaml",
             lambda wb: [r[1].__setattr__("value", "{'distance': 1.0}") for r in wb["Run Info"].iter_rows()
                         if r[0].value == "Weights"]),
        ]
        for name, fn in cases:
            with self.subTest(name):
                self.assertIn(name, self.tamper(fn))

    def test_company_on_two_tabs(self):
        def f(wb):
            tabs = [ws for ws in wb.worksheets if ws.title not in ("All Companies", "Run Info", "Researcher's leads")
                    and ws.max_row >= 2]
            if len(tabs) < 2:
                self.skipTest("needs two tabs with companies")
            tabs[1].cell(2, 2).value = tabs[0].cell(2, 2).value
        got = self.tamper(f)
        self.assertIn("No company on two tabs", got)
        self.assertIn("All Companies marks exactly the tab companies as Listed", got)

    def test_mid_large_floor(self):
        def f(wb):
            ws = next((w for w in wb.worksheets if w.title.split(" ")[0] in ("Mid", "Large") and w.max_row >= 2), None)
            if ws is None:
                self.skipTest("no Mid/Large companies")
            ws.cell(2, self.col(ws, "Alignment Score (1-9)")).value = "3"
            j = ws.cell(2, self.col(ws, "Justification"))
            j.value = "Good fit: " + str(j.value).split(":", 1)[-1].strip()
        self.assertIn("Minimum research-fit score per size tab (Mid/Large 4)", self.tamper(f))

    def test_too_many_rows(self):
        def f(wb):
            ws = self.first_tab(wb)
            last = [c.value for c in ws[ws.max_row]]
            for k in range(60):
                ws.append(last[:1] and [ws.max_row] + last[1:])
        got = self.tamper(f)
        self.assertIn("At most 50 companies per tab", got)


class TestEnrichQA(_Run):

    def tamper(self, fn):
        path = Path(self.tmp.name) / "enriched.xlsx"
        df = pd.read_excel(self.cfg.companies_enriched, sheet_name="Companies")
        df = fn(df)
        with pd.ExcelWriter(path) as w:
            df.to_excel(w, index=False, sheet_name="Companies")
        return failed(oc.check_enriched(path, self.cfg.path("companies_combined", "data/companies_combined.xlsx"), self.cfg))

    def test_real_run_passes_and_is_reported(self):
        combined = self.cfg.path("companies_combined", "data/companies_combined.xlsx")
        self.assertEqual(failed(oc.check_enriched(self.cfg.companies_enriched, combined, self.cfg)), [])
        self.assertIn("[QA] enriched file: passed", self.enrich_log)

    def test_each_mistake_is_caught(self):
        def bump(col, v):
            def f(df):
                df.loc[0, col] = v
                return df
            return f
        cases = [
            ("Distance score = exp(-miles / decay), no address = 0", bump("distance_score", 0.123)),
            ("Employee score = employees / cap, at most 1", bump("employee_score", 0.999)),
            ("Revenue score follows the size bands", bump("revenue_score", 0.77)),
            ("Funding score re-computed from Form D, SEC, SBIR, OpenAlex", bump("funding_score", 0.91)),
            ("Academic adjustment re-computed from the track record", bump("academic_adjustment", 0.5)),
            ("Organisation type is a known label", bump("organisation_type", "Spaceship")),
        ]
        for name, fn in cases:
            with self.subTest(name):
                self.assertIn(name, self.tamper(fn))
        got = self.tamper(lambda df: df.iloc[1:])
        self.assertTrue(any(n.startswith("Same companies as the combined file") for n in got), got)


if __name__ == "__main__":
    unittest.main()
