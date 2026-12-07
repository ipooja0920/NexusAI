"""Embeddings in SQLite (nexus/vector_store.py): the one-time copy of
embeddings.json is exact and resumable, the old file is never changed, the
shortlist gives exactly the same results as before, and two runs can write
at the same time."""
import hashlib
import json
import multiprocessing
import random
import tempfile
import unittest
from pathlib import Path

import numpy as np

from nexus import vector_store as vs
from nexus.prefilter import rank_by_similarity, rank_by_weighted_queries


def key(i):
    return hashlib.sha256(f"text {i}".encode()).hexdigest()


def write_json(path, n, dim=1536, seed=1):
    rng = random.Random(seed)
    data = {key(i): [rng.uniform(-0.1, 0.1) for _ in range(dim)] for i in range(n)}
    data[key(n)] = [1e-05, -2.5e-07, 0.0, 1.0] + [0.0] * (dim - 4)       # exponents, zeros
    Path(path).write_text(json.dumps(data), encoding="utf-8")            # exactly as JsonCache.save
    return data


def _writer(db, start, n, dim):
    store = vs.VectorStore(Path(db), verbose=False)
    for i in range(start, start + n):
        store.set(key(i), [float(i)] * dim)
        if i % 10 == 0:
            store.save()
    store.close()


class TestImport(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_copy_is_exact(self):
        src = self.d / "embeddings.json"
        data = write_json(src, 300)
        before = (src.stat().st_size, hashlib.sha256(src.read_bytes()).hexdigest())
        store = vs.VectorStore(self.d / "embeddings.db", legacy_json=src, verbose=False)
        self.assertEqual(len(store), len(data))
        for k, v in data.items():
            got = store.get(k)
            want = np.asarray(v, dtype=np.float32)          # what the shortlist used before
            self.assertEqual(got.dtype, np.float32)
            self.assertTrue(np.array_equal(got, want), k)  # bit for bit
        self.assertEqual((src.stat().st_size, hashlib.sha256(src.read_bytes()).hexdigest()), before)
        store.close()

    def test_entries_split_across_pieces(self):
        src = self.d / "embeddings.json"
        data = write_json(src, 60, dim=97)
        old = vs.CHUNK
        try:
            for chunk in (7, 64, 1000, 4097):                # entries cut at every kind of place
                vs.CHUNK = chunk
                got = {k: v for k, v, _ in vs.iter_json_entries(src)}
                self.assertEqual(set(got), set(data), chunk)
                for k in data:
                    self.assertEqual(list(got[k]), data[k], chunk)
        finally:
            vs.CHUNK = old

    def test_resume_after_interruption(self):
        src = self.d / "embeddings.json"
        data = write_json(src, 120, dim=64)
        old = (vs.BATCH, vs.CHUNK)
        vs.BATCH, vs.CHUNK = 10, 2048
        try:
            store = vs.VectorStore(self.d / "embeddings.db", verbose=False)
            self.assertFalse(store.import_json(src, budget_seconds=-1))   # stops after 1 batch
            part = len(store)
            self.assertTrue(0 < part < len(data))
            store.close()
            store = vs.VectorStore(self.d / "embeddings.db", legacy_json=src, verbose=False)
            self.assertEqual(len(store), len(data))
            self.assertEqual(store._meta("json_imported_entries"), str(len(data)))
            for k, v in data.items():
                self.assertTrue(np.array_equal(store.get(k), np.asarray(v, np.float32)))
            store.close()
        finally:
            vs.BATCH, vs.CHUNK = old

    def test_copied_once_only(self):
        src = self.d / "embeddings.json"
        write_json(src, 20, dim=8)
        vs.VectorStore(self.d / "embeddings.db", legacy_json=src, verbose=False).close()
        store = vs.VectorStore(self.d / "embeddings.db", verbose=False)
        store.set(key(0), [9.0] * 8)                       # a newer value, saved by a run
        store.close()
        store = vs.VectorStore(self.d / "embeddings.db", legacy_json=src, verbose=False)
        self.assertEqual(float(store.get(key(0))[0]), 9.0)   # not copied over again
        store.close()

    def test_damaged_json(self):
        src = self.d / "embeddings.json"
        data = write_json(src, 30, dim=8)
        raw = src.read_text()
        src.write_text(raw[: len(raw) // 2])                # cut off half way
        store = vs.VectorStore(self.d / "embeddings.db", legacy_json=src, verbose=False)
        self.assertTrue(0 < len(store) < len(data))         # what is whole is kept
        store.close()

    def test_no_json_no_problem(self):
        store = vs.VectorStore(self.d / "embeddings.db", legacy_json=self.d / "missing.json",
                               verbose=False)
        self.assertEqual(len(store), 0)
        self.assertIsNone(store.get("x"))
        store.close()


class TestStore(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "embeddings.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_set_get_save(self):
        s = vs.VectorStore(self.db, verbose=False)
        s.set("a", [0.25, 0.5])
        self.assertTrue(np.array_equal(s.get("a"), np.asarray([0.25, 0.5], np.float32)))  # before save
        self.assertEqual(len(s), 1)
        s.save()
        s.close()
        s = vs.VectorStore(self.db, verbose=False)
        self.assertTrue(np.array_equal(s.get("a"), np.asarray([0.25, 0.5], np.float32)))
        self.assertIn("a", s)
        self.assertNotIn("b", s)
        s.close()

    def test_unchanged_value_writes_nothing(self):
        s = vs.VectorStore(self.db, verbose=False)
        s.set("a", [1.0, 2.0])
        s.save()
        s.set("a", [1.0, 2.0])
        self.assertEqual(s._pending, {})
        s.close()

    def test_two_runs_writing_at_once(self):
        ctx = multiprocessing.get_context("spawn")
        vs.VectorStore(self.db, verbose=False).close()
        ps = [ctx.Process(target=_writer, args=(str(self.db), 0, 60, 16)),
              ctx.Process(target=_writer, args=(str(self.db), 60, 60, 16))]
        for p in ps:
            p.start()
        for p in ps:
            p.join(120)
            self.assertEqual(p.exitcode, 0)
        s = vs.VectorStore(self.db, verbose=False)
        self.assertEqual(len(s), 120)                        # nobody's rows lost
        self.assertEqual(float(s.get(key(77))[0]), 77.0)
        s.close()

    def test_shortlist_identical(self):
        """Ranking from stored embeddings = ranking from the original lists."""
        rng = random.Random(3)
        vecs = [[rng.gauss(0, 1) for _ in range(256)] for _ in range(400)]
        vecs[5] = None
        s = vs.VectorStore(self.db, verbose=False)
        for i, v in enumerate(vecs):
            if v is not None:
                s.set(key(i), v)
        s.save()
        stored = [s.get(key(i)) if vecs[i] is not None else None for i in range(len(vecs))]
        q = [rng.gauss(0, 1) for _ in range(256)]
        self.assertEqual(rank_by_similarity(q, stored), rank_by_similarity(q, vecs))
        qs = [[rng.gauss(0, 1) for _ in range(256)] for _ in range(5)]
        self.assertEqual(rank_by_weighted_queries(qs, [1, .6, .4, 1, 0], stored),
                         rank_by_weighted_queries(qs, [1, .6, .4, 1, 0], vecs))
        s.close()


if __name__ == "__main__":
    unittest.main()
