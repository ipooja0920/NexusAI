"""Match workbooks: Organisation Type (D) and Overall Score..Parent Company
(F-W) are hidden on the top-50 and leads tabs - still in the file, unhidden
in Excel with right-click > Unhide. Set in config.yaml output.hidden_columns."""
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

import openpyxl

from nexus.excel_io import DEFAULT_HIDDEN, RESULT_HEADERS, write_faculty_output
from tests.harness import TempProject, install_fake_openai

LETTERS_HIDDEN = ["D"] + [chr(c) for c in range(ord("F"), ord("W") + 1)]
FAC = {"name": "Test Person", "school": "S", "department": "D"}


def row(i):
    return {"rank": i, "company": f"Co {i}", "size": "Mid", "organisation_type": "Company",
            "justification": f"Best fit: {i}.", "overall_score": 0.5, "website": "www.x.com",
            "distance_miles": 10.0, "alignment_score": "8", "company_status": "Operating",
            "parent_company": "Parent", "company_profile": "Makes things."}


def hidden_letters(ws):
    return sorted(k for k, d in ws.column_dimensions.items() if d.hidden)


def xml_hidden(path, sheet_index):
    """Column letters Excel will see as hidden, read from the file's XML."""
    from openpyxl.utils import get_column_letter
    with zipfile.ZipFile(path) as z:
        xml = z.read(f"xl/worksheets/sheet{sheet_index}.xml").decode()
    out = []
    for m in re.finditer(r"<col ([^>]*)/>", xml):
        a = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
        if a.get("hidden") in ("1", "true"):
            out += [get_column_letter(i) for i in range(int(a["min"]), int(a["max"]) + 1)]
    return sorted(out)


class TestHiddenColumns(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, **kw):
        path = self.d / "out.xlsx"
        tabs = {"Researcher's leads": [row(1)], "Small - top 50 (pre-filter)": [row(1), row(2)],
                "Hospitals & Clinics - top 50": [row(3)]}
        write_faculty_output(path, FAC, tabs, {"weights": {}}, all_rows=[row(1)], **kw)
        return path

    def test_default_is_d_and_f_to_w(self):
        self.assertEqual([chr(65 + RESULT_HEADERS.index(h)) for h in DEFAULT_HIDDEN], LETTERS_HIDDEN)
        self.assertEqual([h for h in RESULT_HEADERS if h not in DEFAULT_HIDDEN],
                         ["Rank", "Company", "Size", "Justification", "Company Profile"])

    def test_tabs_hidden_data_kept(self):
        path = self.write()
        wb = openpyxl.load_workbook(path)
        for i, title in enumerate(["Researcher's leads", "Small - top 50 (pre-filter)",
                                   "Hospitals & Clinics - top 50"], start=1):
            ws = wb[title]
            self.assertEqual(hidden_letters(ws), sorted(LETTERS_HIDDEN), title)
            self.assertEqual(xml_hidden(path, i), sorted(LETTERS_HIDDEN), title)   # what Excel reads
            head = [c.value for c in ws[1]]
            self.assertEqual(head, RESULT_HEADERS)                                 # every column still there
            r2 = {h: c.value for h, c in zip(head, ws[2])}
            self.assertEqual((r2["Overall Score"], r2["Website"], r2["Parent Company"]),
                             (0.5, "www.x.com", "Parent"))                         # values in hidden cells
            self.assertGreater(ws.column_dimensions["E"].width, 0)
        for title in ("All Companies", "Run Info"):
            self.assertEqual(hidden_letters(wb[title]), [], title)

    def test_config_choices(self):
        wb = openpyxl.load_workbook(self.write(hidden_columns=[]))
        self.assertEqual(hidden_letters(wb["Small - top 50 (pre-filter)"]), [])
        wb = openpyxl.load_workbook(self.write(hidden_columns=["Website", "Status"]))
        self.assertEqual(hidden_letters(wb["Small - top 50 (pre-filter)"]), ["H", "V"])

    def test_config_reading(self):
        from match_faculty import hidden_columns

        class C:
            def __init__(self, raw):
                self.raw = raw
        self.assertIsNone(hidden_columns(C({})))
        self.assertEqual(hidden_columns(C({"output": {"hidden_columns": []}})), [])
        self.assertEqual(hidden_columns(C({"output": {"hidden_columns": None}})), [])
        from unittest import mock
        with mock.patch("builtins.print") as out:
            got = hidden_columns(C({"output": {"hidden_columns": ["Website", "Webiste"]}}))
        self.assertEqual(got, ["Website"])
        self.assertIn("Webiste", str(out.call_args))
        import yaml
        cfg = yaml.safe_load((Path(__file__).resolve().parent.parent / "config.yaml").read_text(encoding="utf-8"))
        self.assertEqual(cfg["output"]["hidden_columns"], DEFAULT_HIDDEN)


class TestRealRun(unittest.TestCase):
    """match_faculty.py's own output, with the project's config.yaml."""

    def test_match_output(self):
        install_fake_openai()
        with TempProject() as p:
            p.seed_geocodes()
            p.run_enrich()
            self.assertEqual(p.run_match(["--faculty", "Ioulia Valla"]), 0)
            out = p.outputs()[0]
            wb = openpyxl.load_workbook(out)
            tabs = [ws for ws in wb.worksheets if ws.title not in ("All Companies", "Run Info")]
            self.assertTrue(tabs)
            for ws in tabs:
                self.assertEqual(hidden_letters(ws), sorted(LETTERS_HIDDEN), ws.title)
            self.assertTrue(any(ws.max_row > 1 for ws in tabs))     # some tab has companies
            self.assertEqual(hidden_letters(wb["All Companies"]), [])
            from nexus.overlap import read_match_workbook           # the shared-companies app
            book = read_match_workbook(out)
            self.assertGreater(len(book.rows), 0)
            self.assertTrue(book.rows["overall"].notna().any())     # reads hidden columns fine


if __name__ == "__main__":
    unittest.main()
