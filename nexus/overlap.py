"""Companies matched by more than one faculty member, read from the match
workbooks match_faculty.py writes (data/output/<Name> Match <date>.xlsx).

A company is a match for a faculty member when it is LISTED for them: on a
Small / Mid / Large top-50 tab, the Hospitals & Clinics tab or the
Researcher's leads sheet. All Companies (everything scored, listed or not)
is not used.

The verdict is worked out again from the alignment score (7-9 Best fit, 5-6
Better fit, 1-4 Good fit, no score Fit unclear), so workbooks written before
the verdicts were renamed (Strong / Moderate / Weak) read the same way.

Only reads the workbooks - nothing is written, nothing leaves the machine.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import BinaryIO, Dict, Iterable, List, Optional, Tuple, Union

import openpyxl
import pandas as pd

VERDICTS = ["Best fit", "Better fit", "Good fit", "Fit unclear"]
LISTS = ["Small", "Mid", "Large", "Hospitals & Clinics", "Researcher's leads"]
LEADS_SHEET = "Researcher's leads"


def verdict(score) -> str:
    """The verdict for a 1-9 alignment score, as match_faculty.verdict."""
    try:
        v = int(float(score))
    except (TypeError, ValueError):
        return "Fit unclear"
    return "Best fit" if v >= 7 else "Better fit" if v >= 5 else "Good fit"


def list_of(sheet_title: str) -> Optional[str]:
    """Which list a sheet is ("Mid ($100m-$1bn) - top 50" -> "Mid"), or None
    for sheets that are not a list of matches (All Companies, Run Info)."""
    t = (sheet_title or "").strip()
    if t == LEADS_SHEET:
        return LEADS_SHEET
    if t.startswith("Hospitals & Clinics"):
        return "Hospitals & Clinics"
    for tier in ("Small", "Mid", "Large"):
        if t.startswith(tier + " ") and "top" in t:
            return tier
    return None


_TICKER = re.compile(r"\s*\([A-Za-z]+:[^)]*\)\s*$")
# a verdict at the start of a justification, old or new wording
_LEADING_VERDICT = re.compile(
    r"^\s*\**\s*(best fit|better fit|good fit|strong fit|moderate fit|weak fit|fit unclear)"
    r"\s*\**\s*[:.\-]?\s*", re.I)


def relabel(justification, verdict_now: str):
    """The justification starting with the current verdict: a workbook from
    before the rename says "Strong fit: ..." - shown as "Best fit: ..."."""
    if not isinstance(justification, str) or not justification.strip():
        return justification
    body, n = _LEADING_VERDICT.subn("", justification.strip(), count=1)
    return f"{verdict_now}: {body}" if n else justification


def company_key(name) -> str:
    """One key per company: case, spacing and a trailing exchange ticker
    ignored - "Jazz Pharmaceuticals plc (NasdaqGS:JAZZ)" = "jazz
    pharmaceuticals plc"."""
    s = _TICKER.sub("", str(name or ""))
    return re.sub(r"\s+", " ", s).strip().casefold()


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


@dataclass
class MatchWorkbook:
    faculty: str
    run_date: Optional[datetime]
    source: str                       # file name, for messages
    rows: pd.DataFrame = field(repr=False)   # one row per listed company per list

    @property
    def label(self) -> str:
        when = self.run_date.strftime("%Y-%m-%d %H:%M") if self.run_date else "date unknown"
        return f"{self.faculty} ({when})"


class NotAMatchWorkbook(ValueError):
    pass


ROW_COLUMNS = ["faculty", "key", "company", "list", "rank", "verdict", "alignment",
               "overall", "size", "organisation_type", "website", "distance_miles",
               "justification"]


def read_match_workbook(src: Union[str, Path, BinaryIO], name: Optional[str] = None) -> MatchWorkbook:
    """Read one match workbook. `src` is a path or an open file (an upload);
    `name` is the file name to report when src has none."""
    fname = name or Path(str(getattr(src, "name", src))).name
    try:
        wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
    except Exception as e:                      # noqa: BLE001 - any unreadable file
        raise NotAMatchWorkbook(f"{fname}: not a readable .xlsx file ({e.__class__.__name__})") from e
    try:
        if "Run Info" not in wb.sheetnames:
            raise NotAMatchWorkbook(f"{fname}: no Run Info sheet - not a BridgeAI match workbook")
        info = {}
        for r in wb["Run Info"].iter_rows(values_only=True):
            if r and r[0] is not None:
                info[str(r[0]).strip()] = r[1] if len(r) > 1 else None
        faculty = str(info.get("Faculty") or "").strip()
        if not faculty:                         # fall back to "<Name> Match <date>.xlsx"
            faculty = re.split(r"\s+Match\s+", Path(fname).stem)[0].strip() or Path(fname).stem
        run_date = info.get("Run date")
        if isinstance(run_date, str):
            try:
                run_date = datetime.strptime(run_date.strip()[:19], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                run_date = None
        elif not isinstance(run_date, datetime):
            run_date = None

        rows, lists_seen = [], 0
        for ws in wb.worksheets:
            kind = list_of(ws.title)
            if kind is None:
                continue
            lists_seen += 1
            it = ws.iter_rows(values_only=True)
            header = next(it, None)
            if not header or "Company" not in header:
                continue
            col = {h: i for i, h in enumerate(header) if h}

            def get(r, h):
                i = col.get(h)
                return r[i] if i is not None and i < len(r) else None

            for r in it:
                company = get(r, "Company")
                if company is None or not str(company).strip():
                    continue
                align = get(r, "Alignment Score (1-9)")
                rows.append({
                    "faculty": faculty, "key": company_key(company),
                    "company": str(company).strip(), "list": kind,
                    "rank": get(r, "Rank"), "verdict": verdict(align),
                    "alignment": _num(align), "overall": _num(get(r, "Overall Score")),
                    "size": get(r, "Size"), "organisation_type": get(r, "Organisation Type"),
                    "website": get(r, "Website"), "distance_miles": _num(get(r, "Distance (mi)")),
                    "justification": relabel(get(r, "Justification"), verdict(align)),
                })
        if not lists_seen:
            raise NotAMatchWorkbook(f"{fname}: no top-50 or leads sheets - not a BridgeAI match workbook")
    finally:
        wb.close()
    return MatchWorkbook(faculty, run_date, fname, pd.DataFrame(rows, columns=ROW_COLUMNS))


def latest_per_faculty(books: Iterable[MatchWorkbook]) -> Tuple[List[MatchWorkbook], List[str]]:
    """One workbook per faculty member - the newest run. -> (kept, notes on
    the ones set aside)."""
    best: Dict[str, MatchWorkbook] = {}
    notes = []
    for b in books:
        k = b.faculty.casefold()
        cur = best.get(k)
        if cur is None:
            best[k] = b
            continue
        newer = (b.run_date or datetime.min) > (cur.run_date or datetime.min)
        keep, drop = (b, cur) if newer else (cur, b)
        best[k] = keep
        notes.append(f"{drop.source} set aside: {keep.source} is a newer run for {keep.faculty}.")
    return sorted(best.values(), key=lambda b: b.faculty.casefold()), notes


def _where(g: pd.DataFrame) -> str:
    """'Mid #3, Researcher's leads #1' - where a company appears for one faculty."""
    parts = []
    for _, r in g.iterrows():
        rank = r["rank"]
        try:
            parts.append(f"{r['list']} #{int(rank)}")
        except (TypeError, ValueError):
            parts.append(str(r["list"]))
    return ", ".join(dict.fromkeys(parts))


def shared_companies(books: Iterable[MatchWorkbook], min_faculty: int = 2,
                     verdicts: Optional[Iterable[str]] = None,
                     lists: Optional[Iterable[str]] = None) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """-> (summary, detail).

    summary: one row per company listed for at least `min_faculty` faculty
      members - Company, Faculty count, Faculty ("Na Li, Sharon Casavant"),
      Verdicts ("Na Li: Best fit; Sharon Casavant: Good fit"), Best fits.
    detail: one row per company per faculty member - where it is listed,
      the verdict, scores and the justification.
    Within a company, faculty are in order of their overall score for it,
    highest first (no score last; a tie by name), in both.

    `verdicts` / `lists` keep only matches with those verdicts / on those
    lists (None = all)."""
    books = list(books)
    frames = [b.rows for b in books if not b.rows.empty]
    empty_s = pd.DataFrame(columns=["Company", "Faculty count", "Faculty", "Verdicts", "Best fits"])
    empty_d = pd.DataFrame(columns=["Company", "Faculty", "Verdict", "Alignment (1-9)", "Listed on",
                                    "Overall score", "Size", "Organisation type", "Website",
                                    "Distance (mi)", "Justification"])
    if not frames:
        return empty_s, empty_d
    rows = pd.concat(frames, ignore_index=True)
    if verdicts is not None:
        rows = rows[rows["verdict"].isin(set(verdicts))]
    if lists is not None:
        rows = rows[rows["list"].isin(set(lists))]
    if rows.empty:
        return empty_s, empty_d

    # one row per company per faculty: where it is listed, its best overall
    # score; scores and justification from a tier tab before the leads sheet
    rows = rows.assign(_leads=(rows["list"] == LEADS_SHEET))
    per = []
    for (key, fac), g in rows.groupby(["key", "faculty"], sort=False):
        g = g.sort_values(["_leads", "overall"], ascending=[True, False], na_position="last")
        first = g.iloc[0]
        overall = g["overall"].max()
        per.append({
            "key": key, "Company": first["company"], "Faculty": fac,
            "Verdict": first["verdict"], "Alignment (1-9)": first["alignment"],
            "Listed on": _where(g), "Overall score": None if pd.isna(overall) else round(float(overall), 3),
            "Size": first["size"], "Organisation type": first["organisation_type"],
            "Website": first["website"], "Distance (mi)": first["distance_miles"],
            "Justification": first["justification"],
        })
    detail = pd.DataFrame(per)
    # within a company: highest overall score first, no score last, then name
    detail["_s"] = -pd.to_numeric(detail["Overall score"], errors="coerce").fillna(-1e9)
    detail["_f"] = detail["Faculty"].str.casefold()

    summary = []
    for key, g in detail.groupby("key", sort=False):
        g = g.sort_values(["_s", "_f"])
        n = g["Faculty"].nunique()
        if n < max(1, int(min_faculty)):
            continue
        summary.append({
            "key": key,
            "Company": g["Company"].iloc[0],
            "Faculty count": n,
            "Faculty": ", ".join(g["Faculty"]),
            "Verdicts": "; ".join(f"{f}: {v}" for f, v in zip(g["Faculty"], g["Verdict"])),
            "Best fits": int((g["Verdict"] == "Best fit").sum()),
        })
    if not summary:
        return empty_s, empty_d
    summary = pd.DataFrame(summary).sort_values(
        ["Faculty count", "Best fits", "Company"], ascending=[False, False, True],
        key=lambda s: s.str.casefold() if s.name == "Company" else s)
    keep = list(summary["key"])
    detail = detail[detail["key"].isin(set(keep))].copy()
    # one name per company everywhere: a faculty member's workbook may spell
    # it with a ticker ("X (NYSE:X)") and another without - the detail rows
    # must still be found by the name the table shows
    detail["Company"] = detail["key"].map(dict(zip(summary["key"], summary["Company"])))
    detail["_o"] = detail["key"].map({k: i for i, k in enumerate(keep)})
    detail = detail.sort_values(["_o", "_s", "_f"]).drop(columns=["_o", "_s", "_f", "key"])
    summary = summary.drop(columns=["key"]).reset_index(drop=True)
    return summary, detail.reset_index(drop=True)


def to_excel(summary: pd.DataFrame, detail: pd.DataFrame, faculty: List[str], path_or_buffer) -> None:
    """The result as a workbook: Shared companies, Details, Faculty included."""
    with pd.ExcelWriter(path_or_buffer, engine="openpyxl") as w:
        summary.to_excel(w, index=False, sheet_name="Shared companies")
        detail.to_excel(w, index=False, sheet_name="Details")
        pd.DataFrame({"Faculty included": faculty}).to_excel(w, index=False, sheet_name="Faculty")
        for ws in w.book.worksheets:
            ws.freeze_panes = "A2"
            for col in ws.columns:
                width = max(len(str(c.value or "")) for c in list(col)[:200])
                ws.column_dimensions[col[0].column_letter].width = min(60, max(10, width + 2))
