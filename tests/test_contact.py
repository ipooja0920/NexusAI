"""The contact address sent to SEC / OpenAlex / ClinicalTrials.gov comes
from CONTACT_EMAIL in .env - never from the code, which is on GitHub."""
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from nexus import contact

ROOT = Path(__file__).resolve().parent.parent
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
FETCH = ["fetch_sec_xbrl.py", "fetch_openalex.py", "fetch_openalex_ties.py",
         "fetch_clinicaltrials.py"]


class TestContact(unittest.TestCase):

    def test_user_agent(self):
        self.assertEqual(contact.user_agent("BridgeAI-UConn", "x@example.org"),
                         "BridgeAI-UConn (x@example.org)")
        self.assertEqual(contact.user_agent("BridgeAI-UConn", None), "BridgeAI-UConn")

    def test_read_from_environment(self):
        with mock.patch.dict(os.environ, {"CONTACT_EMAIL": "  x@example.org "}), \
                mock.patch.object(contact, "_ENV", ROOT / "no-such.env"):
            self.assertEqual(contact.contact_email(), "x@example.org")
        with mock.patch.dict(os.environ, {"CONTACT_EMAIL": ""}), \
                mock.patch.object(contact, "_ENV", ROOT / "no-such.env"):
            self.assertIsNone(contact.contact_email())

    def test_no_address_in_the_code(self):
        for f in FETCH:
            text = (ROOT / f).read_text(encoding="utf-8")
            found = [m for m in EMAIL.findall(text) if not m.endswith("example.com")]
            self.assertEqual(found, [], f)
            self.assertIn("nexus.contact", text, f)

    def test_sec_stops_without_contact(self):
        import fetch_sec_xbrl
        with mock.patch.object(fetch_sec_xbrl, "CONTACT", None), \
                mock.patch("sys.argv", ["fetch_sec_xbrl.py"]), \
                mock.patch("builtins.print") as out:
            self.assertEqual(fetch_sec_xbrl.main(), 1)
        self.assertIn("CONTACT_EMAIL", str(out.call_args))


if __name__ == "__main__":
    unittest.main()
