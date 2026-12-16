# BridgeAI — Product Specification

**Faculty ↔ Industry Matching Pipeline**
*University of Connecticut · v2 architecture, updated December 2026*

> BridgeAI was developed under the working name NexusAI; the project folder,
> GitHub repository and the `nexus/` package keep that name. How to run it
> is in [README.md](README.md); every output column is defined in
> [docs/DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md).

---

## 1. Purpose

BridgeAI identifies companies that are strong candidates for research
partnerships with UConn faculty. Given a faculty member's research profile
and a Capital IQ company list enriched from public datasets, it produces one
workbook per faculty member with ranked, explained partner lists — top 50
**Small**, **Mid** and **Large** companies and top 50 **Hospitals &
Clinics** — scored on research alignment, partnership likelihood, money
available, proximity and company size. A local screen lists the companies
several faculty members share (§3.8a). Every run checks its own output, and
a test suite checks the code (§9).

## 2. Background: the existing (v1) architecture

*The v1 scripts are not in this repository; this section is the record of
how v1 worked and is not checked against code.*

The first-generation system was built around a **per-professor screening
drop** workflow:

1. A staff member manually ran a Capital IQ screen for one professor and
   saved the result (companies + the professor's criteria paragraph in
   cell C1) into a SharePoint **DropFolder** synced via OneDrive.
2. A **watcher script** (`WatcherProgram.py`) running on a dedicated
   machine detected the file, emailed status notifications, and launched
   the processing program (`ProgramTesting9.py`) as a subprocess.
3. `ProgramTesting9.py` geocoded every address, scored every company
   against the criteria paragraph via OpenAI (1–9 rubric), selected a
   top 40 for secondary partnership/funding scoring, computed a
   6-component weighted score, and wrote results into a copy of a
   formatting template (`Final_Company_Score_Generator_Copy.xlsx`),
   plus an optional PowerPoint for the top 10.

### v1 pain points

| Issue | Consequence |
|---|---|
| One screening file per professor, prepared manually | Capital IQ work repeated for every request |
| Everything recomputed per run (geocoding, parsing) | ~1 sec/address geocoding on every single run |
| Only the company's *name* was sent to the AI | The AI could judge a company only if it already "knew" it from training. Small/private companies it had never heard of got "NA" (no score) and sank in the rankings — even when they were actually good fits. See §3.4 |
| Hardcoded OS paths (separate Mac/Windows script versions) | Code forked into multiple variants |
| Credentials hardcoded in watcher scripts | Security exposure |
| No record of which professors had been processed | Manual tracking |

## 3. The v2 architecture

v2 inverts the data flow: instead of one screening file per professor,
there is **one shared company list** per run (a Capital IQ extract, enriched
once and reused across faculty) and a **faculty source** — the BD-IFR
registration form export, or the older Faculty Database with a `Flag`
column.

### Guiding principle

> **Never pay twice for work that doesn't change between runs.**

Every costly step that depends only on the *company* - address lookup,
AI profile, embedding, partnership answer - is done once and cached (§6.2);
cheap arithmetic such as the funding score is simply recalculated. Per
matching, only the work that depends on the *specific professor* is new -
and its AI answers are cached too, so a re-run or an interrupted run is
cheap.

### 3.1 Inputs

| Input | Used for |
|---|---|
| Capital IQ export (`companies_raw.xlsx`) | The company list. Columns are found by **header name** (any order); `check_export.py` reports a missing or nearly empty column before anything runs. |
| Registration form (`BDIFR Faculty Registration From-documents.csv`) | The research profile: keywords, research description, nature of research, primary/secondary industry sector, department, industry-interest notes. The name is read to find the faculty member and the school is added to the profile. Two other answers (previous experience with industry, a specific company already in mind) are read but not used. Email, submitter and ID columns are never read. |
| Scholarly-contributions CSVs (`data/input/publications/`) | Up to 12 titles, weighted by age and type, are added to the profile; all titles are also searched as their own shortlist query. Only Name, Title, Type and Year are used. |
| Faculty notes (`data/input/faculty_notes.yaml`, optional, written by hand) | Per-faculty adjustments: extra research text, named leads, a wider "nearby" distance, publications to ignore (§3.8). The only source of Researcher's leads. |

**Name matching.** A faculty member is found by full name ignoring accents,
case and punctuation (letters such as ı, ø, ł and ß spelled out, so
"Bıyıklı" = "Biyikli"), then by first + last name (titles such as Dr, Prof and
a trailing MD ignored; a leading "Md" is part of the name). The same rule
links a faculty member to their publications. Two people sharing a first and
last name must be run with `--row`: a first + last match that fits two
people stops the run, and an identical full name listed twice takes the first.

### 3.2 Stage 0 — Company data (`combine_companies.py`, `enrich_companies.py`)

Run once per company list (by `./run_enrich.sh`), and again only when the
export or a source changes.

**Combine** attaches facts from public datasets to each Capital IQ company
(§5) and computes no scores, so the matching of sources can be checked on
its own. It fills two Capital IQ figures, and only where Capital IQ has none:
**revenue** from the company's own SEC filing (however old; `revenue_source`
says "SEC XBRL (year)") and **employees** from its latest SBIR award
(`employees_source` says "SBIR (year)"). A figure Capital IQ has is never
replaced; Capital IQ's "-" counts as none, its 0 as a reported zero for
revenue. The filled revenue counts for the size tier and both fill-ins for
the size scores. A company listed twice is kept once only when it is known to be the
same company (same name and same website, or same ZIP when there is no
website).

**Enrich**, for every company:

- **Address → distance.** The Capital IQ "Offices" block is cleaned and
  geocoded (Nominatim, ArcGIS fallback; cached) → miles from UConn Storrs
  (41.8073, −72.2536).
- **Size scores** from revenue and employees (§4).
- **Funding score** — is there money available *now* (§4), from recent
  Form D raises (since 1 January of the latest year with annual reports
  filed: 2025 in December 2026), SEC cash and R&D, running SBIR/STTR awards
  and recent university research the company funded.
- **Academic adjustment** — its track record with universities (past SBIR,
  clinical-trial and co-authored research partners), added to the AI
  partnership score at match time.
- **Company profile.** For companies with SBIR/STTR, ClinicalTrials.gov or
  OpenAlex text, an AI-written ~150-word profile combining the Capital IQ
  description with that text (no people's names; cached). Others keep their
  Capital IQ description (with a short "research focus" from the sources
  added if a profile could not be written).
- **Embedding** of the profile, for the shortlist (§3.4).

Outputs `data/companies_enriched.xlsx`, which carries the source columns each
score is computed from, beside the score. The full source detail (award
titles, abstracts, agencies, trial conditions, how each source was matched)
stays in `data/companies_combined.xlsx`.

### 3.3 Stage 1 — Matching one faculty member (`match_faculty.py`)

| Step | What happens |
|---|---|
| **Research profile** | Registration fields + top-weighted publication titles + faculty-notes text. |
| **Size tiers** | Small: revenue under $100m or unknown. Mid: $100m–$1bn. Large: $1bn and above. Each tier is ranked separately. Companies with status Acquired, Out of Business or Liquidating are left out of every tab. |
| **Shortlist (Small only)** | Small lists run to tens of thousands, so they are cut by embedding similarity: the **300 companies** closest to the research description (registration form + faculty-notes text; publications are searched separately), plus up to **30 new companies from each separate search** — each of the first 8 keywords and the industry-interests note (registration-form faculty), the publication titles, the faculty-notes text and each named lead's description. **Hospitals, clinics and practices get separate places** (100 + 10 per search), so they never take a company's place. Mid and Large companies are all scored. `--full` scores every small company instead. |
| **Alignment (AI)** | Each company is scored 1–9 against the profile from its name **and** its profile text. The rubric judges first *how* the researcher works (methods, tools) and then *what* they study. Each company is asked **three times**; the middle numeric answer counts (NA only if all three are NA). A company left at NA is not listed on any tab (it stays in All Companies). Cached per profile + company text. |
| **Minimum alignment** | Mid and Large companies need 4 or more to be listed; hospitals and clinics (any tier) need 4 or more. |
| **Preliminary score** | Distance, employees, revenue and alignment (renormalised weights) rank the scored companies. |
| **Partnership (AI)** | The top 100 companies and the top 100 providers per tab by preliminary score get a 1–9 partnership-likelihood score. The prompt includes the company's university track record. Cached per company, so shared across faculty. NA counts as neutral (0.5); an NA answer is saved too and reused, not asked again. |
| **Overall score** | 30% alignment + 25% distance + 15% partnership (+ academic adjustment) + 15% revenue + 10% funding + 5% employees (§4). |
| **Corporate groups** | A parent and its subsidiaries are listed once: within a tab by the highest-ranked member; across the size tabs by the member with the higher alignment score (a tie goes to the larger tier). The others show "Same group as … (listed)". Groups come from the parent named in Capital IQ descriptions and from near-identical names; parent names are compared without legal forms (Ltd, AG, SE, plc …), but "Merck KGaA" stays apart from "Merck & Co.". |
| **Tabs** | Top 50 per size tier, sorted by overall score (`tab_order: overall`; `verdict_first` lists Best fits first). Hospitals and clinics of every size share one sheet. |
| **Justifications (AI)** | Every listed company gets 2–3 sentences: the specific overlap, then the practical factors. They start with the verdict, are written *about* the researcher (never "my work"), and are checked automatically: a figure or university name not in our data, or first-person wording, sends the answer back once; if it still fails, a plain data-only justification is used. A company with no website on record gets a "check it still operates" note. |
| **Output** | `data/output/<Name> Match <date_time>.xlsx` (§3.7), then checked automatically (§9.2). Faculty Database runs flip `Flag` N → Y. |

**Verdicts.** Best fit (alignment 7–9), Better fit (5–6), Good fit (1–4),
Fit unclear (NA) — renamed in November 2026 from Strong / Moderate / Weak fit.
The AI is told to describe a Good fit's overlap as limited or partial rather
than "weak"; this is an instruction, not re-checked afterwards. The verdict is research fit only; the ranking uses the
overall score, so a nearby, well-funded Good fit can rank above a distant
Best fit.

**Organisation type.** Each company is labelled Company, Contract
manufacturer, Hospital / health system or Clinic / care provider from its
name and description, recomputed at match time so a rule fix needs no
re-enrichment. Hospitals and clinics go to the Hospitals & Clinics sheet. An
animal hospital or vet practice is a clinic; a company that sells veterinary
products is a company.

### 3.4 The embedding shortlist: how cosine similarity works

The pre-filter is the one genuinely new mechanism in v2, so it deserves a
plain-language explanation.

An **embedding** converts a piece of text into a long list of numbers
(1,536 of them with `text-embedding-3-small`) — coordinates that place the
text's *meaning* as a point in a high-dimensional space. Texts about
similar things land near each other: "zeolite catalysis" and "fuel
upgrading catalysts" end up close together; "zeolite catalysis" and
"dental insurance" end up far apart.

**Cosine similarity** measures how closely two of these points point in
the same direction: 1.0 means essentially the same meaning, near 0 means
unrelated. Ranking every company by the cosine similarity between its
description embedding and the faculty profile embedding gives a
"most semantically relevant first" ordering of the entire datasource —
with no AI calls - a few seconds per search on a 30,000-company list (one
search took 3.3 s in testing; a run makes one per profile, keyword, note,
lead and the publications, so about a minute in all).

Why this approach instead of keyword or industry-classification filtering:
keywords are brittle. A catalysis professor's best match might describe
itself as "process technology" or "fuel upgrading" without ever using the
word "catalysis," and a keyword filter would silently drop it. Embeddings
capture semantic closeness — "pyrolysis" lands near "thermochemical
conversion" in vector space even with zero shared words. There is no
industry or keyword filter: the form's sectors are only compared with
Capital IQ's industry for the Sector Match column and the justification.

Cost and storage: company embeddings are computed once in Stage 0 and
cached permanently (keyed by a hash of the text embedded, so an edited
description automatically re-embeds) in SQLite, `data/cache/embeddings.db`
(`nexus/vector_store.py`): one row per embedding, 1,536 32-bit numbers. A run
reads only the rows it needs - opening takes under a second and a run on a
7,000-company list peaks around 0.5 GB of memory. The shortlist search
already compared 32-bit numbers, so the results are identical to the old
`embeddings.json` (about 4 GB, read whole every run); that file was copied
in once - 125,231 embeddings, verified bit for bit - and is kept untouched
as a backup. Each faculty run embeds only its own
search texts (profile, keywords, notes, publication titles), and those are
cached too. The similarity ranking itself is recomputed in memory each run —
it is quick enough that storing it is not worth it.

The shortlist is deliberately **generous** (300 companies by the whole
profile, plus extra places for each separate search — see §3.3) because it
is the funnel's only lossy step: anything it drops can never be recovered
downstream. Cheap steps should over-include; expensive steps
narrow. The cutoff is a config value that can be raised — or set to 0 to
score the entire datasource. With fewer companies than the cutoff (e.g. the
8-company test file), the pre-filter simply doesn't activate.

### 3.5 The "NA problem": how v2 scores small companies

v1 asked the LLM to judge companies from their **name alone**, which meant
the model could only draw on whatever it happened to remember from its
training data. Small and private companies — the majority of a regional
Capital IQ extract — failed this name-recognition test and were stamped
"NA", sinking them in the rankings regardless of actual fit. v2 fixes this
by including the Capital IQ business description in every scoring prompt.

#### What the AI is given

| | v1 (Testing9) | v2 (ours) |
|---|---|---|
| What the AI receives | Professor's criteria + **company name only** | Professor's criteria + company name + **what the company does** (from Capital IQ) |
| Where the AI gets company info | Its memory only — whatever it learned during training | Its memory **+** the description we hand it in the prompt |
| Famous company (e.g. BASF) | Works fine — AI remembers it | Works fine — same (memory still contributes fully) |
| Small company (e.g. 25-person NJ chemical firm) | AI has never heard of it → forced to answer "NA" | AI reads the description → gives a real score with a reason |

#### A concrete example — same company, both prompts

**v1 asks:**
> "How well does *Cerion Technology, Inc.* align with this research?"

The AI thinks: *"Cerion who? Never heard of them. Rule says answer NA."*
→ **NA, alignment counts as 0**

**v2 asks:**
> "How well does *Cerion Technology, Inc. — a nanomaterials manufacturer
> focused on catalysis and coatings — align with this research?"*

The AI thinks: *"Nanomaterials for catalysis, and the professor works on
catalysts — strong fit."* → **8 out of 9, with a written reason**

Note that a high alignment score does not decide the ranking by itself:
alignment is 30% of the overall score, and 55% of the score is
arithmetic from data (distance, revenue, size, funding) that no description
can influence.
In test runs, Cerion's 8/9 alignment — the highest in the pool — still
ranked it only 7th overall because of its distance from Storrs.

#### When does "NA" still happen?

| Situation | v1 | v2 |
|---|---|---|
| Company is small but Capital IQ describes it | **NA** (AI doesn't recognize the name) | Real score (AI reads the description) |
| Capital IQ has no description either (just "-") | NA | NA — *correctly*, since there's truly nothing to judge |
| AI returns something malformed/broken | NA | NA (kept as a safety net) |
| What NA costs the company | Alignment counts as 0 → sinks in ranking | Left off every tab (shown only in All Companies) — but now it only happens to genuinely unknowable companies |

Since then the rubric was tightened further: an unrelated company must
score 1–2, not NA, and with three votes per company (§3.3) a company is NA
only when every vote is NA. The NA escape hatch and strict JSON parsing are otherwise deliberately
retained from v1, and an NA company is now left off the tabs rather than
ranked at 0: when there is genuinely nothing to judge, leaving it out is
safer than a hallucinated score.
The difference is that NA is now the exception (blank-description rows)
rather than the default outcome for every company the model hadn't
memorized.

### 3.6 What deliberately carried over from v1

- The alignment and partnership rubric style (1–9 with NA), tightened since
- Address cleaning and geocoding chain (Nominatim → ArcGIS)
- `exp(−miles/400)` distance decay and the employee cap at 1,000
- The preliminary → secondary → final funnel and the 6-component weighting

### 3.7 The output workbook

| Sheet | Contents |
|---|---|
| Researcher's leads | Only when a company named in the faculty notes is found (§3.8); sorted by alignment score. |
| Small - top 50 (pre-filter) | Top 50 small companies. |
| Mid ($100m-$1bn) - top 50 | Up to 50 mid-size companies (alignment ≥ 4). |
| Large ($1bn+) - top 50 | Up to 50 large companies (alignment ≥ 4). |
| Hospitals & Clinics - top 50 | Up to 50 providers of any size (alignment ≥ 4). |
| All Companies | Every company: scores, the three alignment votes, Stage (how far it got), Found By (which search brought it in). |
| Run Info | Profile used, publications used, model, votes, company counts per tier, shortlist counts, weights, tab order, faculty notes used, Output QA (the automatic check's result). |

**Automatic output QA** (`nexus/output_check.py`): every match run checks the
workbook it wrote against 24 rules and every enrichment re-computes each
company's scores (8 checks); "QA passed" or the failures are printed, and the
match result is kept in Run Info. A failed check does not stop the run or
delete the file. The full lists are in §9.2.

On the top-50 and leads tabs, Organisation Type (D) and Overall Score
through Parent Company (F–W) are hidden columns — kept in the file and shown
with Excel's Unhide; set in `config.yaml` `output.hidden_columns`.

### 3.8 Faculty notes

`data/input/faculty_notes.yaml` adjusts one faculty member's run; anyone not
in it is matched exactly as before (this is tested).

**It is written by hand** - by whoever runs BridgeAI, from what a faculty
member tells the BD-IFR team - and it is the
**only source of Researcher's leads**. No program writes it, and nothing
fills it automatically. The registration form cannot: its question "Do you
currently have a specific company or potential partnership you are
interested in pursuing?" is answered Yes / Not yet / No and names no
company (10 faculty answered Yes); that answer is read but not used. In
December 2026 the file has three entries: Sharon Casavant (2 leads, extra
research text, a wider "nearby"), Na Li (9 leads) and Necmi Biyikli (extra
research text). Its layout and an example are in the README.

| Field | Effect |
|---|---|
| `extra_research` | Added to the research profile and searched on its own at the shortlist ("researcher's notes"). |
| `distance_full_score_miles` | Full distance score up to N miles; beyond it the usual decay counts from N. |
| `leads` | Companies the researcher named. The companies *named* like each lead (or, if none, those naming it as their parent) are always AI-scored, shown on the **Researcher's leads** sheet, scored with distance 1.0, and judged with the researcher's note added to their profile. Companies the lead acquired are not treated as the lead. A lead not in the export is taken from the lists under `faculty_notes.lead_sources`. Each lead's description is also searched for similar companies ("like lead: …"). |
| `ignore_publications` | Titles containing these words are left out. |

### 3.8a Shared companies app (`app.py`)

A local Streamlit screen (`python -m streamlit run app.py`) reads several faculty
match workbooks and lists the companies matched by two or more faculty
members. A company is a match for a faculty member when it is listed on one
of their top-50 tabs, Hospitals & Clinics or Researcher's leads. Per company
it shows the faculty - in order of their overall score for that company,
highest first - each one's verdict (recomputed from the alignment
score), where it is listed and the justification; filters set the minimum
number of faculty, the verdicts and lists that count. The newest workbook per
faculty member is used. Companies are joined by name (case, spacing and a
trailing ticker ignored). It runs on `localhost`, writes nothing, and sends
no usage statistics; logic in `nexus/overlap.py`. Before anything is shown,
`nexus/overlap_check.py` re-reads the workbooks with its own simple rules and
checks the result (19 checks: companies, faculty, verdicts, Best fits, order,
every detail field, the Excel download); the result appears only if all pass.

### 3.9 Architecture comparison at a glance

| | v1 (Watcher + ProgramTesting9) | v2 (BridgeAI) |
|---|---|---|
| Input model | One screening file per professor, dropped manually | Shared, enriched company list + registration form, publications, notes |
| Trigger | File-system watcher on a dedicated machine | Command line (`match_faculty.py --faculty` / `--row`) |
| Geocoding | Every company, every run | Once per address, cached |
| Candidate selection | None (input pre-screened, ~60 companies) | Embedding shortlist over thousands of small companies; Mid and Large all scored |
| LLM context | Company name only | Name + description (AI-enriched profile where sources exist) |
| Alignment | One ask | Three asks, middle answer |
| Secondary scores | Recomputed every run | Partnership cached across faculty; funding computed from data |
| Output | Template copy with scattered columns (+ PPT) | Per-faculty workbook: size tabs, providers, leads, All Companies, Run Info |
| State tracking | None | Caches (resume-safe); Flag column for the Faculty Database |
| Configuration | Hardcoded constants, per-OS code forks | Single `config.yaml`; Python runs on Mac and Windows (`run_enrich.sh` and `caffeinate` are Mac/Linux only; `run_enrich.ps1` on Windows) |
| Quality checks | None | A test suite of the code, and automatic checks of every run's real output (§9) |
| Secrets | Hardcoded in source | `.env`, git-ignored |

### 3.10 Execution flow, end to end

The whole of BridgeAI as one tree, in the order things run: each branch is a
program or a step, and the branches under it are what it does, reads,
writes and prints, and what happens when something is missing or fails.
"->" means "leads to" or "is written to". Function names are given so each
step can be checked in the code.

```
BridgeAI - every step is a command typed in Terminal, in the project folder
├── A. One-time setup
│   ├── python3 -m venv venv, activate it, pip install -r requirements.txt (Python 3.10+)
│   ├── cp .env.example .env, then add the keys; the pipeline programs read config.yaml and
│   │   │   .env when they start (nexus/settings.py); the download scripts read CONTACT_EMAIL
│   │   │   through nexus/contact.py
│   │   ├── OPENAI_API_KEY - enrich_companies.py (profiles, embeddings) and match_faculty.py
│   │   │   ├── missing -> the program stops: "OPENAI_API_KEY is not set"
│   │   │   └── enrichment runs without it only with --skip-embeddings (then no profiles or
│   │   │       embeddings are made); matching only with --dry-run
│   │   ├── OPENALEX_API_KEY - fetch_openalex_ties.py; fetch_openalex.py when set
│   │   │   └── missing -> fetch_openalex_ties.py says OpenAlex requires one and exits;
│   │   │       fetch_openalex.py runs keyless ($0.10 a day)
│   │   └── CONTACT_EMAIL - fetch_sec_xbrl.py (SEC requires it); sent to OpenAlex and
│   │       │   ClinicalTrials.gov when set
│   │       └── missing -> fetch_sec_xbrl.py prints "CONTACT_EMAIL is not set" and exits; the
│   │           others run without it
│   └── optional: python run_tests.py checks the install (F)
├── B. Public sources - only when a source is refreshed; any order; matching to Capital IQ
│   │   happens only at combine (C4a); a clean file that does not exist leaves that source's
│   │   columns blank
│   ├── SEC Form D
│   │   ├── get: each quarter's .zip, downloaded by hand from SEC -> data/sources/formd/
│   │   ├── clean: clean_formd.py (reads the quarters through enrich_funding.py)
│   │   └── -> data/cache/formd_clean.csv
│   ├── SBIR / STTR
│   │   ├── get: award_data.csv, downloaded by hand from sbir.gov -> data/sources/sbir/
│   │   ├── clean: clean_sbir.py - "active" means the contract end date is today or later, so
│   │   │   re-clean when the file is refreshed
│   │   └── -> data/cache/sbir_clean.csv
│   ├── SEC XBRL
│   │   ├── get: fetch_sec_xbrl.py -> data/sources/xbrl/ - R&D and revenue for the last 3
│   │   │   years whose annual reports are filed (year end + 90 days), cash for the last 4
│   │   │   quarter-ends; both move forward with the date
│   │   ├── clean: clean_xbrl.py
│   │   └── -> data/cache/xbrl_clean.csv
│   ├── ClinicalTrials.gov
│   │   ├── get: fetch_clinicaltrials.py (no key; --test fetches 3 trials) ->
│   │   │   data/sources/clinicaltrials/page_*.json.gz
│   │   ├── clean: clean_clinicaltrials.py
│   │   └── -> data/cache/ctgov_clean.csv
│   └── OpenAlex
│       ├── get: fetch_openalex.py -> openalex_raw_institutions.json,
│       │   openalex_raw_funders.json and openalex_us.xlsx in data/sources/openalex/ (already
│       │   there; needed before C3)
│       ├── clean: clean_openalex.py, after C3
│       └── -> data/cache/openalex_companies.csv (openalex_ties.csv is written too, for
│           checking; no program reads it)
├── C. Once per company list
│   ├── C1. Export the Capital IQ screen as a real .xlsx -> data/input/companies_raw.xlsx
│   │   (header row 8, data from row 9: config.yaml, capitaliq); one list is active at a time;
│   │   saved lists are kept in data/datasets/<name>/
│   ├── C2. python check_export.py (an optional path argument checks another file) - writes
│   │   │   nothing
│   │   ├── reads the export and leaves out the "Data provided by" row
│   │   ├── prints the number of companies and the column found for each data item (or
│   │   │   MISSING)
│   │   ├── then PROBLEM lines (a needed column missing), WARNING lines (a key column mostly
│   │   │   empty) or OK
│   │   └── exit code 1 on a problem
│   ├── C3. OpenAlex ties
│   │   ├── python fetch_openalex_ties.py
│   │   │   ├── reads the two raw OpenAlex files and companies_raw.xlsx
│   │   │   ├── picks the OpenAlex US companies whose name or website could be one of ours
│   │   │   ├── count-only questions per company and role (funded, co-authored): the
│   │   │   │   universities before and since the recent cut-off, and the papers per year;
│   │   │   │   plus one institution-type lookup per 100 institutions
│   │   │   ├── prints how many companies and questions there are, how many are already saved,
│   │   │   │   and the cost of the rest
│   │   │   ├── each answer is saved in data/sources/openalex/ties/ as it arrives (with the
│   │   │   │   date it was fetched); when the day's allowance runs out the run stops and the
│   │   │   │   next run carries on
│   │   │   └── a saved answer is reused, and asked again only when its question changed (in a
│   │   │       new year the recent and per-year questions cover one more year), when it is
│   │   │       older than --older-than DAYS, or with --refresh (resumes if it stops; the old
│   │   │       answer stays until the new one arrives)
│   │   └── python clean_openalex.py -> openalex_companies.csv and openalex_ties.csv
│   └── C4. ./run_enrich.sh (Mac/Linux; on Windows run_enrich.ps1 runs the same two steps in
│       │   its window, with the PC kept awake until they end)
│       ├── --watch, --status and --stop act on a job already running, then exit
│       ├── refuses to start while a job is running (logs/enrich.pid)
│       ├── Python: venv/bin/python, else .venv/bin/python, else python3 / python; stops if it
│       │   cannot import pandas and openpyxl
│       ├── C4a. combine_companies.py - in the foreground, output to logs/combine_last.log; if
│       │   │   it fails the script stops and names the log, otherwise it prints the summary's
│       │   │   "written" and "matched" lines. Capital IQ + sources ->
│       │   │   data/companies_combined.xlsx; no scores
│       │   ├── 1. read_raw - every column of the export read as text
│       │   │   ├── check_or_exit: a needed column not found -> stops with the data items to
│       │   │   │   re-export
│       │   │   ├── fill_warnings: prints WARNING lines
│       │   │   └── rows with no name and the "Data provided by" row dropped
│       │   ├── 2. drop_duplicate_companies - a repeated row is dropped only when it is known
│       │   │   to be the same company (§3.2)
│       │   ├── 3. SBIR (sbir_clean.csv) - summarised per SBIR company; matched by name, name
│       │   │   │   + website, name + address or website (§5)
│       │   │   ├── unmatched -> sbir_awarded = No
│       │   │   └── ambiguous or unconfirmed -> recorded as such, award columns left blank
│       │   ├── 4. Form D (formd_clean.csv) - recent money counted from
│       │   │   combine.formd_recent_from (auto: 1 January of the latest year with annual
│       │   │   reports filed - 2025-01-01 in December 2026); matched by name or name +
│       │   │   address; unmatched -> formd_raised = No
│       │   ├── 5. SEC XBRL (xbrl_clean.csv) - matched by ticker, or by the CIK of the matched
│       │   │   Form D filer; its revenue is held back for step 9
│       │   ├── 6. ClinicalTrials.gov (ctgov_clean.csv) - by name only (trial records have no
│       │   │   website or address)
│       │   ├── 7. OpenAlex (openalex_companies.csv) - by name, name + website, or website
│       │   │   alone when no other Capital IQ row has the same website
│       │   ├── 8. source columns added beside the unchanged Capital IQ columns
│       │   ├── 9. revenue filled from SEC and employees from SBIR, only where Capital IQ has
│       │   │   none (revenue_source, employees_source; §3.2)
│       │   ├── 10. written to data/companies_combined.xlsx (sheet Companies); match and
│       │   │   fill-in counts printed
│       │   └── a missing clean file -> "... not found - run '...'; ... columns left blank";
│       │       the run goes on
│       ├── C4b. enrich_companies.py - in the background with nohup (other arguments such as
│       │   │   --skip-geocode are passed on; log logs/enrich_<date_time>.log); caffeinate -i
│       │   │   -w <PID> keeps the Mac awake until it ends (a note if there is no caffeinate).
│       │   │   Combined file -> data/companies_enriched.xlsx
│       │   ├── 1. options --skip-geocode, --skip-embeddings, --skip-profiles (testing); the
│       │   │   caches are opened (§6.2)
│       │   ├── 2. the combined file is read (missing -> stops: "Run 'python
│       │   │   combine_companies.py' first"); the export's columns checked again (Capital
│       │   │   IQ's header names read from companies_raw.xlsx)
│       │   ├── 3. profiles - every company with SBIR, ClinicalTrials.gov or OpenAlex text
│       │   │   ├── AI profile (openai.profile_model, else scoring_model) from its description
│       │   │   │   and that text
│       │   │   ├── cached ones reused; the rest written 16 at a time; [profiles] N/M written
│       │   │   │   every 100; saved every 500
│       │   │   └── cannot be written -> keeps its description and research focus
│       │   ├── 4. each company, in order
│       │   │   ├── "Offices" block (the headquarters block when there are several) cleaned
│       │   │   │   and geocoded: cache, else Nominatim, else ArcGIS; a failure is cached too;
│       │   │   │   then the miles to Storrs
│       │   │   ├── employees and revenue read as numbers; research focus from OpenAlex
│       │   │   │   topics, trial conditions and SBIR titles
│       │   │   ├── organisation type (name and description); parent company (description)
│       │   │   ├── distance, employee and revenue scores; funding score and academic
│       │   │   │   adjustment, each with its reason
│       │   │   ├── company profile: the AI profile, else the description (with the research
│       │   │   │   focus when there is one)
│       │   │   ├── embedding of "name. profile": cache, else OpenAI text-embedding-3-small
│       │   │   │   (text cut at 8,000 characters)
│       │   │   └── progress line with a time estimate every 100 companies; caches saved every
│       │   │       2,500
│       │   ├── 5. data/companies_enriched.xlsx written whole (sheet Companies); caches saved;
│       │   │   geocoding, embedding, funding and academic counts printed
│       │   ├── 6. automatic QA, 8 checks (§9.2): "[QA] enriched file: passed 8/8 checks" or
│       │   │   FAILED with the failing checks; it reports, the file is kept either way
│       │   ├── 7. "Done in N s." - the line run_enrich.sh looks for
│       │   └── an unhandled error (for example an embedding call that keeps failing) -> stops
│       │       before a new enriched file is written; geocodes and embeddings saved up to the
│       │       last 2,500-company save, and the profiles, are kept, so a re-run repeats
│       │       little
│       └── watching - unless --no-watch the log is shown live; Ctrl-C stops only the
│           watching; at the end "Finished. Done in ...", or that the job ended without "Done"
├── D. Per faculty member: caffeinate -i python match_faculty.py --faculty "First Last"
│   ├── options
│   │   ├── --faculty "Name" - registration form first, then the Faculty Database (name rules
│   │   │   §3.1); a first + last name that fits two people stops with "use --row N"
│   │   ├── --row N - that row of the registration form (header = row 1)
│   │   ├── neither - every Faculty Database row with Flag N, one after another
│   │   ├── --dry-run - prints the size tiers and an estimate of the AI calls, then stops: no
│   │   │   API call, no key needed
│   │   ├── --full - Small: a second pass over every small company with a description (hours)
│   │   ├── --sample N - a cost and speed test (no --full needed): the second pass takes the
│   │   │   shortlist plus the next N small companies by profile similarity, and prints the
│   │   │   time and tokens per call and an estimate for the full pass
│   │   └── --no-full - turns --full, --sample and prefilter.full_run off
│   ├── D1. main
│   │   ├── 1. Settings(); Caches(data/cache) opens embeddings.db (once only, copies
│   │   │   embeddings.json into it: "[cache] moving ...")
│   │   ├── 2. prints "=== BridgeAI Stage 1: Faculty Matching ==="
│   │   ├── 3. pick_faculty
│   │   │   ├── no match -> ERROR: with the names available; exit code 1
│   │   │   ├── no Flag N rows -> "Nothing to do"; exit code 0
│   │   │   └── otherwise -> "Faculty to process: ..."
│   │   ├── 4. data/companies_enriched.xlsx read (missing -> stops); prepare_companies
│   │   │   recomputes organisation type, parent company and the clinical-trial university
│   │   │   partners; prints "Company datasource: N companies (enriched)"
│   │   ├── 5. --dry-run prints its estimate and stops here
│   │   ├── 6. OPENAI_API_KEY required; one OpenAI client for the run
│   │   ├── 7. each faculty member in turn -> D2; a Faculty Database member who is done gets
│   │   │   Flag Y ("[flag] ... -> Y"); registration-form runs set no flag
│   │   └── 8. caches saved; "Completed N/M faculty in S s." and the output folder; exit code
│   │       0 when every member was done, else 1
│   ├── D2. match_one_faculty - one member, in this order
│   │   ├── 1. faculty notes - faculty_notes.yaml loaded (a mistake in it is an error for this
│   │   │   │   member, D3); their entry found by name
│   │   │   ├── resolve_leads: each lead looked up in the list; for a lead not in it, the
│   │   │   │   companies named like it are taken from the first faculty_notes.lead_sources
│   │   │   │   list that has them, for this member's run only
│   │   │   ├── distance_full_score_miles -> every distance score recomputed with the plateau
│   │   │   └── every lead -> distance score 1.0
│   │   ├── 2. profile
│   │   │   ├── registration-form answers (research_profile), or for the Faculty Database the
│   │   │   │   research text, department and industry areas; plus extra_research
│   │   │   ├── publications: every CSV in data/input/publications/ that lists the member,
│   │   │   │   weighted by age and type; titles with an ignore_publications word dropped
│   │   │   │   ("[faculty notes] N publications left out"); the 12 highest-weighted titles
│   │   │   │   added to the profile the AI reads
│   │   │   └── prints the member, department, number of publications and the start of the
│   │   │       profile
│   │   ├── 3. companies for this member
│   │   │   ├── text = its profile (company_text); sector match against the member's primary
│   │   │   │   and secondary sectors; size tier from revenue
│   │   │   ├── status Acquired, Out of Business or Liquidating -> out of every tier
│   │   │   │   ("[status] N companies left out")
│   │   │   └── prints "[size] Small: ..., Mid: ..., Large: ..."; corporate groups built
│   │   ├── 4. shortlist - Small only, when there are more than 300 small companies (300 or
│   │   │   │   fewer -> all are scored)
│   │   │   ├── every company's embedding read from embeddings.db ("[prefilter] WARNING" when
│   │   │   │   some are missing; they rank last)
│   │   │   ├── searches - each ranks the small companies with a description by cosine
│   │   │   │   │   similarity (a search text is embedded and cached; a lead search uses the
│   │   │   │   │   lead's stored embedding)
│   │   │   │   ├── the profile (without publications)
│   │   │   │   ├── registration-form faculty: each of the first 8 keywords, and the
│   │   │   │   │   industry-interests note
│   │   │   │   ├── the extra_research text ("researcher's notes")
│   │   │   │   ├── each lead's description ("like lead: ...")
│   │   │   │   └── the publication titles - a company counts its best weighted match with any
│   │   │   │       one title
│   │   │   ├── shortlist(): the profile search's top 300 companies + up to 30 new from each
│   │   │   │   other search; separately 100 + 10 per search for hospitals and clinics
│   │   │   └── prints "[prefilter] N small companies -> M candidates", with how many each
│   │   │       search brought in
│   │   ├── 5. lead notes - the researcher's note on a lead added to that company's text (the
│   │   │   AI reads it; part of the cache key)
│   │   ├── 6. Small pass - the shortlist
│   │   │   ├── score_alignments
│   │   │   │   ├── no text -> NA ("No company description available - not scored"), no AI
│   │   │   │   │   call
│   │   │   │   ├── three answers per company, each cached under its own key (profile,
│   │   │   │   │   company, industry, text, vote number)
│   │   │   │   ├── missing ones asked 16 at a time (openai.concurrency); up to 3 tries each
│   │   │   │   │   plus up to 8 waits when OpenAI says "slow down"
│   │   │   │   ├── prints "[alignment] N answers to get (3 per company, M from cache)" and
│   │   │   │   │   progress; saved every 500 answers and at the end
│   │   │   │   ├── the middle numeric answer counts; NA only when all three are NA
│   │   │   │   └── an NA answer is not saved; "[alignment] N got no usable answer" = asked
│   │   │   │       again next run
│   │   │   └── run_pass
│   │   │       ├── 1. alignment normalised 0-1 (min-max across the pass's companies)
│   │   │       ├── 2. preliminary score = (0.25 distance + 0.05 employees + 0.15 revenue +
│   │   │       │   0.30 alignment) / 0.75
│   │   │       ├── 3. eligible: numeric alignment at or above the tier minimum (Small 0, Mid
│   │   │       │   4, Large 4); hospitals and clinics 4 or more in every tier; NA never
│   │   │       ├── 4. partnership_scores - the top 100 eligible companies and the top 100
│   │   │       │   │   eligible hospitals/clinics by preliminary score
│   │   │       │   ├── cache (per company and text, shared across faculty), else asked 16 at
│   │   │       │   │   a time
│   │   │       │   ├── every answer, NA included, is saved
│   │   │       │   └── prints "[partnership] top N: X from cache, Y new"
│   │   │       ├── 5. overall score (§4): partnership normalised across those (NA = 0.5) +
│   │   │       │   academic adjustment, kept within 0-1; funding score as it is
│   │   │       └── 6. sorted by overall score (verdict first with tab_order: verdict_first);
│   │   │           pick_listed takes the first 50 companies and, separately, the first 50
│   │   │           providers, one per corporate group
│   │   ├── 7. second Small pass - only with --full / full_run (every small company with a
│   │   │   description) or --sample N (the shortlist + N); score_alignments + run_pass as in
│   │   │   6; the Small tab is built from this wider pass
│   │   ├── 8. Mid and Large - every company in each tier: score_alignments + run_pass as in
│   │   │   6, minimum alignment 4
│   │   ├── 9. dedupe_across_tiers - a group listed in more than one size tab keeps the member
│   │   │   with the higher alignment (a tie goes to the larger tier); the other tab moves up
│   │   │   its next company
│   │   ├── 10. Hospitals & Clinics - the providers listed by each tier's pass put in one
│   │   │   order; top 50 taken, one per group; providers left out get no justification
│   │   ├── 11. leads, if any - "[faculty notes] scoring N lead companies"; every lead, listed
│   │   │   or not, gets alignment and partnership (cache or AI), funding score and academic
│   │   │   adjustment
│   │   ├── 12. justifications - "[justification] writing N ..."
│   │   │   ├── every listed company and every lead, 16 at a time; not cached, written fresh
│   │   │   │   each run
│   │   │   ├── checked; if needed rewritten once or replaced by a data-only one (§3.3)
│   │   │   └── starts with the verdict; no website -> the "check it still operates" note
│   │   ├── 13. sheets, in this order
│   │   │   ├── Researcher's leads (when there are leads; by alignment, then name)
│   │   │   ├── Small, Mid and Large tabs - top 50 each, in tab order (a tier with no
│   │   │   │   companies has no tab)
│   │   │   ├── Hospitals & Clinics - top 50
│   │   │   ├── All Companies - every company, by tier and rank, with Stage, In Pre-filter,
│   │   │   │   Found By and Preliminary Score
│   │   │   └── Run Info
│   │   ├── 14. write data/output/<Name> Match <YYYYMMDD_HHMMSS>.xlsx - a new file every run;
│   │   │   output.hidden_columns hidden on every sheet except All Companies and Run Info;
│   │   │   caches saved
│   │   ├── 15. automatic QA, 24 checks (§9.2) - "[QA] <Name> match workbook: passed 24/24
│   │   │   checks" or FAILED with the failing checks; added to Run Info as "Output QA"; it
│   │   │   reports, the workbook is kept either way
│   │   └── 16. prints "[usage]" (AI calls, tokens in and out, seconds) and "[output]" with
│   │       the file's path
│   ├── D3. stopping and failures
│   │   ├── a scoring or justification call keeps failing -> not an error: alignment or
│   │   │   partnership becomes NA, a justification the data-only one; the run goes on
│   │   ├── Ctrl-C -> queued AI calls dropped, answers so far saved; "Interrupted. Scores so
│   │   │   far are cached - re-run to resume."; exit code 130; no workbook for that member
│   │   ├── any other error for one member (for example a mistake in faculty_notes.yaml, or an
│   │   │   embedding call that keeps failing) -> "[ERROR] <name>: <message>"; caches saved; a
│   │   │   Faculty Database member keeps Flag N ("will retry on next run"); the next member
│   │   │   is run; exit code 1 at the end
│   │   ├── an error inside the automatic QA -> an error for that member (above), although the
│   │   │   workbook was already written
│   │   ├── no enriched file, or the faculty member not found -> stops before any AI call
│   │   └── two runs at once -> not prevented; one run's new JSON-cache answers can be lost
│   │       (§7)
│   └── D4. what a match run touches
│       ├── reads: config.yaml, .env, companies_enriched.xlsx, the registration form and/or
│       │   the Faculty Database, data/input/publications/*.csv, faculty_notes.yaml, the
│       │   lead_sources lists (only for a lead not in the list)
│       ├── writes: the new workbook; the Flag cell of the Faculty Database (Faculty Database
│       │   runs only)
│       ├── caches: embeddings.db, alignment_scores.json, company_scores.json - looked up, and
│       │   new search texts and answers added
│       └── network: OpenAI only - embeddings of search texts not yet cached; alignment,
│           partnership and justification calls
├── E. Shared companies app: python -m streamlit run app.py - writes no files
│   ├── 1. opens on localhost; workbooks from "Upload files" or "Use the ones in data/output"
│   │   (every * Match *.xlsx there, Excel's ~$ lock files skipped)
│   ├── 2. read_match_workbook on each; not a match workbook -> a warning; only the newest run
│   │   per faculty member (Run Info's run date) kept, older ones listed as set aside
│   ├── 3. sidebar filters: faculty, "Shared by at least" (2 or more), verdicts that count,
│   │   lists that count, company search
│   ├── 4. fewer than two faculty members -> a message and nothing else
│   ├── 5. shared_companies builds the table; overlap_check.verify re-reads the workbooks with
│   │   │   its own rules and runs 19 checks
│   │   ├── any failure -> "QA failed", the failing checks, no result
│   │   └── all pass -> "QA passed: N/N checks"
│   └── 6. search filter applied; counts (faculty compared, shared companies, shared by 3 or
│       more); the table; Excel and CSV downloads (through the browser); per company each
│       faculty member's verdict, list, scores and justification, faculty in order of their
│       overall score for the company, highest first
└── F. Tests: python run_tests.py - 645 tests on made-up data, the AI stubbed, no network (-v
    names each test; --catalogue prints Appendix A); not part of a run, it checks the code
    after a change (§9.1)
```

## 4. Scoring model reference

| Component | Weight | How it is computed |
|---|---|---|
| Alignment | 30% | AI, 1–9 (middle of 3 votes); min–max normalised across the companies scored in the same size tier (hospitals and clinics on their shared sheet are each scaled within their own tier); an NA company is not listed |
| Distance | 25% | `exp(−miles/400)`; unknown address → 0. With `distance_full_score_miles: N`: `exp(−max(0, miles−N)/400)`. Named leads: 1.0 |
| Partnership | 15% | AI, 1–9, normalised across the companies given it; NA → 0.5; then + academic adjustment (bonuses, together at most +0.15: funded university papers +0.10; past SBIR/STTR or clinical-trial university partner +0.05 each; co-wrote papers with a university +0.05; any SBIR/STTR award +0.03. Penalties, together at most −0.10: university partner on a running award or trial −0.05 each), kept within 0–1 |
| Revenue | 15% | Size fit: under $5m → 0.2; $5m–$100m → 0.4; **$100m–$1bn → 1.0**; $1bn → $5bn tapering 1.0 → 0.2; above $5bn → 0.2; no figure → 0.5 |
| Funding | 10% | Money available now, 0–1 from data (no AI): the best of recent Form D raises (since `combine.formd_recent_from`), SEC cash + short-term investments, SEC R&D expense and running SBIR/STTR awards, each on a log scale (a figure below the scale's floor scores down to 0) and, above 0.5, aged towards 0.5 by its year; funding university papers since `funding.oa_funded_from` → 1.0 (both `auto`: the latest year with annual reports filed, 2025 in December 2026 and moving forward each 31 March); no evidence → 0.5, or 0.55 for a company under $100m (or of unknown revenue) that raised private money before |
| Employees | 5% | `min(1, employees / 1000)`; no figure → 0 (unlike revenue, not neutral). Capital IQ often has none for private companies — in one 7,116-company list 85% had no figure even after the SBIR fill-in |

The preliminary score uses distance, employees, revenue and alignment only,
re-weighted to sum to 1. All weights and thresholds are in `config.yaml`.

## 5. Company enrichment from public datasets

Capital IQ describes companies well but leaves the fields that matter most
for a partnership decision thin or empty: revenue is blank for most private
companies, and nothing says whether a company has worked with a university,
funds research or has money to spend. Five public datasets fill those gaps.

| Dataset | Steps | What it adds |
|---|---|---|
| **SEC Form D** | download quarters → `clean_formd.py` | dated private capital raises |
| **SBIR/STTR** | download `award_data.csv` → `clean_sbir.py` | federal R&D awards (amounts, running or not), STTR university partners, award titles and abstracts |
| **SEC XBRL** | `fetch_sec_xbrl.py` → `clean_xbrl.py` | R&D expense, revenue, cash and short-term investments (public companies) |
| **ClinicalTrials.gov** | `fetch_clinicaltrials.py` → `clean_clinicaltrials.py` | company trials, conditions and treatment types, university partners |
| **OpenAlex** | `fetch_openalex.py`, `fetch_openalex_ties.py` → `clean_openalex.py` | research topics; universities whose papers it funded or co-wrote (counts only) |

`combine_companies.py` joins all of them to the Capital IQ list; a missing
clean file leaves its columns blank, so there is no required order.

#### Matching companies across sources

Every source except XBRL uses one rule (`match_company`):

1. **Same name** — identical once case, spacing, punctuation and a leading
   "The" are ignored, with the same legal form → match. Names of three
   characters or fewer (acronyms) must also be confirmed.
2. **Similar name** — the same only once Holdings / Group / International /
   USA are ignored, or the legal forms differ. A match only if confirmed:
   both have a website → the websites must agree; otherwise → the ZIP codes
   must agree.
3. **Website only** — no name matches, but the website belongs to exactly
   one company in the source (a rename).

What can confirm a similar name depends on the source: SBIR has websites
and ZIPs; Form D has only ZIPs; OpenAlex has only websites; ClinicalTrials.gov
has neither, so only a same name matches. Rule 3 runs for SBIR and OpenAlex.

**XBRL** joins by ticker → SEC CIK, an exact identifier, so no name
comparison is needed; when the ticker gives nothing, the CIK from the
company's Form D match is tried.

## 6. Repository layout

```
NexusAI/                       (project folder; the product is BridgeAI)
├── config.yaml                 every path, weight, cutoff and model
├── requirements.txt, .env.example
├── check_export.py             check the Capital IQ export's columns
├── fetch_*.py                  download a public dataset
├── clean_*.py                  clean a dataset → data/cache/*.csv
├── combine_companies.py        Capital IQ + sources → companies_combined.xlsx
├── enrich_companies.py         Stage 0 → companies_enriched.xlsx
├── run_enrich.sh               combine + enrich in the background (caffeinate)
├── run_enrich.ps1              the same on Windows, in the window, PC kept awake
├── match_faculty.py            Stage 1 → data/output/<Name> Match ….xlsx
├── app.py                      shared-companies screen (python -m streamlit run app.py)
├── enrich_funding.py, enrich_sbir.py, enrich_xbrl.py   older source path; not run any
│                               more, but clean_formd.py uses enrich_funding.py's Form D reader
├── export_formd_raw.py, inspect_formd.py               check a Form D figure
├── run_tests.py                the test suite (§9): stubbed AI, no network
├── README.md, COMMANDS.md      how to run it; a command cheat-sheet
├── .streamlit/config.toml      app.py: localhost only, no usage statistics, no Deploy
├── nexus/                      the shared library
│   ├── settings.py, cache.py, excel_io.py
│   ├── capitaliq_layout.py     columns found by header name
│   ├── geo.py, prefilter.py, scoring.py, funding.py
│   ├── matching.py, groups.py, organisation.py
│   ├── company_profile.py      AI company profiles
│   ├── faculty_registration.py, publications.py, faculty_notes.py
│   ├── contact.py              download contact address, from .env
│   ├── overlap.py              companies shared by several faculty (app.py)
│   ├── overlap_check.py        the app's QA checks, from the workbooks
│   ├── output_check.py         automatic QA after each match run and enrichment
│   ├── vector_store.py         embeddings in SQLite (data/cache/embeddings.db)
├── tests/                      one file per test group (§9.1)
├── docs/DATA_DICTIONARY.md
└── data/                       git-ignored (licensed and internal data)
```

### 6.1 Data file lifecycle

| File | Written by | Behaviour |
|---|---|---|
| `input/*` | **You** | Read-only to the programs (except the Faculty Database Flag cell). |
| `sources/*` | You, or a `fetch_*` script | Downloaded public data. |
| `cache/*` | The clean steps, geocoding, embeddings and the AI calls | Grows over time (about 1.6 GB, plus the old 3.9 GB `embeddings.json` backup); this is what makes re-runs cheap. Delete a file only to force a rebuild (§6.2). |
| `companies_combined.xlsx` | `combine_companies.py` | Rebuilt from the raw export + clean files every run. |
| `companies_enriched.xlsx` | `enrich_companies.py` | Rebuilt from the combined file every run. `./run_enrich.sh` rebuilds both, so they match the current export; running `enrich_companies.py` alone uses whatever combined file is there. |
| `datasets/<name>/` | You | Saved company lists; also where faculty-notes leads are looked up. |
| `output/*.xlsx` | `match_faculty.py` | Never overwritten — each run writes a new timestamped file. |

### 6.2 Caches (`data/cache/`)

Each cache keeps the result of one costly step under the exact input it came
from. Any company list containing the same input reuses it - an address,
a description, a faculty profile - and a changed input (an edited
description, a new research paragraph, a new prompt version) does not match
and is done again. The address cache holds addresses only: which company is
at an address comes from the Capital IQ export each time.

| File | Holds | Looked up by | Written by | Size (Dec 2026) |
|---|---|---|---|---|
| `embeddings.db` (SQLite) | Embeddings, 1,536 32-bit numbers each | sha256 of the text embedded (company name + profile, or a faculty search text) | enrichment (companies), matching (faculty search texts) | 125,231; 1.0 GB |
| `geocode.json` | Location and which service found it; failures too, so a bad address is not retried | the cleaned address | enrichment | 103,803; 14 MB |
| `company_profiles.json` | AI-written company profiles | sha256 of profile version + model + source text | enrichment | 7,685; 9 MB |
| `alignment_scores.json` | Every numeric research-fit answer (score and reason), one per vote | sha256 of prompt version + model + faculty profile + company + industry + company text (+ vote number) | matching | 59,820; 18 MB |
| `company_scores.json` | Partnership answers, shared across faculty - NA answers included (83 of 3,044) | company name + a hash of prompt version + company text + university track record | matching | 3,044; 1 MB |
| `*_clean.csv`, `openalex_*.csv` | Cleaned public data | read whole by `combine_companies.py` | the clean steps | about 470 MB |
| `embeddings.json` | The old embeddings - a backup, no longer read | - | nothing (copied into `embeddings.db` once) | 3.9 GB |
| `funding_*.json`, `rd_xbrl.json` | Results of the older scripts | - | not used now | small |

**Saving.** A JSON cache is rewritten whole, and only when something in it
changed: during a run (research-fit answers every 500, enrichment every
2,500 companies) and at the end. `embeddings.db` adds rows on each save.
A research-fit answer of NA (a failed call, or the model saying it has no
information - the two look the same) is never saved, so it is asked again
next run; a partnership NA is saved and reused as neutral. A profile that
could not be written is not saved. Ctrl-C
during matching keeps the answers made so far.

**Starting again.** Changing a prompt version in the code (`ALIGN_VERSION`,
`PARTNER_VERSION`, `PROFILE_VERSION`) makes every earlier answer for that
step miss, so all of them are asked - and paid for - again. Deleting a cache
file makes the next run rebuild it: addresses at about one second each
(more than a day for all of them), embeddings, profiles and AI answers paid
again.

## 7. Known limitations

### Coverage and the shortlist

- **Companies outside the Capital IQ screen can never be matched.** The
  industries and regions screened decide who can appear (an ocean-science
  profile screened only on software and energy services missed offshore
  wind, ocean sensors and coastal consulting). Capital IQ's Northeast and
  Midatlantic regions do not include Pennsylvania.
- **The shortlist is the one lossy step.** A strong company that matches only
  one part of a profile, or whose description reads like a product catalogue,
  can rank just outside the 300 + 30-per-search places and is never scored. A
  larger list (e.g. after adding a region) pushes more such companies out.
  Raising `extra_per_search` is the lever.

### Scoring

- **Generic suppliers can be over-scored.** Instrument makers, IT services
  and compute providers sometimes score high because the researcher *could
  use* their products, even without interest in the field.
- **Big companies' descriptions list therapeutic areas or products, not
  methods**, so large pharma can score low for formulation or methods work;
  faculty-notes leads with a note are the remedy for companies a researcher
  names.
- **Votes that return NA are not cached and are asked again on the next
  run**, so a company scored on a single vote can move on or off a list
  between runs.
- **A short profile** (a few keywords, no publications) makes many companies
  look alike; publications or `extra_research` sharpen it.
- With a distance plateau (faculty notes), every company inside the plateau
  has the same distance score, so many companies tie at the cut-off for
  partnership scoring.

### Data quality

- **Publications exports can contain another researcher's papers** under the
  same name (seen when Scopus records are merged); check titles and use
  `ignore_publications`.
- **Old Capital IQ records** (acquired long ago) can still say "Operating";
  no website on record is the warning sign, and justifications say so.
- **The group rule can list a small subsidiary instead of its large parent**
  (e.g. the subsidiary ranks higher), so the parent appears only in All
  Companies.
- **Label gaps.** Some labs and CROs are labelled as clinics and some clinics
  as companies, which only changes the sheet they appear on.
- Matching across sources is exact-after-normalisation, not fuzzy: a
  misspelling or a rename without a shared website is a miss — deliberately,
  because a wrong match attributes another company's money.

### What the funding numbers do and do not mean

- **The funding score asks "is there money now?"**, so only current signals
  count: recent Form D money (since `combine.formd_recent_from`), SBIR/STTR awards still running on
  the day `clean_sbir.py` ran, and the latest SEC cash and R&D figures (aged
  by their year). Older money is kept only as yes/no (raised
  private money before; ever had an SBIR/STTR award) - there are no lifetime
  dollar totals.
- **The best single signal counts, not a sum** — a company with both cash in
  the bank and a recent raise has the same answer twice, not a bigger one.
- **Most federal award history is old.** Only a minority of matched
  companies have an award running now, so SBIR contributes far more to the
  university track record than to current money.
- An R&D figure far too small for a large company's revenue is treated as a
  different SEC item and left out rather than scored.
- No evidence is neutral (0.5), never a penalty: a company with no record is
  not necessarily unfunded.

### Coverage gaps in the source data

- Several fields these datasets offer are only partly filled. Where a field
  is missing, it means *unknown*, never *no* — an SBIR award with no end
  date (about half the file, mostly before 2015) counts as not running, so
  its university partner is listed as past even if the work continued; and
  a company with no recorded award is not necessarily unfunded.
- Because of that, the "current university partnership" signal can confirm
  a live collaboration but can never rule one out, and will always
  under-report. The historical partnership list is the more complete field.
- The university partner is only recorded on STTR awards, which are a
  minority of federal awards. Its absence says nothing about a company's
  academic ties in general.
- Placeholder values appear where real values should be — literal strings
  standing in for a missing name. These are filtered, but the filter list
  is maintained by hand and a new placeholder would pass through.
- SEC XBRL covers only public companies, which are the ones Capital IQ
  already describes well. It improves the signal on companies already
  known rather than reaching unknown ones.

### Running and tooling

- **Shortlist speed.** Each similarity search compares the profile with every
  company one at a time - a few seconds per search on a 30,000-company
  list, so about a minute per run there (Na Li's 7,000-company shortlist
  took 7 seconds); comparing all companies at once would make it a fraction
  of a second.
- **Two runs at once.** Embeddings are safe (SQLite adds rows). The JSON
  caches are not: each run rewrites the whole file when it saves, so the run
  that saves last drops the other run's new addresses, profiles or AI
  answers. Nothing is corrupted; the lost answers are asked - and paid for -
  again next time. Run faculty one after another.
- **Mac-only helpers.** `run_enrich.sh` and `caffeinate` exist only on Mac /
  Linux. On Windows `run_enrich.ps1` does the enrichment and keeps the PC
  awake, but runs in its window rather than in the background (no
  `--watch`, `--status` or `--stop`); a match run needs the PC kept awake
  through its power settings.
- **The automatic output QA flags, it does not stop.** A failed check is
  printed and recorded in Run Info, and the workbook is still written. If the
  check itself crashed, the run would report that faculty member as an
  error although the workbook had been written.
- **Missing employee figures score 0**, not a neutral value: companies
  without one are slightly behind on the 5% employee component.
- **The Good-fit wording is an instruction to the AI**, not checked: a Good
  fit's justification may still say "weak".
- **A reported $0** (e.g. SEC cash of exactly 0) counts as "no figure" in the
  funding score — neutral 0.5 — and the reason says "No funding record found".
- **The shared-companies screen joins companies by name.** A parent and its
  subsidiary (Novartis AG / Novartis Corporation) count as two companies, and
  so does one company spelt differently in two company lists.
- **Workbooks keep the rules of the day they were made.** Older workbooks
  have the old verdict names, no hidden columns, and miss later fixes; the
  automatic QA runs only when a workbook is made, so re-run a faculty member
  to bring theirs up to date.

### Approaches tested and rejected

- **Web search for funding figures.** Structured funding databases are
  paywalled, and search returns confident, relevant-looking results about
  *different* companies — one test asked for a small company's funding and
  the results supplied another firm's round. A dataset fails loudly when a
  company is absent; search fails silently, which at datasource scale
  cannot be caught by hand.
- **Bulk government spending databases.** The full archive requires
  terabytes of storage and a database server; the published subset covers
  only the most recent year, so companies with long award histories read as
  zero. The per-company API remains a viable option and is unexplored.

## 8. Roadmap

**Done** — Stage 0 and Stage 1; five public sources cleaned and combined;
AI company profiles; size tiers and provider sheet; three-vote alignment;
publications; faculty notes (leads, extra text, distance, ignored titles);
separate shortlist places for providers; grounded, verdict-first
justifications; verdicts renamed Best / Better / Good fit; special letters in
names (ı, ø, ł, ß); the download contact address in `.env`; a
shared-companies screen across faculty (`app.py`) with its own QA gate;
hidden columns in match workbooks; automatic QA after every match run and
enrichment; embeddings in SQLite (seconds to open, ~0.5 GB per run instead
of many GB); a test suite kept in step with this document (§9).

**Options discussed, not built**

1. Raise the per-search shortlist places from 30 to 60.
2. Tighten the alignment rubric so generic suppliers (compute, IT services,
   general lab tools) score at most 4 unless their description shows work in
   the researcher's field (re-scores all cached alignments).
3. A "Best fits outside the top 50" sheet for high-alignment companies that
   missed a tab on distance or partnership.
4. Re-ask an alignment until two numeric votes exist.
5. Cap the "like lead" searches (fewer extra companies per lead).
6. Leave finance and holding entities off the Researcher's leads sheet.
7. List a large parent alongside its smaller listed subsidiary.
8. A "Run pipeline" tab in the app: check the export, enrich and match by
   button, with live logs and a list of enriched company lists by industry.
9. Group a parent and its subsidiaries in the shared-companies screen.
10. A Windows version of `run_enrich.sh`, and the Windows notes in the README.
11. An industry column in the match workbook and the shared-companies screen
    (needs a finer Capital IQ industry data item).

## 9. Testing and quality checks

BridgeAI is checked in two ways: a **test suite** that checks the code on
made-up data, and **automatic checks** that every run makes on its real
output.

### 9.1 The test suite (run by hand)

```
python run_tests.py               # all 645 tests, about a minute
python run_tests.py -v            # each test's name
python run_tests.py --catalogue   # the list in Appendix A
```

Every test builds its own throwaway project in a temporary folder, with a
stubbed AI client and geocoder: no API key, no network, and `data/` is never
read or written. Run it after any code change, a new installation, or a move
to another computer. Group 37 fails if this table or Appendix A no longer
matches the tests.

| # | Group (file) | Tests | What it covers |
|---|---|---|---|
| 1 | **Scoring math** (`tests/test_scoring.py`) | 41 | Revenue and employee parsing; distance, employee and revenue score formulas; min–max normalisation; reading the AI's answers; caches written only when changed. |
| 2 | **Excel read/write** (`tests/test_data_io.py`) | 20 | Capital IQ export quirks (blank cells, footer rows, missing files); the Faculty Database Flag written without damaging the sheet; enriched-file round trip; outputs never overwritten; workbook layout. |
| 3 | **Pre-filter & geocoding** (`tests/test_prefilter.py`) | 21 | Text embedded per company; similarity ranking; shortlist selection; address cleaning; distance in miles. |
| 4 | **Embeddings in SQLite** (`tests/test_vector_store.py`) | 10 | One-time copy of embeddings.json exact and resumable (entries cut between pieces, damaged file); the old file untouched; shortlist identical to the original values; two runs writing at once. |
| 5 | **Company-name matching** (`tests/test_matching.py`) | 49 | Name normalisation, state and ZIP from addresses, website domains, legal forms, match confidence - built from real rows that once matched wrongly. |
| 6 | **Company match rule** (`tests/test_company_match_rule.py`) | 35 | Same name / similar name confirmed by website or ZIP / website only; acronyms; repeated Capital IQ rows. |
| 7 | **Funding join** (`tests/test_funding_join.py`) | 22 | The older funding caches joined onto companies; a missing cache gives blank columns, not an error; ticker parsing. |
| 8 | **Funding score** (`tests/test_funding_score.py`) | 38 | Log scale, ageing by year, best signal wins, absence vs zero, the R&D sanity rule; academic adjustment bonuses, penalties and caps; `auto` years that move forward with the date, or a year written in config.yaml. |
| 9 | **SBIR cleaning** (`tests/test_clean_sbir.py`) | 30 | Raw SBIR/STTR awards to one clean row each: values, research institution, running today, UEI, output file. |
| 10 | **Form D cleaning** (`tests/test_clean_formd.py`) | 29 | Which filings are kept; one fundraise filed several times; separate fundraises; money raised since the last filing. |
| 11 | **XBRL cleaning** (`tests/test_clean_xbrl.py`) | 23 | SEC frames to one row per company, concept and period; which tag wins; files and columns. |
| 12 | **XBRL fetch + combine** (`tests/test_xbrl_pipeline.py`) | 36 | Periods asked for (annual years and quarter-ends follow the date); saved downloads reused; ticker, then Form D CIK; revenue filled from SEC. |
| 13 | **ClinicalTrials.gov cleaning** (`tests/test_clean_clinicaltrials.py`) | 23 | API pages to one row per trial per company; university partners; status; fields; the download. |
| 14 | **ClinicalTrials.gov combine** (`tests/test_ctgov_combine.py`) | 12 | Trial columns on the combined file and how a company is found. |
| 15 | **OpenAlex ties fetch** (`tests/test_fetch_openalex_ties.py`) | 12 | Questions asked per company and grouping of the answers (network replaced); saved answers reused, and asked again for a new year, --older-than and --refresh (resumable, old answer kept until replaced). |
| 16 | **OpenAlex cleaning** (`tests/test_clean_openalex.py`) | 5 | Saved answers to the two clean files. |
| 17 | **OpenAlex combine** (`tests/test_openalex_combine.py`) | 5 | OpenAlex columns on the combined file. |
| 18 | **SBIR no-UEI grouping** (`tests/test_sbir_grouping.py`) | 3 | Older awards without a UEI grouped by name and legal form, so different companies sharing a word stay apart. |
| 19 | **Capital IQ export layout** (`tests/test_capitaliq_layout.py`) | 8 | Columns found by header name in any order; a missing column stops with a readable message. |
| 20 | **Company profiles (AI)** (`tests/test_company_profile.py`) | 5 | Profiles only where SBIR / trial / OpenAlex text exists, built from the description plus that text, cached. |
| 21 | **Faculty registration form** (`tests/test_faculty_registration.py`) | 7 | Research fields only (never emails); the labelled profile; sector match; a run by --row. |
| 22 | **Faculty publications** (`tests/test_publications.py`) | 19 | Weights by age and type; their own shortlist search; top titles in the profile; accents, middle names, special letters, a leading "Md". |
| 23 | **Grounding (no hallucination)** (`tests/test_grounding.py`) | 5 | Prompts forbid outside knowledge; an invented figure or university sends a justification back; plain data-only fallback. |
| 24 | **Alignment votes** (`tests/test_alignment_votes.py`) | 5 | Three asks per company, the middle numeric score; NA only when every ask is NA. |
| 25 | **Verdicts in justifications** (`tests/test_verdicts.py`) | 7 | Exactly one verdict, at the start, the one the score gives - on every tab of a real run. |
| 26 | **Review fixes** (`tests/test_match_fixes.py`) | 20 | NA partnership counts as neutral; excluded statuses; hospitals and clinics labelled; minimum alignment; separate keyword searches; the R&D sanity rule; `--sample` works without `--full`. |
| 27 | **QA fixes** (`tests/test_qa_fixes.py`) | 23 | Stricter alignment scale and Mid/Large floor 4; vet makers vs clinics; stub descriptions; trial partners; corporate groups; tab order switch. |
| 28 | **Batch QA fixes (voice, parents, website, vet)** (`tests/test_batch_fixes.py`) | 16 | No "my work"; one parent written two ways is one group; the no-website note; vet product sellers are companies; same-name records kept apart. |
| 29 | **Faculty notes (leads, distance, extra text)** (`tests/test_faculty_notes.py`) | 13 | No entry = unchanged output; extra research text; distance plateau; ignored publications; leads scored, shown and searched. |
| 30 | **Shortlist: companies vs clinics** (`tests/test_shortlist.py`) | 4 | Separate shortlist places for companies and hospitals/clinics; clinics listed only from 4. |
| 31 | **Download contact (CONTACT_EMAIL)** (`tests/test_contact.py`) | 4 | The contact address comes from .env; no address in the download scripts; the SEC download stops without one. |
| 32 | **Hidden columns in match workbooks** (`tests/test_hidden_columns.py`) | 5 | D and F–W hidden in the file itself, values kept; other sheets untouched; config choices; a real run. |
| 33 | **Automatic output QA (match + enrich)** (`tests/test_output_check.py`) | 7 | The end-of-run checks pass on a real run, and 17 + 7 deliberate mistakes are each caught by the right check. |
| 34 | **Shared companies app (overlap)** (`tests/test_overlap.py`) | 14 | Reading match workbooks; counting a company once per faculty; filters; newest run; Excel download; the page. |
| 35 | **Shared companies app QA (cross-check, page)** (`tests/test_overlap_qa.py`) | 33 | 200 random cases against a simple reference; reading and counting edge cases; the page, its filters and its QA gate; older Streamlit. |
| 36 | **End-to-end pipeline** (`tests/test_pipeline.py`) | 28 | Full runs; Flag flips; resume after an interruption; caches reused; one bad faculty does not stop the rest; --dry-run spends nothing; size tiers; --full; providers. |
| 37 | **Windows (paths, run_enrich.ps1)** (`tests/test_windows.py`) | 5 | No Mac / Linux-only paths such as /tmp in the code (and the check catches the old one); run_enrich.ps1 is plain ASCII for Windows PowerShell 5.1 and runs what run_enrich.sh runs, keeping the PC awake. |
| 38 | **Docs in step with the tests** (`tests/test_docs.py`) | 3 | This section and Appendix A list every test group and test; the docs state the real total. |
| | **Total** | **645** | |

### 9.2 Automatic checks during every run

| When | Check | If something is wrong |
|---|---|---|
| `check_export.py`, and again at combine / enrich | Every needed Capital IQ column found by name and filled in | Reports or stops with the column and the data item to export |
| Faculty notes loaded | Valid YAML; known field names | Stops with a message naming the field |
| Match: `output.hidden_columns` | Every name is a real column | Reports the name; the column stays visible |
| Match: alignment | A failed AI answer is not saved | Asked again on the next run |
| Match: each justification | No figure or university outside our data; no first person | Sent back once; then a plain data-only justification |
| Match: each justification | Starts with the verdict its score gives | The label is replaced |
| End of enrichment | 8 checks (below) | `[QA] enriched file: FAILED` with the checks |
| End of a match run | 24 checks (below) | `[QA] ... FAILED` with the checks; also in Run Info |
| Shared-companies screen | 19 checks (below) | "QA failed" and no result shown |

**End of enrichment** (`nexus/output_check.py`): (1) same companies as the
combined file, same order; (2) distance score = exp(−miles / decay), no
address = 0; (3) employee score; (4) revenue score bands; (5) funding score
re-computed from Form D, SEC, SBIR and OpenAlex; (6) academic adjustment
re-computed; (7) organisation type is a known label; (8) every company has an
embedding key.

**End of a match run** (`nexus/output_check.py`): (1) sheets present;
(2) Researcher's leads first; (3) at most 50 per tab; (4) ranks 1, 2, 3 …;
(5) tabs in the configured order, leads by research fit; (6) minimum
research-fit score per size tab; (7) no unscored company on a size tab;
(8) Hospitals & Clinics holds only providers; (9) providers scored 4 or more;
(10) no provider on a size tab; (11) organisation type known; (12) every
listed company has a justification; (13) it starts with the verdict its score
gives; (14) no "my work"; (15) the no-website note exactly where there is no
website; (16) no Acquired / Out of Business / Liquidating company; (17) scores
in range; (18) partnership score present; (19) funding score present; (20) no
company on two tabs; (21) hidden columns as in config; (22) All Companies
marks exactly the tab companies as Listed; (23) Run Info weights equal
config; (24) Run Info names the faculty member.

**Shared-companies screen** (`nexus/overlap_check.py`, workbooks re-read with
its own rules): (1) newest workbook per faculty; (2) every listed company
read; (3) same shared companies; (4) same faculty per company; (5) faculty
count; (6) verdict per faculty; (7) Best fits; (8) order; (9) each
company's faculty by overall score, highest first; (10) shared by 3 or
more; (11) one detail row per company per faculty; (12) detail found under
the table's name; (13) detail rows belong to listed companies; (14) where
listed; (15) verdict; (16) research-fit score; (17) overall score;
(18) justification; (19) Excel download matches the table.

## Appendix A — Every test

Generated by `python run_tests.py --catalogue` - 645 tests in 38 groups.

<details><summary><b>Scoring math</b> - 41 tests (<code>tests/test_scoring.py</code>)</summary>

- `TestCacheOnlyWritesWhenChanged.test_a_changed_value_is_written` - a changed value is written
- `TestCacheOnlyWritesWhenChanged.test_a_clean_cache_does_not_rewrite_the_file` - a clean cache does not rewrite the file
- `TestCacheOnlyWritesWhenChanged.test_a_never_saved_cache_still_writes_the_first_time` - Skipping on 'not dirty' must not skip creating the file at all.
- `TestCacheOnlyWritesWhenChanged.test_a_real_change_is_written` - a real change is written
- `TestCacheOnlyWritesWhenChanged.test_setting_the_same_value_is_not_a_change` - setting the same value is not a change
- `TestDistanceAtTheReferencePoint.test_nan_and_junk_are_unknown` - nan and junk are unknown
- `TestDistanceAtTheReferencePoint.test_unknown_distance_still_scores_zero` - unknown distance still scores zero
- `TestDistanceAtTheReferencePoint.test_zero_beats_any_real_distance` - zero beats any real distance
- `TestDistanceAtTheReferencePoint.test_zero_miles_is_the_top_score` - A company in Storrs used to score 0.0 for proximity - the same
- `TestDistanceScore.test_bounded_0_to_1` - bounded 0 to 1
- `TestDistanceScore.test_decay_shape` - decay shape
- `TestDistanceScore.test_missing_distance_scores_zero` - missing distance scores zero
- `TestDistanceScore.test_zero_distance_is_on_campus_not_no_data` - Reversed from v1, where 0.0 was the sentinel for "no distance".
- `TestEmployeeScore.test_at_and_above_cap_is_one` - at and above cap is one
- `TestEmployeeScore.test_below_cap_is_proportional` - below cap is proportional
- `TestEmployeeScore.test_zero_is_zero` - zero is zero
- `TestNormalize.test_all_none` - all none
- `TestNormalize.test_basic_min_max` - basic min max
- `TestNormalize.test_constant_series_does_not_divide_by_zero` - constant series does not divide by zero
- `TestNormalize.test_empty_list` - empty list
- `TestNormalize.test_none_becomes_zero` - none becomes zero
- `TestParseEmployees.test_junk_becomes_zero` - junk becomes zero
- `TestParseEmployees.test_missing_becomes_zero` - missing becomes zero
- `TestParseEmployees.test_plain_and_comma` - plain and comma
- `TestParseRevenue.test_blank_and_nan_are_missing` - blank and nan are missing
- `TestParseRevenue.test_dash_is_missing` - dash is missing
- `TestParseRevenue.test_float_input` - float input
- `TestParseRevenue.test_junk_is_missing_not_a_crash` - junk is missing not a crash
- `TestParseRevenue.test_plain_number` - plain number
- `TestParseRevenue.test_thousands_separator` - thousands separator
- `TestParseScoreReason.test_explicit_na` - explicit na
- `TestParseScoreReason.test_malformed_json_becomes_na` - malformed json becomes na
- `TestParseScoreReason.test_missing_reason_gets_placeholder` - missing reason gets placeholder
- `TestParseScoreReason.test_out_of_range_scores_are_clamped` - out of range scores are clamped
- `TestParseScoreReason.test_unexpected_score_type_becomes_na` - unexpected score type becomes na
- `TestParseScoreReason.test_valid_json` - valid json
- `TestRevenueScore.test_500m_now_beats_40m` - The old curve peaked at $30-60m and hit zero at $1bn.
- `TestRevenueScore.test_missing_is_neutral` - missing is neutral
- `TestRevenueScore.test_small_and_mid` - small and mid
- `TestRevenueScore.test_sweet_spot_is_full_marks` - sweet spot is full marks
- `TestRevenueScore.test_taper_then_floor_for_giants` - taper then floor for giants

</details>

<details><summary><b>Excel read/write</b> - 20 tests (<code>tests/test_data_io.py</code>)</summary>

- `TestEnrichedRoundTrip.test_missing_enriched_file_tells_you_to_run_stage_0` - missing enriched file tells you to run stage 0
- `TestEnrichedRoundTrip.test_write_then_read` - write then read
- `TestFacultyDatabase.test_blank_rows_skipped` - blank rows skipped
- `TestFacultyDatabase.test_flag_is_uppercased` - flag is uppercased
- `TestFacultyDatabase.test_missing_faculty_file_raises_clear_error` - missing faculty file raises clear error
- `TestFacultyDatabase.test_reads_faculty_fields` - reads faculty fields
- `TestFacultyDatabase.test_set_flag_writes_and_preserves_other_cells` - set flag writes and preserves other cells
- `TestOutputWorkbook.test_creates_three_sheets` - creates three sheets
- `TestOutputWorkbook.test_omits_all_companies_sheet_when_not_supplied` - omits all companies sheet when not supplied
- `TestOutputWorkbook.test_one_tab_per_pass` - one tab per pass
- `TestOutputWorkbook.test_run_info_records_profile_and_weights` - run info records profile and weights
- `TestOutputWorkbook.test_top_matches_values` - top matches values
- `TestReadCapitalIQ.test_blank_cells_become_none_not_nan` - Regression: real Capital IQ files deliver blanks as float NaN,
- `TestReadCapitalIQ.test_dash_values_preserved_as_dash` - '-' is Capital IQ's 'no data' marker and must survive to the
- `TestReadCapitalIQ.test_missing_file_raises_clear_error` - missing file raises clear error
- `TestReadCapitalIQ.test_reads_all_rows` - reads all rows
- `TestReadCapitalIQ.test_stops_at_first_blank_company` - Capital IQ appends footer text below the data; the reader must
- `TestUniquePath.test_adds_suffix_when_taken` - adds suffix when taken
- `TestUniquePath.test_increments_past_multiple_collisions` - increments past multiple collisions
- `TestUniquePath.test_returns_path_unchanged_when_free` - returns path unchanged when free

</details>

<details><summary><b>Pre-filter & geocoding</b> - 21 tests (<code>tests/test_prefilter.py</code>)</summary>

- `TestAddressCleaning.test_none_and_empty` - none and empty
- `TestAddressCleaning.test_prefers_headquarters_block_when_several` - prefers headquarters block when several
- `TestAddressCleaning.test_single_block_passes_through` - single block passes through
- `TestAddressCleaning.test_strips_headquarters_country_and_phone` - strips headquarters country and phone
- `TestCompanyEmbeddingText.test_dash_description_dropped` - dash description dropped
- `TestCompanyEmbeddingText.test_missing_description_variants` - missing description variants
- `TestCompanyEmbeddingText.test_name_and_description_joined` - name and description joined
- `TestCompanyEmbeddingText.test_never_returns_empty_when_name_present` - Important: a company with no description still gets embeddable
- `TestDistanceMiles.test_known_distance_hartford` - known distance hartford
- `TestDistanceMiles.test_none_coordinates` - none coordinates
- `TestDistanceMiles.test_same_point_is_zero` - same point is zero
- `TestRankBySimilarity.test_identical_vectors_score_one` - identical vectors score one
- `TestRankBySimilarity.test_magnitude_does_not_matter_only_direction` - Cosine measures angle: a doubled vector is equally similar.
- `TestRankBySimilarity.test_missing_vector_ranks_last` - missing vector ranks last
- `TestRankBySimilarity.test_more_similar_text_scores_higher` - more similar text scores higher
- `TestRankBySimilarity.test_orthogonal_vectors_score_zero` - orthogonal vectors score zero
- `TestRankBySimilarity.test_zero_vector_does_not_divide_by_zero` - zero vector does not divide by zero
- `TestSelectCandidates.test_cutoff_larger_than_list_returns_all` - cutoff larger than list returns all
- `TestSelectCandidates.test_takes_top_n_in_descending_order` - takes top n in descending order
- `TestSelectCandidates.test_ties_do_not_lose_companies` - ties do not lose companies
- `TestSelectCandidates.test_zero_means_take_everything` - zero means take everything

</details>

<details><summary><b>Embeddings in SQLite</b> - 10 tests (<code>tests/test_vector_store.py</code>)</summary>

- `TestImport.test_copied_once_only` - copied once only
- `TestImport.test_copy_is_exact` - copy is exact
- `TestImport.test_damaged_json` - damaged json
- `TestImport.test_entries_split_across_pieces` - entries split across pieces
- `TestImport.test_no_json_no_problem` - no json no problem
- `TestImport.test_resume_after_interruption` - resume after interruption
- `TestStore.test_set_get_save` - set get save
- `TestStore.test_shortlist_identical` - Ranking from stored embeddings = ranking from the original lists.
- `TestStore.test_two_runs_writing_at_once` - two runs writing at once
- `TestStore.test_unchanged_value_writes_nothing` - unchanged value writes nothing

</details>

<details><summary><b>Company-name matching</b> - 49 tests (<code>tests/test_matching.py</code>)</summary>

- `TestDomainsRelated.test_hyphen_is_punctuation_not_a_difference` - E-TrolZ is etrolz.com in Capital IQ, e-trolz.com in SBIR.
- `TestDomainsRelated.test_identical` - identical
- `TestDomainsRelated.test_missing_values` - missing values
- `TestDomainsRelated.test_real_containment_pairs` - Every pair below is a real company in the datasource whose
- `TestDomainsRelated.test_same_stem_different_tld` - Bitome is bitome.net in Capital IQ and bitome.com in SBIR.
- `TestDomainsRelated.test_shared_prefix_alone_is_not_enough` - casimirtrials.com runs clinical trials; casimirspace.com builds
- `TestDomainsRelated.test_short_stems_prove_nothing` - 'bio' inside 'biotech' must not merge two companies.
- `TestDomainsRelated.test_subdomain_is_ignored` - New England Biolabs: international.neb.com vs neb.com.
- `TestDomainsRelated.test_suffixed_domain_is_the_same_company` - nflectionrx.com redirects to nflection.com - one company.
- `TestDomainsRelated.test_unrelated` - unrelated
- `TestLegalSuffix.test_different_forms_differ` - Casimir, LLC and CASIMIR, INC are two different companies.
- `TestLegalSuffix.test_no_suffix_is_none` - no suffix is none
- `TestLegalSuffix.test_only_the_last_word_counts` - 'Kadmon Corporation, LLC' is an LLC, not a corporation.
- `TestLegalSuffix.test_spelling_variants_compare_equal` - spelling variants compare equal
- `TestLegalSuffix.test_trailing_the_is_skipped` - trailing the is skipped
- `TestMatchConfidence.test_a_generic_name_is_rescued_by_a_matching_state` - a generic name is rescued by a matching state
- `TestMatchConfidence.test_a_rebrand_keeps_its_match_when_the_state_agrees` - Lyra Therapeutics was 480 Biomedical and never left MA. Five real
- `TestMatchConfidence.test_any_of_several_states_may_agree` - A company with decades of awards appears under several addresses.
- `TestMatchConfidence.test_both_signals_disagreeing_is_suspect` - Different state AND a different website - two companies.
- `TestMatchConfidence.test_matching_website_beats_a_state_disagreement` - Aprea: Capital IQ says MA, SBIR says PA, both say aprea.com.
- `TestMatchConfidence.test_missing_website_on_one_side_is_not_disagreement` - SBIR fills Company Website only 55.9% of the time. A blank must
- `TestMatchConfidence.test_no_corroboration_and_generic_name_is_suspect` - The one case a name match cannot carry on its own: a name common
- `TestMatchConfidence.test_no_corroboration_but_distinctive_name` - Nothing to check against, but 'evolveimmune therapeutics' is not
- `TestMatchConfidence.test_only_a_differing_website_rejects` - Casimir: same name, casimirtrials.com here, casimirspace.com in
- `TestMatchConfidence.test_related_domain_rescues_a_state_disagreement` - NFlection: MA here, PA in SBIR, nflectionrx.com vs nflection.com.
- `TestMatchConfidence.test_relocation_is_not_a_rejection` - BrightSpec is in MA; its SBIR awards are stamped VA. Same company.
- `TestMatchConfidence.test_same_state_is_high` - same state is high
- `TestMatchConfidence.test_short_distinctive_name_survives_a_state_match` - Real bug: 'statadx' was rejected for being seven characters long
- `TestMatchConfidence.test_suspect_is_excluded_from_trusted` - suspect is excluded from trusted
- `TestMatchConfidence.test_website_agreement_alone_is_enough` - website agreement alone is enough
- `TestNormaliseCompanyName.test_ampersand_becomes_and` - ampersand becomes and
- `TestNormaliseCompanyName.test_empty_and_none` - empty and none
- `TestNormaliseCompanyName.test_legal_suffixes_stripped_repeatedly` - legal suffixes stripped repeatedly
- `TestNormaliseCompanyName.test_meaningful_words_are_kept` - 'Therapeutics' distinguishes real companies; it must survive.
- `TestNormaliseCompanyName.test_openalex_country_tag_removed` - openalex country tag removed
- `TestNormaliseCompanyName.test_spelling_variants_collapse_to_one_key` - The whole point: SBIR shouts, Capital IQ punctuates.
- `TestStateCode.test_case_and_whitespace` - case and whitespace
- `TestStateCode.test_full_name_and_abbreviation_agree` - SBIR writes 'Massachusetts', Form D writes 'MA'.
- `TestStateCode.test_two_word_states` - two word states
- `TestStateCode.test_unusable_input` - unusable input
- `TestStateFromAddress.test_no_state_present` - no state present
- `TestStateFromAddress.test_street_name_is_not_mistaken_for_a_state` - Real bug: '201 Washington St., Boston, Massachusetts' -> WA.
- `TestStateFromAddress.test_takes_the_last_state_not_the_first` - takes the last state not the first
- `TestStateFromAddress.test_two_letter_form` - two letter form
- `TestWebsiteDomain.test_bare_word_is_not_a_domain` - bare word is not a domain
- `TestWebsiteDomain.test_placeholders_return_none` - placeholders return none
- `TestWebsiteDomain.test_port_and_userinfo_removed` - port and userinfo removed
- `TestWebsiteDomain.test_social_and_directory_urls_are_not_company_websites` - SBIR lists linkedin.com as Xsphera's website. Treating that as a
- `TestWebsiteDomain.test_strips_scheme_www_path_and_query` - strips scheme www path and query

</details>

<details><summary><b>Company match rule</b> - 35 tests (<code>tests/test_company_match_rule.py</code>)</summary>

- `TestCapitalIQDuplicates.test_different_names_never_merged` - different names never merged
- `TestCapitalIQDuplicates.test_same_name_different_websites_stay_separate` - same name different websites stay separate
- `TestCapitalIQDuplicates.test_same_name_no_website_same_zip_kept_once` - Adgero: same street, suite and ZIP, listed as Pittstown and Princeton.
- `TestCapitalIQDuplicates.test_same_name_nothing_to_compare_stays_separate` - same name nothing to compare stays separate
- `TestCapitalIQDuplicates.test_same_name_same_website_kept_once_most_complete` - same name same website kept once most complete
- `TestCapitalIQDuplicates.test_tie_keeps_the_first_and_order_is_kept` - tie keeps the first and order is kept
- `TestRule.test_acronym_same_name_needs_confirmation` - 3 characters or fewer: HSS, Inc. in New York is not every HSS.
- `TestRule.test_country_in_either_name_is_ignored` - 'Anchiano Therapeutics Israel Ltd.' (trial sponsor) is Capital IQ's
- `TestRule.test_missing_legal_form_needs_confirmation` - missing legal form needs confirmation
- `TestRule.test_no_match` - no match
- `TestRule.test_renamed_company_found_by_its_old_name` - Form D: one CIK filed as Durin Technologies, then Durin Life
- `TestRule.test_same_name_matches_even_if_websites_differ` - NeuroFlow: Capital IQ lists its parent's website.
- `TestRule.test_same_name_matches_without_checks` - same name matches without checks
- `TestRule.test_short_but_not_acronym_same_name_matches` - Your rule: an identical name is the same company.
- `TestRule.test_similar_name_confirmed_by_website` - similar name confirmed by website
- `TestRule.test_similar_name_confirmed_by_zip_when_no_website` - similar name confirmed by zip when no website
- `TestRule.test_similar_name_different_websites_is_different_company` - Casimir, LLC (casimirtrials.com) is not CASIMIR, INC (casimirspace.com),
- `TestRule.test_similar_name_nothing_to_compare` - similar name nothing to compare
- `TestRule.test_similar_name_zip_differs` - similar name zip differs
- `TestRule.test_two_namesakes_nothing_picks` - two namesakes nothing picks
- `TestRule.test_two_namesakes_zip_picks_one` - two namesakes zip picks one
- `TestRule.test_website_only_catches_a_rename` - website only catches a rename
- `TestSameName.test_abbreviated_legal_form_is_the_same` - abbreviated legal form is the same
- `TestSameName.test_ampersand_and_ticker_tag` - ampersand and ticker tag
- `TestSameName.test_bracketed_text_ignored` - bracketed text ignored
- `TestSameName.test_case_spaces_punctuation_ignored` - case spaces punctuation ignored
- `TestSameName.test_country_as_first_word_kept` - country as first word kept
- `TestSameName.test_country_in_the_name_ignored` - country in the name ignored
- `TestSameName.test_different_legal_form_is_not_the_same` - different legal form is not the same
- `TestSameName.test_empty` - empty
- `TestSameName.test_extra_word_is_not_the_same` - extra word is not the same
- `TestSameName.test_missing_legal_form_is_not_the_same` - Could be a different company - must be confirmed.
- `TestZip.test_capital_iq_block` - capital iq block
- `TestZip.test_phone_number_not_taken_for_zip` - phone number not taken for zip
- `TestZip.test_zip5` - zip5

</details>

<details><summary><b>Funding join</b> - 22 tests (<code>tests/test_funding_join.py</code>)</summary>

- `TestFundingColumns.test_columns_are_stable_when_no_match` - columns are stable when no match
- `TestFundingColumns.test_company_in_both_sources` - company in both sources
- `TestFundingColumns.test_company_in_neither_source` - company in neither source
- `TestFundingColumns.test_every_declared_column_is_produced` - The workbook layout is built from FUNDING_COLUMNS, so a column
- `TestFundingColumns.test_no_caches_at_all` - no caches at all
- `TestFundingColumns.test_provenance_is_carried` - provenance is carried
- `TestFundingColumns.test_rd_columns_blank_for_a_private_company` - rd columns blank for a private company
- `TestFundingColumns.test_rd_expense_is_not_counted_as_funding` - R&D spend is money going OUT. It must never inflate the funding
- `TestFundingColumns.test_recent_never_borrows_from_lifetime` - Dormant Labs raised $38m, all of it before 2006. It must read as
- `TestFundingColumns.test_the_revenue_tag_is_recorded` - No single XBRL tag covers every company, so which one supplied a
- `TestFundingColumns.test_university_columns_are_source_neutral` - Named without a prefix because OpenAlex will feed the same two.
- `TestFundingColumns.test_xbrl_revenue_does_not_touch_the_funding_figures` - Revenue is money the company earned, not money raised. It must
- `TestFundingColumns.test_zero_is_not_reported_as_a_figure` - zero is not reported as a figure
- `TestLoadCaches.test_corrupt_cache_is_skipped_not_fatal` - corrupt cache is skipped not fatal
- `TestLoadCaches.test_missing_directory_is_not_an_error` - A source step that has never run must not break enrichment.
- `TestLoadCaches.test_one_cache_present` - one cache present
- `TestLoadCaches.test_reads_all` - reads all
- `TestSummarise.test_counts_companies_lit_up` - counts companies lit up
- `TestSummarise.test_nan_revenue_counts_as_missing` - pandas writes a blank cell as NaN, and NaN is TRUTHY in Python -
- `TestTickerParsing.test_bare_symbol` - bare symbol
- `TestTickerParsing.test_exchange_prefix_stripped` - exchange prefix stripped
- `TestTickerParsing.test_private_companies_have_none` - private companies have none

</details>

<details><summary><b>Funding score</b> - 38 tests (<code>tests/test_funding_score.py</code>)</summary>

- `TestAcademicAdjustment.test_bonuses_add_up_to_the_cap` - bonuses add up to the cap
- `TestAcademicAdjustment.test_current_partner_counts_against` - current partner counts against
- `TestAcademicAdjustment.test_nothing_known` - nothing known
- `TestAcademicAdjustment.test_penalties_capped` - penalties capped
- `TestAcademicAdjustment.test_row_level_reads_the_combined_columns` - row level reads the combined columns
- `TestAcademicAdjustment.test_trials_not_penalised_by_default` - trials not penalised by default
- `TestAcademicAdjustment.test_trials_penalty_when_switched_on` - trials penalty when switched on
- `TestAcademicAdjustment.test_true_false_read_back_as_numbers` - pandas reads a True/False column with blanks as 1.0 / 0.0 - the
- `TestCompanyFundingScore.test_blank_and_nan_are_no_record` - blank and nan are no record
- `TestCompanyFundingScore.test_cash_aged_by_its_date` - cash aged by its date
- `TestCompanyFundingScore.test_formd_raised_bonus_only_for_small_or_unknown` - formd raised bonus only for small or unknown
- `TestCompanyFundingScore.test_oa_funded_needs_a_recent_year` - oa funded needs a recent year
- `TestCompanyFundingScore.test_reads_the_combined_columns` - reads the combined columns
- `TestLogScore.test_absence_is_none_not_zero` - None means 'no record', 0.0 means 'we know it is tiny'. The
- `TestLogScore.test_beyond_the_ends_is_clamped` - beyond the ends is clamped
- `TestLogScore.test_each_tenfold_step_is_evenly_spaced` - That is what makes it a log scale rather than a linear one.
- `TestLogScore.test_ends_of_the_scale` - ends of the scale
- `TestLogScore.test_junk_does_not_raise` - junk does not raise
- `TestLogScore.test_nan_reads_as_absent` - pandas writes a blank cell as NaN, and NaN is TRUTHY in Python -
- `TestLogScore.test_the_median_company_does_not_collapse` - Scored LINEARLY against the maximum, the median Form D raise of
- `TestLogScore.test_zero_and_negative_read_as_absent` - zero and negative read as absent
- `TestMoneyScore.test_best_signal_counts_not_the_sum` - best signal counts not the sum
- `TestMoneyScore.test_each_signal_full_marks_at_its_high_end` - each signal full marks at its high end
- `TestMoneyScore.test_formd_raised_bonus_only_without_signals` - formd raised bonus only without signals
- `TestMoneyScore.test_no_signal_is_neutral` - no signal is neutral
- `TestMoneyScore.test_oa_funded_recently_is_full_marks` - oa funded recently is full marks
- `TestMoneyScore.test_old_money_shrinks_towards_neutral_not_below` - old money shrinks towards neutral not below
- `TestMoneyScore.test_tiny_money_reads_tiny` - A $0.5m raise is evidence of little money - below an unknown.
- `TestRecency.test_last_year_is_discounted` - last year is discounted
- `TestRecency.test_no_date_is_treated_as_old_not_fresh` - no date is treated as old not fresh
- `TestRecency.test_old_money_is_heavily_discounted` - Money awarded in 2011 was spent in 2011.
- `TestRecency.test_the_most_recent_source_wins` - A company still filing Form D is current whether or not its SBIR
- `TestRecency.test_this_year_is_full_weight` - this year is full weight
- `TestYearsMoveForward.test_a_year_written_in_config_is_kept` - A year or date written in config.yaml instead of auto is used as written.
- `TestYearsMoveForward.test_auto_gives_the_old_fixed_values_in_december_2026` - On 16 Dec 2026 auto equals the years config.yaml used to hold, so results did not change.
- `TestYearsMoveForward.test_auto_moves_on_after_the_annual_reports` - From 31 Mar 2027 the cut-offs are 2026, and the funding reason says so.
- `TestYearsMoveForward.test_auto_spellings` - auto in any case, or a missing setting, is worked out; a number is kept.
- `TestYearsMoveForward.test_latest_annual_year_waits_for_annual_reports` - The year just ended counts once its annual reports are due (year end + 90 days).

</details>

<details><summary><b>SBIR cleaning</b> - 30 tests (<code>tests/test_clean_sbir.py</code>)</summary>

- `TestActiveToday.test_active_depends_on_the_date_it_is_run` - The same award is active on one day and not the next - which is
- `TestActiveToday.test_ended_yesterday_is_not_active` - ended yesterday is not active
- `TestActiveToday.test_ending_today_is_active` - The boundary. Nothing can be charged AFTER the end date, so on
- `TestActiveToday.test_future_end_date_is_active` - future end date is active
- `TestActiveToday.test_no_end_date_is_not_active` - Half the file - mostly pre-2015 awards - has no end date.
- `TestOutputFile.test_a_companys_awards_sit_together_newest_first` - a companys awards sit together newest first
- `TestOutputFile.test_every_other_row_is_kept` - every other row is kept
- `TestOutputFile.test_exactly_the_expected_columns_in_order` - exactly the expected columns in order
- `TestOutputFile.test_newest_award_year_first_even_if_older_contract_runs_longer` - QA finding: sorting by end date put a 2016 award with a long
- `TestOutputFile.test_personal_data_never_appears` - The raw file carries contact and PI names, emails and phones.
- `TestOutputFile.test_placeholder_title_and_abstract_blanked` - placeholder title and abstract blanked
- `TestOutputFile.test_rows_without_a_company_are_dropped` - rows without a company are dropped
- `TestResearchInstitution.test_placeholders_become_blank` - 'Stub' alone is on 15,222 real rows.
- `TestResearchInstitution.test_real_names_are_kept_exactly_as_written` - An earlier version recased names and turned UNH into 'Unh' and
- `TestUEI.test_a_company_that_never_had_a_uei_stays_blank` - a company that never had a uei stays blank
- `TestUEI.test_a_name_shared_by_two_companies_lends_to_neither` - ADELPHI TECHNOLOGY exists in Kentucky AND in California, with
- `TestUEI.test_borrowing_is_by_name_not_by_accident` - A different company must not pick up someone else's UEI.
- `TestUEI.test_lowercase_uei_is_uppercased` - The real file has TA8TQ6JDRQN5 and a lowercase variant of it.
- `TestUEI.test_old_award_borrows_uei_from_the_same_company` - UEI replaced DUNS in 2022, so older awards have none. Without
- `TestValueCleaning.test_address_lines_are_joined` - address lines are joined
- `TestValueCleaning.test_award_amount_becomes_a_number` - award amount becomes a number
- `TestValueCleaning.test_award_year_is_a_whole_number_in_the_file` - Written as 2025, not 2025.0 - which is what a float column gives.
- `TestValueCleaning.test_bad_or_missing_end_date_becomes_blank` - bad or missing end date becomes blank
- `TestValueCleaning.test_blank_second_line_leaves_no_trailing_space` - blank second line leaves no trailing space
- `TestValueCleaning.test_end_date_becomes_a_date` - end date becomes a date
- `TestValueCleaning.test_junk_amount_becomes_blank` - junk amount becomes blank
- `TestValueCleaning.test_line_breaks_in_abstract_are_flattened` - line breaks in abstract are flattened
- `TestValueCleaning.test_zip_leading_zero_is_kept` - New England zips start with 0; read as a number they lose it.
- `TestValueCleaning.test_zip_plus_four_cut_to_five` - zip plus four cut to five
- `TestValueCleaning.test_zip_that_is_not_five_digits_becomes_blank` - zip that is not five digits becomes blank

</details>

<details><summary><b>Form D cleaning</b> - 29 tests (<code>tests/test_clean_formd.py</code>)</summary>

- `TestOneFundraiseFiledSeveralTimes.test_all_three_share_one_fundraise` - all three share one fundraise
- `TestOneFundraiseFiledSeveralTimes.test_new_money_adds_up_to_the_final_total` - new money adds up to the final total
- `TestOneFundraiseFiledSeveralTimes.test_numbered_in_order` - numbered in order
- `TestOneFundraiseFiledSeveralTimes.test_only_the_last_is_latest` - only the last is latest
- `TestOneFundraiseFiledSeveralTimes.test_raised_since_last_filing_is_the_difference` - raised since last filing is the difference
- `TestOneFundraiseFiledSeveralTimes.test_the_link_holds_across_quarter_folders` - An update and the filing it amends often sit in different quarters.
- `TestRaisedSinceLastFiling.test_a_downward_correction_is_zero_not_negative` - About 3% of real updates report a LOWER total - a correction,
- `TestRaisedSinceLastFiling.test_first_filing_counts_everything_so_far` - first filing counts everything so far
- `TestRaisedSinceLastFiling.test_genuine_zero_before_any_sale_keeps_the_next_amount` - Filed before selling anything ($0 is true), first sale came
- `TestRaisedSinceLastFiling.test_impossible_zero_after_sales_began_makes_the_next_amount_unknown` - ROM Technologies reported $0 in 2025 on a raise selling since
- `TestRaisedSinceLastFiling.test_update_of_a_filing_before_our_data_is_unknown` - The previous filing predates 2023, so there is nothing to subtract
- `TestSeparateFundraises.test_same_day_first_filings_are_separate_fundraises` - Agilix filed three unlinked D's on one day for raises begun in
- `TestSeparateFundraises.test_same_day_original_and_update_numbered_by_link_not_id` - A D and its D/A filed the same day, where the update's SEC ID
- `TestValues.test_cik_loses_leading_zeros` - cik loses leading zeros
- `TestValues.test_company_founded_year` - company founded year
- `TestValues.test_filing_date_parsed_from_sec_format` - filing date parsed from sec format
- `TestValues.test_first_sale_date_parsed_and_blank_kept_blank` - first sale date parsed and blank kept blank
- `TestValues.test_indefinite_target_is_kept_as_the_word` - indefinite target is kept as the word
- `TestValues.test_merger_flag` - Neumora's $474m filing is flagged - shares handed over in a
- `TestValues.test_security_types` - security types
- `TestValues.test_yet_to_occur_flag` - yet to occur flag
- `TestValues.test_zip_cleaning` - zip cleaning
- `TestWhichRowsAreKept.test_a_filing_in_two_quarter_folders_appears_once` - a filing in two quarter folders appears once
- `TestWhichRowsAreKept.test_blank_company_names_are_dropped` - blank company names are dropped
- `TestWhichRowsAreKept.test_exactly_the_expected_columns_in_order` - exactly the expected columns in order
- `TestWhichRowsAreKept.test_money_columns_read_target_total_then_new` - money columns read target total then new
- `TestWhichRowsAreKept.test_only_the_primary_issuer_gets_a_row` - A filing can list extra companies. Each would otherwise be
- `TestWhichRowsAreKept.test_people_are_never_read` - RELATEDPERSONS holds executives' names; it is never opened.
- `TestWhichRowsAreKept.test_pooled_investment_funds_are_removed` - 120,216 of 196,602 real filings are funds raising from their own

</details>

<details><summary><b>XBRL cleaning</b> - 23 tests (<code>tests/test_clean_xbrl.py</code>)</summary>

- `TestColumns.test_common_stock_ticker_preferred` - Alphabet has GOOGL, GOOG, GOOGN - GOOG, not a preferred share.
- `TestColumns.test_instant_row_has_end_but_no_start` - instant row has end but no start
- `TestColumns.test_period_type` - period type
- `TestColumns.test_zero_cash_kept` - Zero is a real balance, not a missing one.
- `TestFiles.test_duplicate_file_for_same_tag_and_period_counted_once` - duplicate file for same tag and period counted once
- `TestFiles.test_identified_by_contents_not_filename` - A renamed revenue file once silently dropped all revenue.
- `TestFiles.test_non_usd_frame_ignored` - non usd frame ignored
- `TestFiles.test_other_json_files_not_read` - company_tickers.json sits in the same folder.
- `TestFiles.test_unused_tag_ignored` - unused tag ignored
- `TestShape.test_columns_and_one_row_per_fact` - columns and one row per fact
- `TestShape.test_every_year_kept_not_just_latest` - every year kept not just latest
- `TestShape.test_no_frames_is_a_clear_error` - no frames is a clear error
- `TestTagPriority.test_cash_and_investments_are_separate_concepts` - cash and investments are separate concepts
- `TestTagPriority.test_cash_plain_before_restricted` - cash plain before restricted
- `TestTagPriority.test_company_own_total_kept_as_its_own_concept` - The reported total is a check on our sum, never a part of it.
- `TestTagPriority.test_fallback_tag_used_when_first_missing` - Organogenesis reports only under 'Revenues'.
- `TestTagPriority.test_first_tag_wins_when_company_reports_both` - Tags are alternatives for the same number: never summed.
- `TestTagPriority.test_less_common_investment_label_used_when_others_missing` - less common investment label used when others missing
- `TestTagPriority.test_priority_resolved_per_period` - A company that switched tags keeps both years.
- `TestTagPriority.test_rd_fallback_tag` - rd fallback tag
- `TestTagPriority.test_short_term_investment_tags_not_summed` - short term investment tags not summed
- `TestTagPriority.test_zero_on_every_tag_stays_zero` - Amylyx: $87m revenue in 2024, a real $0 in 2025.
- `TestTagPriority.test_zero_on_first_tag_falls_through_to_nonzero` - zero on first tag falls through to nonzero

</details>

<details><summary><b>XBRL fetch + combine</b> - 36 tests (<code>tests/test_xbrl_pipeline.py</code>)</summary>

- `TestCache.test_not_published_writes_nothing` - not published writes nothing
- `TestCache.test_refresh_always_fetches` - refresh always fetches
- `TestCache.test_saved_after_final_is_reused` - saved after final is reused
- `TestCache.test_saved_before_final_is_fetched_again` - A frame saved a few weeks after quarter-end is missing late filers.
- `TestMatch.test_formd_cik_when_no_ticker` - formd cik when no ticker
- `TestMatch.test_formd_cik_when_ticker_company_has_no_figures` - formd cik when ticker company has no figures
- `TestMatch.test_formd_cik_when_ticker_unknown_to_sec` - Curaleaf trades in Toronto - SEC's list has no such ticker.
- `TestMatch.test_nothing` - nothing
- `TestMatch.test_ticker_first` - ticker first
- `TestMatch.test_ticker_map_includes_every_share_class` - ticker map includes every share class
- `TestMatch.test_ticker_of` - ticker of
- `TestPeriods.test_annual_years_follow_the_calendar` - R&D and revenue: the last 3 years whose annual reports are filed, not fixed years.
- `TestPeriods.test_every_fetched_tag_is_read_by_clean` - A tag fetched but not listed in clean_xbrl would be downloaded and
- `TestPeriods.test_every_tag_read_by_clean_is_fetched` - every tag read by clean is fetched
- `TestPeriods.test_flow_tags_asked_by_year_stock_tags_by_quarter_end` - flow tags asked by year stock tags by quarter end
- `TestPeriods.test_last_four_quarter_ends_before_today` - last four quarter ends before today
- `TestPeriods.test_parse_quarter` - parse quarter
- `TestPeriods.test_quarter_ending_today_not_yet_included` - Nobody has filed for a quarter that ends today.
- `TestPeriods.test_stock_tags_are_all_balance_sheet_concepts` - stock tags are all balance sheet concepts
- `TestPeriods.test_wraps_over_new_year` - wraps over new year
- `TestRevenueFill.test_blank_filled_however_old` - blank filled however old
- `TestRevenueFill.test_blank_with_nothing_from_sec_stays_blank` - blank with nothing from sec stays blank
- `TestRevenueFill.test_capital_iq_figure_never_replaced` - capital iq figure never replaced
- `TestRevenueFill.test_capital_iq_zero_is_a_figure` - capital iq zero is a figure
- `TestRevenueFill.test_sec_zero_fills` - sec zero fills
- `TestSummary.test_cash_and_investments_from_the_same_day` - Never a June cash figure with a March investments figure.
- `TestSummary.test_company_total_alone` - company total alone
- `TestSummary.test_company_total_ignored_when_only_rounding` - Acumen: its $110.2m against our exact $110.197m.
- `TestSummary.test_company_total_smaller_is_ignored` - company total smaller is ignored
- `TestSummary.test_company_total_used_when_clearly_larger` - Aktis: $82.5m cash, but its own total of $517.3m.
- `TestSummary.test_company_with_no_balance_sheet` - company with no balance sheet
- `TestSummary.test_latest_balance_sheet_not_quarters_added` - latest balance sheet not quarters added
- `TestSummary.test_latest_year_for_rd_and_revenue` - latest year for rd and revenue
- `TestSummary.test_real_zero_revenue_is_the_latest` - Amylyx: $87m in 2024, a real $0 in 2025 - show 2025's $0.
- `TestSummary.test_total_added_before_rounding` - total added before rounding
- `TestSummary.test_total_is_cash_plus_investments` - Corbus, 30 June 2026.

</details>

<details><summary><b>ClinicalTrials.gov cleaning</b> - 23 tests (<code>tests/test_clean_clinicaltrials.py</code>)</summary>

- `TestFetch.test_failed_download_keeps_the_old_pages` - failed download keeps the old pages
- `TestFetch.test_no_person_fields_requested` - no person fields requested
- `TestFetch.test_pages_saved_and_readable_by_clean` - pages saved and readable by clean
- `TestFields.test_conditions_and_treatments` - conditions and treatments
- `TestFields.test_dates_and_start_year` - dates and start year
- `TestFields.test_no_person_named_in_output` - no person named in output
- `TestFields.test_no_sites` - no sites
- `TestFields.test_phase_labels` - phase labels
- `TestFields.test_sites_counted_and_connecticut_listed` - sites counted and connecticut listed
- `TestPartners.test_individual_doctor_as_sponsor_not_kept` - ClinicalTrials.gov files a sponsor-investigator as OTHER, like a
- `TestPartners.test_no_partner_is_blank` - no partner is blank
- `TestPartners.test_universities_and_hospitals_are_partners_nih_is_not` - universities and hospitals are partners nih is not
- `TestPartners.test_unnamed_connecticut_site` - unnamed connecticut site
- `TestRows.test_columns_and_one_row` - columns and one row
- `TestRows.test_company_as_collaborator_on_university_trial` - The tie we most want: a university trial a company helps fund.
- `TestRows.test_duplicate_trial_across_pages_counted_once` - duplicate trial across pages counted once
- `TestRows.test_no_pages_is_a_clear_error` - no pages is a clear error
- `TestRows.test_one_row_per_company_on_the_trial` - one row per company on the trial
- `TestRows.test_plain_json_pages_also_read` - plain json pages also read
- `TestRows.test_trial_without_a_company_dropped` - trial without a company dropped
- `TestStatus.test_ended_statuses` - ended statuses
- `TestStatus.test_expanded_access_is_not_a_trial` - expanded access is not a trial
- `TestStatus.test_running_statuses` - running statuses

</details>

<details><summary><b>ClinicalTrials.gov combine</b> - 12 tests (<code>tests/test_ctgov_combine.py</code>)</summary>

- `TestMatch.test_bracketed_text_and_country_ignored` - bracketed text and country ignored
- `TestMatch.test_missing_legal_form_stays_unconfirmed` - No website or address in trial records - nothing can confirm it.
- `TestMatch.test_same_name_matches` - same name matches
- `TestRanked.test_exclude_and_empty` - exclude and empty
- `TestRanked.test_most_frequent_first_and_capped` - most frequent first and capped
- `TestSummary.test_active_count_and_highest_active_phase` - active count and highest active phase
- `TestSummary.test_current_and_past_university` - current and past university
- `TestSummary.test_different_legal_forms_stay_separate` - different legal forms stay separate
- `TestSummary.test_no_running_trial` - no running trial
- `TestSummary.test_spellings_of_the_same_name_are_one_company` - spellings of the same name are one company
- `TestSummary.test_treatment_types_readable_and_other_left_out` - treatment types readable and other left out
- `TestSummary.test_withdrawn_trials_left_out_entirely` - withdrawn trials left out entirely

</details>

<details><summary><b>OpenAlex ties fetch</b> - 12 tests (<code>tests/test_fetch_openalex_ties.py</code>)</summary>

- `TestGroupBy.test_follows_the_cursor_and_keeps_every_group` - follows the cursor and keeps every group
- `TestGroupBy.test_out_of_budget_is_raised` - out of budget is raised
- `TestGroupBy.test_short_id` - short id
- `TestQuestions.test_funded_and_coauthored_filters` - funded and coauthored filters
- `TestQuestions.test_only_the_roles_the_company_has` - only the roles the company has
- `TestRefresh.test_a_cut_off_answer_is_asked_again` - a cut off answer is asked again
- `TestRefresh.test_a_new_year_re_asks_the_questions_that_changed` - a new year re asks the questions that changed
- `TestRefresh.test_new_answers_say_when_they_were_fetched` - new answers say when they were fetched
- `TestRefresh.test_older_than` - older than
- `TestRefresh.test_older_than_must_not_be_negative` - older than must not be negative
- `TestRefresh.test_refresh_resumes_after_running_out_and_keeps_old_answers` - refresh resumes after running out and keeps old answers
- `TestRefresh.test_saved_answers_are_reused` - saved answers are reused

</details>

<details><summary><b>OpenAlex cleaning</b> - 5 tests (<code>tests/test_clean_openalex.py</code>)</summary>

- `TestClean.test_by_year_empty` - by year empty
- `TestClean.test_company_row_years_and_topics` - company row years and topics
- `TestClean.test_past_and_recent_added_per_university` - past and recent added per university
- `TestClean.test_roles_kept_apart` - roles kept apart
- `TestClean.test_universities_and_hospitals_only` - universities and hospitals only

</details>

<details><summary><b>OpenAlex combine</b> - 5 tests (<code>tests/test_openalex_combine.py</code>)</summary>

- `TestOpenAlex.test_add_years` - add years
- `TestOpenAlex.test_country_tag_ignored_but_legal_form_needs_the_website` - country tag ignored but legal form needs the website
- `TestOpenAlex.test_funder_and_institution_records_of_one_company_merged` - 'Acorda Therapeutics' (funder) and 'Acorda Therapeutics (United States)'
- `TestOpenAlex.test_indicators` - indicators
- `TestOpenAlex.test_website_only_match` - website only match

</details>

<details><summary><b>SBIR no-UEI grouping</b> - 3 tests (<code>tests/test_sbir_grouping.py</code>)</summary>

- `TestNoUEIGrouping.test_different_legal_forms_are_two_companies` - different legal forms are two companies
- `TestNoUEIGrouping.test_same_name_spelt_differently_is_one_company` - same name spelt differently is one company
- `TestNoUEIGrouping.test_uei_still_groups_whatever_the_name` - uei still groups whatever the name

</details>

<details><summary><b>Capital IQ export layout</b> - 8 tests (<code>tests/test_capitaliq_layout.py</code>)</summary>

- `TestFoundByName.test_any_order` - any order
- `TestFoundByName.test_ltm_revenue_preferred` - ltm revenue preferred
- `TestFoundByName.test_missing_column_still_reported` - missing column still reported
- `TestFoundByName.test_settings_uses_the_export_header` - settings uses the export header
- `TestFoundByName.test_shifted_columns_are_found` - shifted columns are found
- `TestLayout.test_empty_revenue_is_flagged` - empty revenue is flagged
- `TestLayout.test_good_export` - good export
- `TestLayout.test_rescreened_export` - rescreened export

</details>

<details><summary><b>Company profiles (AI)</b> - 5 tests (<code>tests/test_company_profile.py</code>)</summary>

- `TestBuild.test_cached_second_time` - cached second time
- `TestEnrichWritesProfiles.test_profile_column_and_its_embedding` - profile column and its embedding
- `TestSourceText.test_only_with_extra_sources` - only with extra sources
- `TestSourceText.test_prompt_forbids_names_and_invention` - prompt forbids names and invention
- `TestSourceText.test_starts_from_capital_iq_and_caps_abstracts` - starts from capital iq and caps abstracts

</details>

<details><summary><b>Faculty registration form</b> - 7 tests (<code>tests/test_faculty_registration.py</code>)</summary>

- `TestReader.test_profile_is_labelled` - profile is labelled
- `TestReader.test_rows_numbered_like_a_spreadsheet_and_no_email` - rows numbered like a spreadsheet and no email
- `TestRunByRow.test_faculty_by_name_finds_the_registration` - faculty by name finds the registration
- `TestRunByRow.test_row_run_two_tabs_with_justification` - row run two tabs with justification
- `TestRunByRow.test_unknown_row_errors_cleanly` - unknown row errors cleanly
- `TestSectorMatch.test_capital_iq_wording` - capital iq wording
- `TestSectorMatch.test_other_sectors_do_not_match` - other sectors do not match

</details>

<details><summary><b>Faculty publications</b> - 19 tests (<code>tests/test_publications.py</code>)</summary>

- `TestAccentedNames.test_faculty_flag_without_the_accent` - faculty flag without the accent
- `TestAccentedNames.test_name_key` - name key
- `TestAccentedNames.test_publications_found_without_the_accent` - publications found without the accent
- `TestInARun.test_no_publications` - no publications
- `TestInARun.test_publications_reach_the_profile_and_run_info` - publications reach the profile and run info
- `TestMdNames.test_md_first_name` - md first name
- `TestMiddleNames.test_faculty_flag_with_extra_names_and_ambiguity` - faculty flag with extra names and ambiguity
- `TestMiddleNames.test_publications_with_a_middle_name` - publications with a middle name
- `TestMiddleNames.test_same_person` - same person
- `TestReading.test_errata_duplicates_and_other_people` - errata duplicates and other people
- `TestReading.test_find_across_files_and_missing_folder` - find across files and missing folder
- `TestReading.test_profile_block` - profile block
- `TestSpecialLetters.test_notes_entry_found` - notes entry found
- `TestSpecialLetters.test_spelled_out` - spelled out
- `TestSpecialLetters.test_still_apart` - still apart
- `TestWeightedSearch.test_best_weighted_match` - best weighted match
- `TestWeights.test_age` - age
- `TestWeights.test_config_overrides` - config overrides
- `TestWeights.test_type` - type

</details>

<details><summary><b>Grounding (no hallucination)</b> - 5 tests (<code>tests/test_grounding.py</code>)</summary>

- `TestCheck.test_grounded_text_passes` - grounded text passes
- `TestCheck.test_invented_figures_and_universities_caught` - invented figures and universities caught
- `TestPromptsForbidOutsideKnowledge.test_every_prompt` - every prompt
- `TestWriteJustification.test_rewrite_once_then_accept` - rewrite once then accept
- `TestWriteJustification.test_still_inventing_gives_none` - still inventing gives none

</details>

<details><summary><b>Alignment votes</b> - 5 tests (<code>tests/test_alignment_votes.py</code>)</summary>

- `TestCombineVotes.test_even_count_takes_lower_middle` - even count takes lower middle
- `TestCombineVotes.test_middle_score_outvotes_an_odd_one` - middle score outvotes an odd one
- `TestCombineVotes.test_na` - na
- `TestVotesInARun.test_first_ask_reuses_the_old_single_score` - Going from 1 ask to 3 pays only for the 2 new asks per company.
- `TestVotesInARun.test_three_asks_and_votes_column` - three asks and votes column

</details>

<details><summary><b>Verdicts in justifications</b> - 7 tests (<code>tests/test_verdicts.py</code>)</summary>

- `TestEveryTabRow.test_all_tabs` - all tabs
- `TestWithVerdict.test_bands` - bands
- `TestWithVerdict.test_missing_label_is_added` - missing label is added
- `TestWithVerdict.test_na_score` - na score
- `TestWithVerdict.test_plain_justification` - plain justification
- `TestWithVerdict.test_right_label_kept_once` - right label kept once
- `TestWithVerdict.test_wrong_label_replaced` - wrong label replaced

</details>

<details><summary><b>Review fixes</b> - 20 tests (<code>tests/test_match_fixes.py</code>)</summary>

- `TestOrganisation.test_a_dental_supply_distributor_is_a_company` - a dental supply distributor is a company
- `TestOrganisation.test_animal_hospital_is_a_clinic` - animal hospital is a clinic
- `TestOrganisation.test_makers_are_companies_whatever_the_wording` - makers are companies whatever the wording
- `TestOrganisation.test_parent` - parent
- `TestOrganisation.test_real_capital_iq_wording` - real capital iq wording
- `TestPipeline.test_left_out_status_and_labels` - left out status and labels
- `TestPipeline.test_weak_matches_never_fill_a_tab` - weak matches never fill a tab
- `TestPrefilterQueries.test_keywords_and_interests_searched` - keywords and interests searched
- `TestPrefilterQueries.test_profile_keeps_all_its_places_and_searches_add` - profile keeps all its places and searches add
- `TestRdSanity.test_normal_rd_kept` - normal rd kept
- `TestRdSanity.test_small_company_never_checked` - small company never checked
- `TestRdSanity.test_tiny_rd_for_a_giant_is_ignored` - tiny rd for a giant is ignored
- `TestReviewFixes.test_alignment_prompt_ranks_methods_over_condition` - alignment prompt ranks methods over condition
- `TestReviewFixes.test_mid_large_floor_in_a_run` - Every company listed in Mid / Large scored at least 4; Small has no floor.
- `TestReviewFixes.test_tier_minimums` - tier minimums
- `TestReviewFixes.test_verdict` - verdict
- `TestRunPass.test_na_partnership_is_neutral_and_min_alignment` - na partnership is neutral and min alignment
- `TestSampleRun.test_sample_alone_adds_the_sample_pass` - sample alone adds the sample pass
- `TestSampleRun.test_which_options_give_a_second_pass` - which options give a second pass
- `TestTrackRecord.test_text` - text

</details>

<details><summary><b>QA fixes</b> - 23 tests (<code>tests/test_qa_fixes.py</code>)</summary>

- `TestAcademicPartners.test_companies_taken_out` - companies taken out
- `TestAcademicPartners.test_prepare_companies` - prepare companies
- `TestAlignmentPrompt.test_floor_of_four` - floor of four
- `TestAlignmentPrompt.test_no_link_is_one_or_two` - no link is one or two
- `TestCareProvidersFromRun4.test_doing_business_as_medical_center` - doing business as medical center
- `TestCareProvidersFromRun4.test_psychotherapy_services` - psychotherapy services
- `TestCareProvidersFromRun4.test_software_company_stays_company` - software company stays company
- `TestGroups.test_build_groups` - build groups
- `TestGroups.test_dedupe_across_tiers_keeps_better_alignment` - dedupe across tiers keeps better alignment
- `TestGroups.test_group_key` - group key
- `TestGroups.test_pick_listed` - pick listed
- `TestGroups.test_run_pass_lists_a_group_once` - run pass lists a group once
- `TestPrefilterSeats.test_no_description_no_seat` - no description no seat
- `TestStubDescriptions.test_code_like_stubs` - code like stubs
- `TestStubDescriptions.test_real_short_descriptions_kept` - real short descriptions kept
- `TestStubDescriptions.test_stub_is_no_text` - stub is no text
- `TestTabOrderSwitch.test_bad_value_stops_with_a_message` - bad value stops with a message
- `TestTabOrderSwitch.test_default_is_overall` - default is overall
- `TestTabOrderSwitch.test_run_info_says_which` - run info says which
- `TestTabOrderSwitch.test_verdict_first` - verdict first
- `TestVerdictFirstOrder.test_strong_before_weak_whatever_the_overall` - strong before weak whatever the overall
- `TestVeterinary.test_animal_health_maker_is_a_company` - animal health maker is a company
- `TestVeterinary.test_vet_care_settings_are_clinics` - vet care settings are clinics

</details>

<details><summary><b>Batch QA fixes (voice, parents, website, vet)</b> - 16 tests (<code>tests/test_batch_fixes.py</code>)</summary>

- `TestFirstPerson.test_both_problems_named` - both problems named
- `TestFirstPerson.test_found` - found
- `TestFirstPerson.test_not_first_person` - not first person
- `TestFirstPerson.test_prompt_says_so` - prompt says so
- `TestFirstPerson.test_rewritten_once` - rewritten once
- `TestFirstPerson.test_still_first_person_gives_plain` - still first person gives plain
- `TestNoWebsite.test_has_website` - has website
- `TestNoWebsite.test_no_note_with_website` - no note with website
- `TestNoWebsite.test_note_added_once` - note added once
- `TestNoWebsite.test_plain_justification_gets_it_too` - plain justification gets it too
- `TestParentNames.test_capsugel_joins_lonza` - capsugel joins lonza
- `TestParentNames.test_same_parent` - same parent
- `TestParentNames.test_still_apart` - still apart
- `TestSameNameRecords.test_kept_apart_and_repeat_dropped` - kept apart and repeat dropped
- `TestVetProducts.test_care_settings_still_clinics` - care settings still clinics
- `TestVetProducts.test_sellers_are_companies` - sellers are companies

</details>

<details><summary><b>Faculty notes (leads, distance, extra text)</b> - 13 tests (<code>tests/test_faculty_notes.py</code>)</summary>

- `TestEndToEnd.test_entry_applies` - entry applies
- `TestEndToEnd.test_lead_from_other_list` - lead from other list
- `TestEndToEnd.test_lead_not_found_is_reported` - lead not found is reported
- `TestEndToEnd.test_like_lead_search` - like lead search
- `TestEndToEnd.test_no_entry_means_no_change` - no entry means no change
- `TestUnits.test_bad_field_is_an_error` - bad field is an error
- `TestUnits.test_ignore_publications` - ignore publications
- `TestUnits.test_lead_by_parent_when_no_name_matches` - lead by parent when no name matches
- `TestUnits.test_lead_matching_and_group` - lead matching and group
- `TestUnits.test_leads_forms` - leads forms
- `TestUnits.test_missing_file_is_empty` - missing file is empty
- `TestUnits.test_name_matching` - name matching
- `TestUnits.test_plateau` - plateau

</details>

<details><summary><b>Shortlist: companies vs clinics</b> - 4 tests (<code>tests/test_shortlist.py</code>)</summary>

- `TestClinicFloor.test_weak_clinic_not_listed` - weak clinic not listed
- `TestShortlist.test_clinics_do_not_take_company_places` - clinics do not take company places
- `TestShortlist.test_fewer_than_places` - fewer than places
- `TestShortlist.test_keyword_places_split_too` - keyword places split too

</details>

<details><summary><b>Download contact (CONTACT_EMAIL)</b> - 4 tests (<code>tests/test_contact.py</code>)</summary>

- `TestContact.test_no_address_in_the_code` - no address in the code
- `TestContact.test_read_from_environment` - read from environment
- `TestContact.test_sec_stops_without_contact` - sec stops without contact
- `TestContact.test_user_agent` - user agent

</details>

<details><summary><b>Hidden columns in match workbooks</b> - 5 tests (<code>tests/test_hidden_columns.py</code>)</summary>

- `TestHiddenColumns.test_config_choices` - config choices
- `TestHiddenColumns.test_config_reading` - config reading
- `TestHiddenColumns.test_default_is_d_and_f_to_w` - default is d and f to w
- `TestHiddenColumns.test_tabs_hidden_data_kept` - tabs hidden data kept
- `TestRealRun.test_match_output` - match output

</details>

<details><summary><b>Automatic output QA (match + enrich)</b> - 7 tests (<code>tests/test_output_check.py</code>)</summary>

- `TestEnrichQA.test_each_mistake_is_caught` - each mistake is caught
- `TestEnrichQA.test_real_run_passes_and_is_reported` - real run passes and is reported
- `TestMatchQA.test_company_on_two_tabs` - company on two tabs
- `TestMatchQA.test_each_mistake_is_caught` - each mistake is caught
- `TestMatchQA.test_mid_large_floor` - mid large floor
- `TestMatchQA.test_real_run_passes_and_is_reported` - real run passes and is reported
- `TestMatchQA.test_too_many_rows` - too many rows

</details>

<details><summary><b>Shared companies app (overlap)</b> - 14 tests (<code>tests/test_overlap.py</code>)</summary>

- `TestApp.test_page` - page
- `TestBasics.test_company_key` - company key
- `TestBasics.test_list_of` - list of
- `TestBasics.test_verdict_bands` - verdict bands
- `TestNotAWorkbook.test_bad_files` - bad files
- `TestRealOutput.test_match_faculty_output` - match faculty output
- `TestShared.test_excel` - excel
- `TestShared.test_faculty_in_order_of_overall_score` - Within a company, highest overall score first - not by verdict:
- `TestShared.test_filters` - filters
- `TestShared.test_newest_run_kept` - newest run kept
- `TestShared.test_once_per_faculty_with_where` - once per faculty with where
- `TestShared.test_read` - read
- `TestShared.test_shared_list` - shared list
- `TestShared.test_verdict_from_score_not_text` - verdict from score not text

</details>

<details><summary><b>Shared companies app QA (cross-check, page)</b> - 33 tests (<code>tests/test_overlap_qa.py</code>)</summary>

- `TestCounting.test_excel_round_trip` - excel round trip
- `TestCounting.test_faculty_names_kept_exactly` - faculty names kept exactly
- `TestCounting.test_lead_only_with_no_score` - lead only with no score
- `TestCounting.test_min_faculty_bounds` - min faculty bounds
- `TestCounting.test_newest_run_per_faculty` - newest run per faculty
- `TestCounting.test_one_faculty_never_shares_with_itself` - one faculty never shares with itself
- `TestCounting.test_ticker_spelling_differs_between_faculty` - ticker spelling differs between faculty
- `TestCounting.test_tier_tab_wins_over_leads` - tier tab wins over leads
- `TestCrossCheck.test_random_cases` - random cases
- `TestPage.test_bad_and_lock_files` - bad and lock files
- `TestPage.test_company_detail` - company detail
- `TestPage.test_dollar_amounts_not_read_as_a_formula` - '$185m cash ...; $395m R&D' once showed as a maths formula on the
- `TestPage.test_empty_folder` - empty folder
- `TestPage.test_fewer_than_two_faculty` - fewer than two faculty
- `TestPage.test_filters` - filters
- `TestPage.test_nothing_matches_filters` - nothing matches filters
- `TestPage.test_older_run_set_aside` - older run set aside
- `TestPage.test_older_streamlit_table_width` - Streamlit before width="stretch" (Anaconda's) raises TypeError on
- `TestPage.test_table_and_metrics` - table and metrics
- `TestPageGate.test_qa_passed_shown_with_table` - qa passed shown with table
- `TestPageGate.test_wrong_result_is_not_shown` - wrong result is not shown
- `TestQAGate.test_every_wrong_result_is_caught` - every wrong result is caught
- `TestQAGate.test_older_run_used_is_caught` - older run used is caught
- `TestQAGate.test_passes_on_random_right_results` - passes on random right results
- `TestReading.test_blank_rows_and_header_only_sheets` - blank rows and header only sheets
- `TestReading.test_columns_in_any_order_and_missing_optional` - columns in any order and missing optional
- `TestReading.test_faculty_from_file_name_when_missing` - faculty from file name when missing
- `TestReading.test_names_not_merged` - names not merged
- `TestReading.test_not_match_workbooks` - not match workbooks
- `TestReading.test_other_sheets_ignored` - other sheets ignored
- `TestReading.test_relabel` - relabel
- `TestReading.test_run_date_string_or_datetime_or_missing` - run date string or datetime or missing
- `TestReading.test_sheet_names` - sheet names

</details>

<details><summary><b>End-to-end pipeline</b> - 28 tests (<code>tests/test_pipeline.py</code>)</summary>

- `TestAllCompaniesRanking.test_every_scored_company_ranked_within_its_tier` - every scored company ranked within its tier
- `TestCaching.test_changed_description_re_embeds` - Cache is keyed by text hash, so edited descriptions refresh.
- `TestCaching.test_re_running_enrich_uses_cache_and_makes_no_new_calls` - re running enrich uses cache and makes no new calls
- `TestCaching.test_secondary_scores_reused_across_faculty` - Partnership/funding answers don't depend on the professor, so the
- `TestEnrichedCarriesTheFundingScore.test_funding_score_and_reason_are_written` - funding score and reason are written
- `TestEnrichedCarriesTheFundingScore.test_the_reason_names_the_evidence` - A bare 0.42 with nothing behind it is less useful than the LLM
- `TestFullFlagAndProviders.test_full_is_opt_in` - full is opt in
- `TestFullFlagAndProviders.test_hospitals_and_clinics_on_their_own_sheet` - hospitals and clinics on their own sheet
- `TestFullRun.test_all_companies_sheet_covers_every_company` - all companies sheet covers every company
- `TestFullRun.test_enrich_then_match_produces_output` - enrich then match produces output
- `TestFullRun.test_flag_flips_to_Y` - flag flips to Y
- `TestFullRun.test_relevant_companies_outrank_irrelevant_ones` - Sanity check on the whole scoring chain: a catalysis company
- `TestPrefilterActivation.test_no_full_pass_only_scores_candidates` - no full pass only scores candidates
- `TestPrefilterActivation.test_prefilter_active_when_cutoff_is_small` - prefilter active when cutoff is small
- `TestPrefilterActivation.test_prefilter_inactive_when_fewer_companies_than_cutoff` - prefilter inactive when fewer companies than cutoff
- `TestPrefilterActivation.test_prefilter_keeps_the_relevant_companies` - prefilter keeps the relevant companies
- `TestResumeAndSelection.test_dry_run_spends_no_api_calls` - dry run spends no api calls
- `TestResumeAndSelection.test_faculty_flag_overrides_and_reruns` - faculty flag overrides and reruns
- `TestResumeAndSelection.test_multiple_faculty_each_get_a_file` - multiple faculty each get a file
- `TestResumeAndSelection.test_second_run_skips_completed_faculty` - second run skips completed faculty
- `TestResumeAndSelection.test_unknown_faculty_name_errors_cleanly` - unknown faculty name errors cleanly
- `TestRobustness.test_company_with_no_geocode_still_scored` - A failed geocode must not remove a company from the run;
- `TestRobustness.test_empty_faculty_list_exits_cleanly` - empty faculty list exits cleanly
- `TestRobustness.test_match_without_enrichment_fails_clearly` - match without enrichment fails clearly
- `TestRobustness.test_na_and_malformed_ai_responses_do_not_crash` - 'Unknown Holdings' returns NA; 'Broken Data Corp' returns junk.
- `TestSizeTierRule.test_rule` - rule
- `TestSizeTiers.test_each_tier_ranked_in_its_own_tab` - each tier ranked in its own tab
- `TestSizeTiers.test_thresholds_come_from_config` - thresholds come from config

</details>

<details><summary><b>Windows (paths, run_enrich.ps1)</b> - 5 tests (<code>tests/test_windows.py</code>)</summary>

- `TestWindows.test_no_mac_only_paths_in_the_code` - No script uses /tmp or /dev/null (docstrings and comments aside).
- `TestWindows.test_openalex_test_option_uses_the_system_temp_folder` - fetch_openalex_ties.py --test once wrote to /tmp, which does not exist on Windows.
- `TestWindows.test_powershell_script_is_plain_ascii` - Windows PowerShell 5.1 reads a script without a BOM in the old
- `TestWindows.test_powershell_script_runs_what_run_enrich_sh_runs` - Combine, then enrich with the options passed on; logs as on the
- `TestWindows.test_the_check_finds_a_mac_only_path` - The check above catches the old fetch_openalex_ties.py line.

</details>

<details><summary><b>Docs in step with the tests</b> - 3 tests (<code>tests/test_docs.py</code>)</summary>

- `TestDocsMatchTests.test_appendix_is_current` - appendix is current
- `TestDocsMatchTests.test_section9_table` - section9 table
- `TestDocsMatchTests.test_totals_stated` - totals stated

</details>
