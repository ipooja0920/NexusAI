"""Automatic QA of what a run just wrote - the workbook from
match_faculty.py and the enriched file from enrich_companies.py.

Each run calls these at the end and prints "QA passed: N/N" or the checks
that failed. The rules are written out here from config.yaml and the
product spec; the score formulas are re-computed independently rather than
by calling the code being checked, so a mistake there shows up here.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import List

import openpyxl

from nexus.years import year_setting

LEADS = "Researcher's leads"
PROVIDERS = {"Hospital / health system", "Clinic / care provider"}
ORG_TYPES = {"Company", "Contract manufacturer"} | PROVIDERS
NO_SITE = {"", "-", "--", "n/a", "na", "nan", "none", "null"}
WEBSITE_NOTE = "Capital IQ has no website"
LABELS = ("Best fit", "Better fit", "Good fit", "Fit unclear")


@dataclass
class Check:
    name: str
    ok: bool
    info: str = ""


def _band(score) -> str:
    try:
        v = int(float(score))
    except (TypeError, ValueError):
        return "Fit unclear"
    return "Best fit" if v >= 7 else "Better fit" if v >= 5 else "Good fit"


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


def report(label: str, checks: List[Check]) -> bool:
    """Print the result; True when every check passed."""
    failed = [c for c in checks if not c.ok]
    if not failed:
        print(f"\n  [QA] {label}: passed {len(checks)}/{len(checks)} checks")
        return True
    print(f"\n  [QA] {label}: FAILED {len(failed)} of {len(checks)} checks - review before using it:")
    for c in failed:
        print(f"    - {c.name}: {c.info}")
    return False


def summary_line(checks: List[Check]) -> str:
    failed = [c for c in checks if not c.ok]
    if not failed:
        return f"passed {len(checks)}/{len(checks)} checks"
    return (f"FAILED {len(failed)} of {len(checks)}: "
            + "; ".join(f"{c.name} ({c.info})" for c in failed))[:2000]


# ======================================================================
# Match workbook
# ======================================================================

def check_match_workbook(path, cfg) -> List[Check]:
    """Every rule a match workbook must meet. `cfg` is nexus.settings.Settings."""
    from nexus.scoring import first_person            # the tested voice rule
    checks: List[Check] = []

    def add(name, problems, limit=3):
        checks.append(Check(name, not problems, "; ".join(map(str, problems[:limit]))
                            + (f" (+{len(problems) - limit} more)" if len(problems) > limit else "")))

    funnel, raw = cfg.funnel, cfg.raw
    top_n = int(funnel.get("final_top_n", 50))
    by_tier = funnel.get("min_alignment_by_tier") or {}
    floor_default = funnel.get("min_alignment", 0) or 0
    prov_floor = float(funnel.get("min_alignment_providers", 4) or 0)
    excluded = set(funnel.get("exclude_status") or [])
    order = str(funnel.get("tab_order") or "overall")
    hidden_cfg = (raw.get("output") or {}).get("hidden_columns") if "output" in raw else None

    wb = openpyxl.load_workbook(path)          # full load: column visibility is needed
    try:
        names = wb.sheetnames
        lists = [n for n in names if n not in ("All Companies", "Run Info")]
        add("Sheets present (lists, All Companies, Run Info)",
            [] if ("All Companies" in names and "Run Info" in names and lists) else [str(names)])
        add("Researcher's leads is the first sheet",
            [] if LEADS not in names or names[0] == LEADS else [str(names[:2])])

        p = {k: [] for k in ("size", "rank", "order", "floor", "na", "prov_tab", "prov_floor",
                             "prov_on_size", "label", "voice", "site", "status", "range",
                             "partner", "funding", "just", "hidden", "two_tabs", "org")}
        on_tabs = Counter()
        for title in lists:
            ws = wb[title]
            rows = list(ws.iter_rows(values_only=True))
            if not rows:
                continue
            head = list(rows[0])
            c = {h: i for i, h in enumerate(head) if h}
            body = [r for r in rows[1:] if r[c["Company"]]]
            lead = title == LEADS
            prov = title.startswith("Hospitals & Clinics")
            tier = None if lead or prov else title.split(" ")[0]
            if len(body) > top_n and not lead:
                p["size"].append(f"{title}: {len(body)} rows")
            if [r[c["Rank"]] for r in body] != list(range(1, len(body) + 1)):
                p["rank"].append(title)
            if lead:
                al = [_num(r[c["Alignment Score (1-9)"]]) or 0 for r in body]
                if al != sorted(al, reverse=True):
                    p["order"].append(title)
            else:
                ov = [_num(r[c["Overall Score"]]) for r in body]
                key = ([(LABELS.index(_band(r[c["Alignment Score (1-9)"]])), -(o or 0))
                        for r, o in zip(body, ov)] if order == "verdict_first"
                       else [-(o or 0) for o in ov])
                if key != sorted(key):
                    p["order"].append(title)
            if hidden_cfg is not None:
                want = {h for h in hidden_cfg if h in c}
                from openpyxl.utils import get_column_letter
                got = {h for h, i in c.items()
                       if ws.column_dimensions[get_column_letter(i + 1)].hidden}
                if got != want:
                    p["hidden"].append(f"{title}: hidden {sorted(got)[:3]} vs config {sorted(want)[:3]}")
            for r in body:
                name = r[c["Company"]]
                score = r[c["Alignment Score (1-9)"]]
                s = _num(score)
                just = str(r[c["Justification"]] or "")
                org = r[c["Organisation Type"]]
                if not lead:
                    on_tabs[name] += 1
                if org not in ORG_TYPES:
                    p["org"].append(f"{name}: {org}")
                if tier and s is None:
                    p["na"].append(f"{title}: {name}")
                floor = (by_tier.get(tier, floor_default) or 0) if tier else 0
                if tier and s is not None and s < floor:
                    p["floor"].append(f"{title}: {name} ({score})")
                if prov and org not in PROVIDERS:
                    p["prov_tab"].append(name)
                if prov and (s is None or s < prov_floor):
                    p["prov_floor"].append(f"{name} ({score})")
                if tier and org in PROVIDERS:
                    p["prov_on_size"].append(f"{title}: {name}")
                if not just.strip():
                    p["just"].append(f"{title}: {name}")
                elif not just.startswith(_band(score) + ":"):
                    p["label"].append(f"{name}: score {score}, starts '{just[:14]}'")
                if first_person(re.sub(r"^[^:]*:\s*", "", just)):
                    p["voice"].append(name)
                site = str(r[c["Website"]] or "").strip().lower()
                if (site in NO_SITE) != (WEBSITE_NOTE in just):
                    p["site"].append(name)
                if str(r[c["Status"]] or "") in excluded:
                    p["status"].append(f"{name} ({r[c['Status']]})")
                for col in ("Overall Score", "Distance Score", "Employee Score", "Revenue Score",
                            "Funding Score (0-1)"):
                    v = _num(r[c[col]]) if col in c else None
                    if v is not None and not 0 <= v <= 1:
                        p["range"].append(f"{name}: {col} {v}")
                if s is not None and not (1 <= s <= 9 and s == int(s)):
                    p["range"].append(f"{name}: alignment {score}")
                if r[c["Partnership Score (1-9)"]] in (None, ""):
                    p["partner"].append(f"{title}: {name}")
                if _num(r[c["Funding Score (0-1)"]]) is None:
                    p["funding"].append(f"{title}: {name}")
        p["two_tabs"] = [n for n, k in on_tabs.items() if k > 1]

        add(f"At most {top_n} companies per tab", p["size"])
        add("Ranks run 1, 2, 3 ... on every tab", p["rank"])
        add(f"Tabs in the configured order ({order}); leads by research fit", p["order"])
        add("Minimum research-fit score per size tab (Mid/Large 4)", p["floor"])
        add("No unscored (NA) company on a size tab", p["na"])
        add("Hospitals & Clinics tab holds only hospitals and clinics", p["prov_tab"])
        add(f"Hospitals and clinics scored {prov_floor:g} or more", p["prov_floor"])
        add("No hospital or clinic on a size tab", p["prov_on_size"])
        add("Organisation type is a known label", p["org"])
        add("Every listed company has a justification", p["just"])
        add("Justification starts with the verdict its score gives", p["label"])
        add("Justifications speak about the researcher (no 'my work')", p["voice"])
        add("'No website' note exactly where Capital IQ has no website", p["site"])
        add("No Acquired / Out of Business / Liquidating company listed", p["status"])
        add("Scores in range (0-1, research fit 1-9)", p["range"])
        add("Partnership score present for every listed company", p["partner"])
        add("Funding score present for every listed company", p["funding"])
        add("No company on two tabs", p["two_tabs"])
        if hidden_cfg is not None:
            add("Hidden columns as in config.yaml", p["hidden"])

        # All Companies agrees with the tabs
        ac = list(wb["All Companies"].iter_rows(values_only=True))
        h = {x: i for i, x in enumerate(ac[0]) if x}
        listed = {r[h["Company"]] for r in ac[1:] if r[h["Company"]]
                  and str(r[h["Stage"]] or "").startswith("Listed")}
        add("All Companies marks exactly the tab companies as Listed",
            sorted(set(on_tabs) ^ listed)[:5])

        info = {r[0]: r[1] for r in wb["Run Info"].iter_rows(values_only=True) if r and r[0]}
        w = info.get("Weights")
        try:
            wd = eval(w, {"__builtins__": {}}) if isinstance(w, str) else w   # noqa: S307
        except Exception:                                                      # noqa: BLE001
            wd = None
        add("Run Info weights equal config.yaml",
            [] if wd == dict(cfg.weights) else [f"{w} vs {dict(cfg.weights)}"])
        add("Run Info names the faculty member", [] if info.get("Faculty") else ["no Faculty row"])
    finally:
        wb.close()
    return checks


def record_in_run_info(path, line: str) -> None:
    """Add "Output QA" to the workbook's Run Info sheet."""
    wb = openpyxl.load_workbook(path)
    try:
        ws = wb["Run Info"]
        ws.append(["Output QA", line])
        wb.save(path)
    finally:
        wb.close()


# ======================================================================
# Enriched company file
# ======================================================================

def check_enriched(enriched_path, combined_path, cfg) -> List[Check]:
    """The enriched file against the combined file it was made from, every
    score re-computed from its inputs with the config formulas."""
    import pandas as pd
    checks: List[Check] = []

    def add(name, problems):
        checks.append(Check(name, not problems,
                            "; ".join(map(str, problems[:3]))
                            + (f" (+{len(problems) - 3} more)" if len(problems) > 3 else "")))

    e = pd.read_excel(enriched_path, sheet_name="Companies")
    comb = pd.read_excel(combined_path, sheet_name="Companies", usecols=[0])
    add(f"Same companies as the combined file, same order ({len(comb):,})",
        [] if list(e["company"].astype(str).str.strip()) == list(comb.iloc[:, 0].astype(str).str.strip())
        else [f"{len(e)} vs {len(comb)} rows"])

    comp = cfg.raw.get("components") or {}
    decay, cap = float(comp.get("distance_decay", 400)), float(comp.get("employee_cap", 1000))
    rv = comp.get("revenue") or {}
    F, A = cfg.funding, cfg.raw.get("academic") or {}      # funding: `auto` years resolved

    def rev(v):
        if v is None:
            return rv["missing_score"]
        if v < rv["small_max"]:
            return rv["small_score"]
        if v < rv["sweet_lo"]:
            return rv["mid_score"]
        if v <= rv["sweet_hi"]:
            return 1.0
        if v < rv["big_hi"]:
            return 1.0 - (1.0 - rv["big_floor"]) * (v - rv["sweet_hi"]) / (rv["big_hi"] - rv["sweet_hi"])
        return rv["big_floor"]

    def yes(v):
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float)):
            return v == v and v != 0
        return str(v).strip().lower() in ("yes", "true", "1")

    def blank(v):
        return v is None or (isinstance(v, float) and v != v) or str(v).strip() in ("", "-", "nan", "None")

    def year(v):
        s = str(v)[:4]
        return int(s) if s.isdigit() else None

    def logscale(v, lo, hi):
        if v is None or v <= 0:
            return None
        if v <= lo:
            return 0.0
        if v >= hi:
            return 1.0
        return (math.log10(v) - math.log10(lo)) / (math.log10(hi) - math.log10(lo))

    rec = F.get("recency") or {}

    def age(y):
        if y is None:
            return rec.get("stale", 0.25)
        fresh = year_setting(rec.get("fresh_year"))
        return rec.get("fresh", 1.0) if y >= fresh else rec.get("recent", 0.6) if y >= fresh - 1 \
            else rec.get("stale", 0.25)

    p = {k: [] for k in ("dist", "emp", "rev", "fund", "acad", "org", "emb")}
    neutral = F.get("missing_score", 0.5)
    for _, r in e.iterrows():
        name = r["company"]
        mi = _num(r.get("distance_miles"))
        want = 0.0 if mi is None else math.exp(-mi / decay)
        if abs((_num(r["distance_score"]) or 0) - want) > 1e-6:
            p["dist"].append(name)
        emp = _num(r.get("employees"))
        if abs(_num(r["employee_score"]) - (0.0 if emp is None else min(1.0, max(0.0, emp / cap)))) > 1e-6:
            p["emp"].append(name)
        if abs(_num(r["revenue_score"]) - rev(_num(r.get("revenue_usdmm")))) > 1e-6:
            p["rev"].append(name)
        # funding: best signal on a log scale, aged towards neutral
        revenue = _num(r.get("revenue_usdmm"))
        rd = _num(r.get("xbrl_rd_expense_usdmm"))
        sane = F.get("rd_sanity") or {}
        if rd is not None and revenue and sane and revenue >= sane["revenue_min"] \
                and rd < sane["min_share"] * revenue:
            rd = None
        fresh = year_setting(rec.get("fresh_year"))
        sig = {"formd_recent": (_num(r.get("formd_recent_usdmm")), fresh),
               "sbir_active": (_num(r.get("sbir_active_usdmm")), fresh),
               "cash_total": (_num(r.get("xbrl_cash_total_usdmm")), year(r.get("xbrl_cash_as_of"))),
               "rd_expense": (rd, year(r.get("xbrl_rd_year")))}
        got = []
        for k, (v, y) in sig.items():
            s = logscale(v, F["signals"][k]["lo"], F["signals"][k]["hi"])
            if s is not None:
                got.append(neutral + (s - neutral) * age(y) if s > neutral else s)
        if yes(r.get("oa_funded_university")) and (year(r.get("oa_last_funded_year")) or 0) >= year_setting(F.get("oa_funded_from")):
            got.append(1.0)
        small = revenue is None or revenue < F.get("formd_raised_revenue_max", 100)
        fund = max(got) if got else min(1.0, neutral + (F.get("formd_raised_bonus", 0)
                                                        if yes(r.get("formd_raised")) and small else 0))
        if abs(round(min(1.0, max(0.0, fund)), 4) - _num(r["funding_score"])) > 1e-4:
            p["fund"].append(name)
        flags = {"oa_funded_university": yes(r.get("oa_funded_university")),
                 "oa_coauthored_university": yes(r.get("oa_coauthored_university")),
                 "sbir_awarded": yes(r.get("sbir_awarded")),
                 "sbir_university_past": not blank(r.get("university_past")),
                 "ct_university_past": not blank(r.get("ct_university_past")),
                 "sbir_university_current": not blank(r.get("university_current")),
                 "ct_university_current": not blank(r.get("ct_university_current"))}
        b = min(sum(v for k, v in A["bonus"].items() if flags.get(k)), A["bonus_cap"])
        pen = max(sum(v for k, v in A["penalty"].items() if flags.get(k)), A["penalty_cap"])
        extra = 0.0
        if A.get("ct_active_penalty") and (_num(r.get("ct_trials_active")) or 0) > A.get("ct_active_above", 0):
            extra = A["ct_active_penalty"]
        if abs(round(b + pen + extra, 4) - _num(r["academic_adjustment"])) > 1e-4:
            p["acad"].append(name)
        if r.get("organisation_type") not in ORG_TYPES:
            p["org"].append(f"{name}: {r.get('organisation_type')}")
        if "embedding_key" in e.columns and blank(r.get("embedding_key")):
            p["emb"].append(name)
    add("Distance score = exp(-miles / decay), no address = 0", p["dist"])
    add("Employee score = employees / cap, at most 1", p["emp"])
    add("Revenue score follows the size bands", p["rev"])
    add("Funding score re-computed from Form D, SEC, SBIR, OpenAlex", p["fund"])
    add("Academic adjustment re-computed from the track record", p["acad"])
    add("Organisation type is a known label", p["org"])
    if "embedding_key" in e.columns:
        add("Every company has an embedding key", p["emb"])
    return checks
