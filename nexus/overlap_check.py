"""Checks the shared-companies result against the workbooks themselves.

app.py shows its table only when every check here passes. The workbooks are
read again with plain openpyxl and simple rules written out below -
nothing is taken from nexus/overlap.py - so a mistake there shows up as a
failed check instead of a wrong table.

The rules (the same as PRODUCT_SPEC / README describe):
  - a company is a match for a faculty member when it is on a Small / Mid /
    Large top-50 tab, the Hospitals & Clinics tab or the Researcher's leads
    sheet; the newest workbook per faculty member counts
  - one company = the same name once case, spacing and a trailing exchange
    ticker "(NasdaqGS:JAZZ)" are ignored
  - verdict from the research-fit score: 7-9 Best, 5-6 Better, 1-4 Good,
    no score Fit unclear; a tier tab's row before the leads sheet's
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple, Union

import openpyxl
import pandas as pd

LEADS = "Researcher's leads"


@dataclass
class Check:
    name: str
    ok: bool
    info: str = ""


# ---------------------------------------------------------------- simple rules

def _list(title: str) -> Optional[str]:
    t = (title or "").strip()
    if t == LEADS:
        return LEADS
    if t.startswith("Hospitals & Clinics"):
        return "Hospitals & Clinics"
    first = t.split(" ")[0]
    if first in ("Small", "Mid", "Large") and "top" in t:
        return first
    return None


def _key(name) -> str:
    s = re.sub(r"\s*\([A-Za-z]+:[^)]*\)\s*$", "", str(name or ""))
    return re.sub(r"\s+", " ", s).strip().casefold()


def _band(score) -> str:
    try:
        v = int(float(score))
    except (TypeError, ValueError):
        return "Fit unclear"
    if v >= 7:
        return "Best fit"
    if v >= 5:
        return "Better fit"
    return "Good fit"


def _body(text) -> str:
    """A justification without its leading verdict label."""
    return re.sub(r"^\s*\**\s*((best|better|good|strong|moderate|weak) fit|fit unclear)"
                  r"\s*\**\s*[:.\-]?\s*", "", str(text or ""), flags=re.I).strip()


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


# ---------------------------------------------------------------- reading

@dataclass
class _Book:
    faculty: str
    run: str                          # "YYYY-MM-DD HH:MM:SS" or ""
    rows: Dict[str, List[dict]]       # company key -> rows on the lists


def read_raw(name: str, src: Union[str, Path, bytes]) -> _Book:
    data = BytesIO(src) if isinstance(src, (bytes, bytearray)) else src
    wb = openpyxl.load_workbook(data, read_only=True, data_only=True)
    try:
        info = {}
        for r in wb["Run Info"].iter_rows(values_only=True):
            if r and r[0] is not None:
                info[str(r[0]).strip()] = r[1] if len(r) > 1 else None
        faculty = str(info.get("Faculty") or "").strip() or \
            re.split(r"\s+Match\s+", Path(name).stem)[0].strip()
        run = info.get("Run date")
        if isinstance(run, datetime):
            run = run.strftime("%Y-%m-%d %H:%M:%S")
        run = str(run or "").strip()
        if not re.match(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", run):
            run = ""
        rows = defaultdict(list)
        for ws in wb.worksheets:
            lst = _list(ws.title)
            if lst is None:
                continue
            it = ws.iter_rows(values_only=True)
            head = next(it, None)
            if not head or "Company" not in head:
                continue
            col = {h: i for i, h in enumerate(head) if h}

            def cell(r, h):
                i = col.get(h)
                return r[i] if i is not None and i < len(r) else None

            for r in it:
                company = cell(r, "Company")
                if company is None or not str(company).strip():
                    continue
                rows[_key(company)].append({
                    "list": lst, "rank": cell(r, "Rank"),
                    "score": cell(r, "Alignment Score (1-9)"),
                    "overall": _num(cell(r, "Overall Score")),
                    "just": cell(r, "Justification")})
        return _Book(faculty, run[:19], dict(rows))
    finally:
        wb.close()


def newest(books: Iterable[_Book]) -> Dict[str, _Book]:
    """faculty (case ignored) -> its newest workbook; the first one on a tie."""
    out: Dict[str, _Book] = {}
    for b in books:
        k = b.faculty.casefold()
        if k not in out or b.run > out[k].run:
            out[k] = b
    return out


# ---------------------------------------------------------------- the checks

def verify(sources: Sequence[Tuple[str, Union[str, Path, bytes]]], app_books,
           summary: pd.DataFrame, detail: pd.DataFrame, *, faculty: Sequence[str],
           min_faculty: int, verdicts: Sequence[str], lists: Sequence[str],
           excel: Optional[bytes] = None, raw_books: Optional[Iterable[_Book]] = None) -> List[Check]:
    """Every check of the app's result. `sources`: (file name, path or bytes)
    of the workbooks the app read; `app_books`: what the app made of them
    (nexus.overlap.MatchWorkbook, after it chose the newest per faculty);
    raw_books: the workbooks already read with read_raw (instead of sources);
    `faculty`: the faculty selected in the app; summary / detail: the app's
    result for these filters; excel: the app's download."""
    checks: List[Check] = []

    def add(name, ok, info=""):
        checks.append(Check(name, bool(ok), "" if ok else str(info)))

    raw = newest(raw_books if raw_books is not None else (read_raw(n, s) for n, s in sources))
    chosen = {f.casefold() for f in faculty}

    # 1. what was read
    app_by = {b.faculty.casefold(): b for b in app_books}
    add(f"Newest workbook used for each of the {len(raw)} faculty",
        set(app_by) == set(raw) and all(app_by[k].run_date is None and raw[k].run == "" or
                                       (app_by[k].run_date or datetime.min).strftime("%Y-%m-%d %H:%M:%S")
                                       == raw[k].run for k in raw),
        f"app: {sorted(app_by)} / workbooks: {sorted(raw)}")
    wrong = [b.faculty for k, b in app_by.items() if k in raw
             and set(b.rows["key"]) != set(raw[k].rows)]
    n_listed = sum(len(raw[k].rows) for k in raw)
    add(f"Every listed company read ({n_listed} faculty-company pairs)", not wrong,
        f"differs for {wrong[:3]}")

    # 2. what the result should be, with the same filters
    vs, ls = set(verdicts), set(lists)
    per: Dict[str, Dict[str, dict]] = defaultdict(dict)   # key -> faculty -> expectation
    for k, b in raw.items():
        if k not in chosen:
            continue
        for ck, rows in b.rows.items():
            keep = [r for r in rows if r["list"] in ls and _band(r["score"]) in vs]
            if not keep:
                continue
            keep.sort(key=lambda r: (r["list"] == LEADS,
                                     -(r["overall"] if r["overall"] is not None else -1e9)))
            first = keep[0]
            where = []
            for r in keep:
                try:
                    w = f"{r['list']} #{int(r['rank'])}"
                except (TypeError, ValueError):
                    w = r["list"]
                if w not in where:
                    where.append(w)
            overall = [r["overall"] for r in keep if r["overall"] is not None]
            per[ck][b.faculty] = {
                "verdict": _band(first["score"]), "score": _num(first["score"]),
                "where": ", ".join(where), "just": _body(first["just"]),
                "overall": round(max(overall), 3) if overall else None}
    want = {ck: fs for ck, fs in per.items() if len(fs) >= max(1, int(min_faculty))}

    # 3. the table
    got = {}
    for _, r in summary.iterrows():
        got[_key(r["Company"])] = r
    add(f"Same shared companies ({len(want)})", set(got) == set(want),
        f"missing {sorted(set(want) - set(got))[:3]}, extra {sorted(set(got) - set(want))[:3]}")
    both = [k for k in want if k in got]
    bad = [got[k]["Company"] for k in both
           if set(str(got[k]["Faculty"]).split(", ")) != set(want[k])]
    add("Same faculty listed for every company", not bad, bad[:3])
    bad = [got[k]["Company"] for k in both if int(got[k]["Faculty count"]) != len(want[k])]
    add("Faculty count column", not bad, bad[:3])
    bad = []
    for k in both:
        shown = dict(x.split(": ", 1) for x in str(got[k]["Verdicts"]).split("; ") if ": " in x)
        if shown != {f: e["verdict"] for f, e in want[k].items()}:
            bad.append(got[k]["Company"])
    add("Verdict for every faculty (from the research-fit score)", not bad, bad[:3])
    bad = [got[k]["Company"] for k in both if int(got[k]["Best fits"]) !=
           sum(e["verdict"] == "Best fit" for e in want[k].values())]
    add("Best fits column", not bad, bad[:3])
    order = [(-int(a), -int(b)) for a, b in zip(summary["Faculty count"], summary["Best fits"])]
    add("Most shared first, then most Best fits", order == sorted(order))

    def by_score(fs):          # highest overall score first, no score last, then name
        return sorted(fs, key=lambda f: (-(fs[f]["overall"] if fs[f]["overall"] is not None
                                           else -1e9), f.casefold()))
    bad = [got[k]["Company"] for k in both
           if str(got[k]["Faculty"]).split(", ") != by_score(want[k])
           or list(detail.loc[detail["Company"] == got[k]["Company"], "Faculty"]) != by_score(want[k])]
    add("Each company's faculty by overall score, highest first", not bad, bad[:3])
    add("Shared by 3 or more", int((summary["Faculty count"] >= 3).sum()) ==
        sum(len(v) >= 3 for v in want.values()))

    # 4. the detail
    n_want = sum(len(v) for v in want.values())
    add(f"One detail row per company per faculty ({n_want})", len(detail) == n_want,
        f"{len(detail)} rows")
    bad = [c for c in summary["Company"]
           if sorted(detail.loc[detail["Company"] == c, "Faculty"]) !=
           sorted(str(summary.loc[summary["Company"] == c, "Faculty"].iloc[0]).split(", "))]
    add("Company detail found under the name in the table", not bad, bad[:3])
    wrong = defaultdict(list)
    for _, r in detail.iterrows():
        e = want.get(_key(r["Company"]), {}).get(r["Faculty"])
        if e is None:
            wrong["row"].append(r["Company"])
            continue
        if r["Listed on"] != e["where"]:
            wrong["where"].append(r["Company"])
        if r["Verdict"] != e["verdict"]:
            wrong["verdict"].append(r["Company"])
        if _num(r["Alignment (1-9)"]) != e["score"]:
            wrong["score"].append(r["Company"])
        if _num(r["Overall score"]) != e["overall"]:
            wrong["overall"].append(r["Company"])
        if _body(r["Justification"]) != e["just"]:
            wrong["just"].append(r["Company"])
    for key, name in [("row", "Detail rows belong to a listed company"),
                      ("where", "Detail: where it is listed"), ("verdict", "Detail: verdict"),
                      ("score", "Detail: research-fit score"), ("overall", "Detail: overall score"),
                      ("just", "Detail: justification")]:
        add(name, not wrong[key], wrong[key][:3])

    # 5. the download
    if excel is not None:
        try:
            x = pd.read_excel(BytesIO(excel), sheet_name=None)
            ok = (list(x["Shared companies"]["Company"]) == list(summary["Company"])
                  and list(x["Shared companies"]["Faculty"]) == list(summary["Faculty"])
                  and len(x["Details"]) == len(detail))
            info = "differs from the table"
        except Exception as e:                       # noqa: BLE001
            ok, info = False, f"unreadable ({e.__class__.__name__})"
        add("Excel download matches the table", ok, info)
    return checks
