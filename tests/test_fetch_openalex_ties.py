"""Tests for fetch_openalex_ties.py with the network call replaced."""
from __future__ import annotations

import unittest

import fetch_openalex_ties as F


class TestQuestions(unittest.TestCase):

    def test_funded_and_coauthored_filters(self):
        q = F.questions({"funder": "F1", "institution": "I1"}, 2026)
        self.assertEqual(q["funded_past"],
                         ("awards.funder_id:F1,publication_year:2005-2023", "authorships.institutions.id"))
        self.assertEqual(q["funded_recent"][0], "awards.funder_id:F1,publication_year:2024-2026")
        self.assertEqual(q["coauthored_by_year"],
                         ("authorships.institutions.lineage:I1,publication_year:2005-2026", "publication_year"))
        self.assertEqual(len(q), 6)

    def test_only_the_roles_the_company_has(self):
        self.assertEqual(set(F.questions({"funder": None, "institution": "I1"}, 2026)),
                         {"coauthored_past", "coauthored_recent", "coauthored_by_year"})
        self.assertEqual(set(F.questions({"funder": "F1", "institution": None}, 2026)),
                         {"funded_past", "funded_recent", "funded_by_year"})


class TestGroupBy(unittest.TestCase):

    def setUp(self):
        self._get, self._pause = F.get, F.PAUSE
        F.PAUSE = 0

    def tearDown(self):
        F.get, F.PAUSE = self._get, self._pause

    def test_follows_the_cursor_and_keeps_every_group(self):
        pages = {"*": {"meta": {"count": 9, "next_cursor": "c2"},
                       "group_by": [{"key": "https://openalex.org/I1", "count": 5}]},
                 "c2": {"meta": {"count": 9, "next_cursor": None},
                        "group_by": [{"key": "https://openalex.org/I2", "count": 4}]}}
        F.get = lambda path, params, key: pages[params["cursor"]]
        r = F.group_by("x", "authorships.institutions.id", "k")
        self.assertEqual(r["count"], 9)
        self.assertEqual([g["count"] for g in r["groups"]], [5, 4])

    def test_out_of_budget_is_raised(self):
        def full(*a):
            raise F.OutOfBudget("429")
        F.get = full
        with self.assertRaises(F.OutOfBudget):
            F.group_by("x", "publication_year", "k")

    def test_short_id(self):
        self.assertEqual(F.short_id("https://openalex.org/I123"), "I123")


class TestRefresh(unittest.TestCase):
    """Saved answers: reused, asked again when the question changed (a new
    year), when older than --older-than, or with --refresh (resumable)."""

    ORG = {"institution": "I9", "funder": None, "name": "Acme", "names": ["Acme"],
           "website": None, "city": None}

    def setUp(self):
        import tempfile
        from pathlib import Path
        self.dir = Path(tempfile.mkdtemp())
        self.saved = {k: getattr(F, k) for k in
                      ("OUT", "PAUSE", "api_key", "organisations", "candidates",
                       "group_by", "lookup_institutions")}
        F.OUT, F.PAUSE = self.dir, 0
        F.api_key = lambda: "k"
        F.organisations = lambda: [self.ORG]
        F.candidates = lambda orgs: list(orgs)
        F.lookup_institutions = lambda ids, key, cache: {}
        self.asked = []
        self.budget = None

        def fake(flt, field, key):
            if self.budget is not None and len(self.asked) >= self.budget:
                raise F.OutOfBudget("429")
            self.asked.append(flt)
            return {"count": len(self.asked), "groups": [{"key": "https://openalex.org/I1", "count": 1}]}
        F.group_by = fake

    def tearDown(self):
        import shutil
        for k, v in self.saved.items():
            setattr(F, k, v)
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_main(self, *argv):
        import io, sys, contextlib
        old = sys.argv
        sys.argv = ["fetch_openalex_ties.py", *argv]
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                rc = F.main()
        finally:
            sys.argv = old
        return rc, out.getvalue()

    def answers(self):
        return sorted(p.name for p in self.dir.glob("I9_*.json"))

    def age(self, days):
        """Make every saved answer look `days` old (old-style: no fetched_at)."""
        import json, os, time
        for p in self.dir.glob("I9_*.json"):
            d = json.loads(p.read_text(encoding="utf-8"))
            d.pop("fetched_at", None)
            p.write_text(json.dumps(d), encoding="utf-8")
            t = time.time() - days * 86400
            os.utime(p, (t, t))

    def test_saved_answers_are_reused(self):
        self.assertEqual(self.run_main()[0], 0)
        self.assertEqual(len(self.asked), 3)              # one role: 3 questions
        self.assertEqual(len(self.answers()), 3)
        self.run_main()
        self.assertEqual(len(self.asked), 3)              # nothing asked again

    def test_new_answers_say_when_they_were_fetched(self):
        import json
        self.run_main()
        d = json.loads((self.dir / self.answers()[0]).read_text(encoding="utf-8"))
        self.assertIn("fetched_at", d)
        self.assertIn("filter", d)
        self.assertEqual(list(self.dir.glob("*.tmp")), [])

    def test_a_new_year_re_asks_the_questions_that_changed(self):
        import json
        self.run_main()
        for p in self.dir.glob("I9_*.json"):              # as if saved last year
            d = json.loads(p.read_text(encoding="utf-8"))
            last = str(F.date.today().year - 1)
            d["filter"] = d["filter"].replace(str(F.date.today().year), last)
            p.write_text(json.dumps(d), encoding="utf-8")
        self.asked.clear()
        rc, out = self.run_main()
        self.assertEqual(len(self.asked), 2)              # recent + per year; 2005-2023 unchanged
        self.assertIn("question changed (new year) 2", out)

    def test_older_than(self):
        self.run_main()
        self.age(40)
        self.asked.clear()
        self.run_main("--older-than", "60")
        self.assertEqual(self.asked, [])                  # 40 days old: kept
        rc, out = self.run_main("--older-than", "30")
        self.assertEqual(len(self.asked), 3)              # older than 30: asked again
        self.assertIn("older than 30 days 3", out)
        self.asked.clear()
        self.run_main("--older-than", "30")
        self.assertEqual(self.asked, [])                  # just fetched: kept

    def test_refresh_resumes_after_running_out_and_keeps_old_answers(self):
        import json
        self.run_main()
        self.age(1)
        self.asked.clear()
        self.budget = 1                                   # allowance runs out after one answer
        rc, _ = self.run_main("--refresh")
        self.assertEqual(rc, 2)
        self.assertTrue((self.dir / F.REFRESH_MARK).exists())
        self.assertEqual(len(self.answers()), 3)          # the two not yet refreshed are kept
        self.budget = None
        self.asked.clear()
        rc, out = self.run_main("--refresh")              # the next day
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.asked), 2)              # only the two not yet refreshed
        self.assertFalse((self.dir / F.REFRESH_MARK).exists())
        for p in self.dir.glob("I9_*.json"):
            self.assertIn("fetched_at", json.loads(p.read_text(encoding="utf-8")))

    def test_a_cut_off_answer_is_asked_again(self):
        self.run_main()
        p = self.dir / self.answers()[0]
        p.write_text('{"org": {"institution"', encoding="utf-8")
        self.asked.clear()
        self.run_main()
        self.assertEqual(len(self.asked), 1)

    def test_older_than_must_not_be_negative(self):
        import io, contextlib
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.run_main("--older-than", "-1")


if __name__ == "__main__":
    unittest.main()
