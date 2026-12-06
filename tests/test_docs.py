"""PRODUCT_SPEC.md section 9 and Appendix A list every test group and every
test; README, COMMANDS and PRODUCT_SPEC state the total. These fail when a
test is added or removed and the docs were not brought up to date
(regenerate Appendix A with: python run_tests.py --catalogue)."""
import re
import unittest
from pathlib import Path

import run_tests

ROOT = Path(__file__).resolve().parent.parent
SPEC = (ROOT / "PRODUCT_SPEC.md").read_text(encoding="utf-8")


class TestDocsMatchTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.cat = run_tests.catalogue()
        cls.total = sum(len(v) for v in cls.cat.values())

    def test_section9_table(self):
        rows = re.findall(r"^\|\s*\d+\s*\|\s*\*\*(.+?)\*\*.*?\|\s*(\d+)\s*\|", SPEC, re.M)
        table = {label: int(n) for label, n in rows}
        self.assertEqual(set(table), set(self.cat), "groups in section 9 differ from run_tests.SUITES")
        for label, tests in self.cat.items():
            self.assertEqual(table[label], len(tests), label)

    def test_appendix_is_current(self):
        self.assertIn("## Appendix A", SPEC)
        appendix = SPEC.split("## Appendix A", 1)[1].split("\n", 1)[1].strip()
        self.assertEqual(appendix, run_tests.catalogue_markdown().strip(),
                         "Appendix A is out of date - run: python run_tests.py --catalogue")

    def test_totals_stated(self):
        for f in ("README.md", "COMMANDS.md", "PRODUCT_SPEC.md"):
            said = set(re.findall(r"(\d+) tests", (ROOT / f).read_text(encoding="utf-8")))
            said -= {str(len(t)) for t in self.cat.values()}        # per-group counts in the spec
            self.assertEqual(said, {str(self.total)}, f)


if __name__ == "__main__":
    unittest.main()
