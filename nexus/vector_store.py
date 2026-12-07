"""Embeddings in SQLite: data/cache/embeddings.db.

Replaces embeddings.json, which held every embedding as text (about 4 GB)
and had to be read whole - and turned back into numbers - at the start of
every run: minutes of loading and many GB of memory.

Here each embedding is one row, stored as 32-bit floats (6 KB for 1,536
numbers). A run reads only the rows it asks for. The shortlist search
already converted every embedding to 32-bit floats before comparing, so
storing them that way gives exactly the same results.

SQLite is part of Python: one file, no server, no account, Mac and Windows.
Two runs at once are safe - each only adds rows, and a busy database waits
(timeout) instead of failing.

The first time it opens beside an old embeddings.json, it copies every
entry across (moving through the file in pieces, so memory stays small).
The copy resumes where it stopped if interrupted, and embeddings.json is
left untouched as a backup.
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Dict, Iterator, Optional, Tuple

import numpy as np

DTYPE = np.float32
CHUNK = 32 * 1024 * 1024          # bytes of embeddings.json read at a time
BATCH = 2000                      # rows per transaction while copying

# one entry of json.dumps({key: [numbers]}): "key": [n, n, ...]
_ENTRY = re.compile(r'"((?:[^"\\]|\\.)*)"\s*:\s*(\[[^\]]*\]|null)')


def to_blob(vector) -> Tuple[bytes, int]:
    a = np.asarray(vector, dtype=DTYPE).ravel()
    return a.tobytes(), int(a.size)


def from_blob(blob: bytes, dim: int) -> np.ndarray:
    a = np.frombuffer(blob, dtype=DTYPE)
    if a.size != dim:
        raise ValueError(f"stored embedding has {a.size} numbers, expected {dim}")
    return a


def iter_json_entries(path: Path, start: int = 0) -> Iterator[Tuple[str, Optional[np.ndarray], int]]:
    """(key, numbers or None, byte offset just after the entry) for every
    entry of a {key: [numbers]} JSON file, read in pieces from `start`.

    json.dumps writes ASCII only (non-ASCII is escaped), so one byte is one
    character and the offsets are exact."""
    with open(path, "rb") as fh:
        fh.seek(start)
        offset = start                       # file offset of buf[0]
        buf = ""
        while True:
            data = fh.read(CHUNK)
            buf += data.decode("latin-1")
            pos = 0
            for m in _ENTRY.finditer(buf):
                key = json.loads(f'"{m.group(1)}"')
                body = m.group(2)
                vec = None if body == "null" else parse_numbers(body)
                yield key, vec, offset + m.end()
                pos = m.end()
            if pos:                          # keep the unfinished tail
                offset += pos
                buf = buf[pos:]
            if not data:
                return


def parse_numbers(body: str) -> np.ndarray:
    """'[0.1, -2e-05, ...]' -> float64 array, the same values json.loads gives."""
    inner = body[1:-1].strip()
    if not inner:
        return np.zeros(0)
    return np.array(inner.split(","), dtype=np.float64)


class VectorStore:
    """get / set / save like the JSON caches, for embeddings."""

    def __init__(self, path: Path, legacy_json: Optional[Path] = None, verbose: bool = True):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.verbose = verbose
        self._pending: Dict[str, Tuple[bytes, int]] = {}
        self._con = sqlite3.connect(str(self.path), timeout=120)
        self._con.execute("PRAGMA busy_timeout = 120000")
        self._con.execute("CREATE TABLE IF NOT EXISTS vectors "
                          "(key TEXT PRIMARY KEY, dim INTEGER NOT NULL, vec BLOB NOT NULL)")
        self._con.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
        self._con.commit()
        if legacy_json is not None and Path(legacy_json).exists():
            self.import_json(Path(legacy_json))

    # ---------- meta ----------
    def _meta(self, k: str) -> Optional[str]:
        row = self._con.execute("SELECT v FROM meta WHERE k = ?", (k,)).fetchone()
        return row[0] if row else None

    def _set_meta(self, k: str, v: str) -> None:
        self._con.execute("INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)", (k, v))

    # ---------- one-time copy from embeddings.json ----------
    def import_json(self, src: Path, budget_seconds: Optional[float] = None) -> bool:
        """Copy every entry of an old embeddings.json. True when complete.
        Resumes from the last committed position; never changes `src`."""
        size = src.stat().st_size
        done_tag = f"size={size}"
        if self._meta("json_imported") == done_tag:
            return True
        start = int(self._meta("json_offset") or 0) if self._meta("json_size") == str(size) else 0
        if start == 0:
            self._set_meta("json_size", str(size))
            self._set_meta("json_offset", "0")
            self._set_meta("json_entries", "0")
            self._con.commit()
        seen = int(self._meta("json_entries") or 0)
        if self.verbose:
            print(f"  [cache] moving {src.name} ({size / 1e9:.1f} GB) into {self.path.name} - "
                  f"one time only{', resuming' if start else ''}; the old file is kept as a backup",
                  flush=True)
        t0 = last = time.time()
        rows, end = [], start
        for key, vec, end in iter_json_entries(src, start):
            seen += 1
            if vec is not None:
                blob, dim = to_blob(vec)
                rows.append((key, dim, blob))
            if len(rows) >= BATCH:
                self._commit_import(rows, end, seen)
                rows = []
                if self.verbose and time.time() - last > 10:
                    last = time.time()
                    print(f"  [cache] {end / size:5.1%} copied ({seen:,} embeddings)", flush=True)
                if budget_seconds and time.time() - t0 > budget_seconds:
                    return False
        self._commit_import(rows, end, seen)
        n = self._con.execute("SELECT COUNT(*) FROM vectors").fetchone()[0]
        self._set_meta("json_imported", done_tag)
        self._set_meta("json_imported_entries", str(seen))
        self._con.commit()
        if self.verbose:
            print(f"  [cache] done: {seen:,} embeddings copied, {n:,} in {self.path.name} "
                  f"({time.time() - t0:.0f}s)", flush=True)
        return True

    def _commit_import(self, rows, end: int, seen: int) -> None:
        if rows:
            # an embedding added by a run since keeps its value
            self._con.executemany(
                "INSERT OR IGNORE INTO vectors (key, dim, vec) VALUES (?, ?, ?)", rows)
        self._set_meta("json_offset", str(end))
        self._set_meta("json_entries", str(seen))
        self._con.commit()

    # ---------- the cache interface ----------
    def get(self, key: str) -> Optional[np.ndarray]:
        if key in self._pending:
            return from_blob(*self._pending[key])
        row = self._con.execute("SELECT vec, dim FROM vectors WHERE key = ?", (key,)).fetchone()
        return from_blob(row[0], row[1]) if row else None

    def set(self, key: str, vector) -> None:
        blob, dim = to_blob(vector)
        if key in self._pending and self._pending[key][0] == blob:
            return
        row = self._con.execute("SELECT vec FROM vectors WHERE key = ?", (key,)).fetchone()
        if row and row[0] == blob:
            return
        self._pending[key] = (blob, dim)

    def __contains__(self, key: str) -> bool:
        return self.get(key) is not None

    def __len__(self) -> int:
        n = self._con.execute("SELECT COUNT(*) FROM vectors").fetchone()[0]
        new = [k for k in self._pending
               if not self._con.execute("SELECT 1 FROM vectors WHERE key = ?", (k,)).fetchone()]
        return n + len(new)

    def save(self, force: bool = False) -> None:
        """Write new embeddings (one transaction); nothing to do when none."""
        if not self._pending:
            return
        rows = [(k, d, b) for k, (b, d) in self._pending.items()]
        self._con.executemany(
            "INSERT OR REPLACE INTO vectors (key, dim, vec) VALUES (?, ?, ?)", rows)
        self._con.commit()
        self._pending.clear()

    def close(self) -> None:
        try:
            self.save()
        finally:
            self._con.close()


def main(argv=None) -> int:
    """python -m nexus.vector_store [cache folder] - copy embeddings.json now."""
    folder = Path((argv or sys.argv[1:] or ["data/cache"])[0])
    store = VectorStore(folder / "embeddings.db", legacy_json=folder / "embeddings.json")
    store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
