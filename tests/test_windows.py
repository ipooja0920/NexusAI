"""Windows: what would break on a Windows PC that these Mac / Linux runs
would not show - paths that exist only on Mac / Linux, and the PowerShell
version of run_enrich.sh."""
import ast
import re
import tempfile
import unittest
from pathlib import Path

import fetch_openalex_ties as F

ROOT = Path(__file__).resolve().parent.parent
PS1 = ROOT / "run_enrich.ps1"


def pipeline_scripts():
    return sorted(list(ROOT.glob("*.py")) + list((ROOT / "nexus").glob("*.py")))


def mac_only_paths(path):
    """String constants (not docstrings) that name /tmp or /dev/null."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    docstrings = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                and n.body and isinstance(n.body[0], ast.Expr) \
                and isinstance(n.body[0].value, ast.Constant):
            docstrings.add(id(n.body[0].value))
    return [f"{Path(path).name}: {n.value[:50]!r}" for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in docstrings and re.search(r"/(tmp|dev/null)\b", n.value)]


class TestWindows(unittest.TestCase):

    def test_openalex_test_option_uses_the_system_temp_folder(self):
        """fetch_openalex_ties.py --test once wrote to /tmp, which does not exist on Windows."""
        self.assertEqual(F.TEST_LOOKUP_CACHE.parent, Path(tempfile.gettempdir()))

    def test_no_mac_only_paths_in_the_code(self):
        """No script uses /tmp or /dev/null (docstrings and comments aside)."""
        self.assertEqual([x for f in pipeline_scripts() for x in mac_only_paths(f)], [])

    def test_the_check_finds_a_mac_only_path(self):
        """The check above catches the old fetch_openalex_ties.py line."""
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "old.py"
            f.write_text('"""Docs may say /tmp."""\n'
                         'x = lookup(ids, key, Path("/tmp/oa_lookup_test.json"))\n',
                         encoding="utf-8")
            self.assertEqual(len(mac_only_paths(f)), 1)

    def test_powershell_script_is_plain_ascii(self):
        """Windows PowerShell 5.1 reads a script without a BOM in the old
        Windows code page: any accented letter or dash would be garbled."""
        data = PS1.read_bytes()
        self.assertEqual([b for b in data if b > 127], [])

    def test_powershell_script_runs_what_run_enrich_sh_runs(self):
        """Combine, then enrich with the options passed on; logs as on the
        Mac; the PC kept awake and released again."""
        ps = PS1.read_text(encoding="ascii")
        self.assertLess(ps.index("'combine_companies.py'"), ps.index("'enrich_companies.py'"))
        self.assertIn("$ScriptArgs += $EnrichArgs", ps)
        self.assertIn("combine_last.log", ps)
        self.assertIn('"enrich_$Stamp.log"', ps)
        self.assertIn("'^Done in'", ps)
        self.assertIn("SetThreadExecutionState($ES_CONTINUOUS -bor $ES_SYSTEM_REQUIRED)", ps)
        self.assertIn("SetThreadExecutionState($ES_CONTINUOUS)", ps.split("finally", 1)[1])
        self.assertIn("$env:PYTHONUTF8 = '1'", ps)
        sh = (ROOT / "run_enrich.sh").read_text(encoding="utf-8")
        self.assertIn("combine_companies.py", sh)
        self.assertIn("enrich_companies.py", sh)


if __name__ == "__main__":
    unittest.main()
