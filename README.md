# BridgeAI — Faculty ↔ Company Matching

BridgeAI matches UConn faculty to companies that are good candidates for a
research partnership. For one faculty member it reads their research profile
(registration form, scholarly publications and optional notes), compares it
with a Capital IQ company list enriched from public data, and writes one
Excel workbook with ranked, explained partner lists:

- **Small** companies (under $100m revenue, or revenue unknown) — top 50
- **Mid** companies ($100m – $1bn) — top 50
- **Large** companies ($1bn and above) — top 50
- **Hospitals & Clinics** — top 50 (any size)
- **Researcher's leads** — only when companies the faculty member named are found
- **All Companies** — every company, its scores and how far it got
- **Run Info** — exactly what was used for the run

Every listed company has a written justification that starts with a verdict
(Best / Better / Good fit, or Fit unclear).

How the matching and scoring work is described in
**[PRODUCT_SPEC.md](PRODUCT_SPEC.md)**; every output column is explained in
**[docs/DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md)**;
**[COMMANDS.md](COMMANDS.md)** is a shorter command cheat-sheet.

> The product is called **BridgeAI**. The project folder (`NexusAI`), the
> GitHub repository and the Python package folder (`nexus/`) keep their
> original names, so existing paths and commands keep working.

---

## Quick start — one faculty member, start to finish

Run everything from the project folder, in Terminal:

```bash
cd ~/Downloads/NexusAI
```

1. **Company list.** Export the Capital IQ screen (see *The Capital IQ
   export* below), save it as a real `.xlsx` and put it at
   `data/input/companies_raw.xlsx`.
2. **Faculty files.**
   - Registration form export at
     `data/input/BDIFR Faculty Registration From-documents.csv` (exact name).
   - Their scholarly-contributions CSV (optional) in `data/input/publications/`.
   - Anything extra they told you (optional) in `data/input/faculty_notes.yaml`.
3. **Check the export:**
   ```bash
   python check_export.py
   ```
4. **OpenAlex research ties** for the companies in the export (needs
   `OPENALEX_API_KEY` in `.env`; already-fetched companies are skipped):
   ```bash
   python fetch_openalex_ties.py
   python clean_openalex.py
   ```
5. **Enrich the companies** (builds the combined file first, then enriches;
   runs in the background and keeps the Mac awake):
   ```bash
   ./run_enrich.sh
   ```
6. **Match the faculty member**, keeping the Mac awake while it runs:
   ```bash
   caffeinate -i python match_faculty.py --faculty "First Last"
   ```
   or by their row on the registration form: `--row 42`.
7. The workbook is written to `data/output/<Name> Match <date_time>.xlsx`.

Re-running the same faculty member, or another one on the same company list,
needs only step 6 — and is fast, because the AI scores are cached (the
justifications are written fresh each run, so wording changes show up).

---

## One-time setup

```bash
python3 -m venv venv                 # Windows: py -m venv venv
source venv/bin/activate             # Windows: venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env                 # then paste your keys into .env
```

`.env` holds `OPENAI_API_KEY` (required for matching and enrichment),
`OPENALEX_API_KEY` (free, from <https://openalex.org/settings/api>; needed by
`fetch_openalex_ties.py`) and `CONTACT_EMAIL` (the contact address SEC
requires on downloads - `fetch_sec_xbrl.py` stops without it; also sent to
OpenAlex and ClinicalTrials.gov when set). It is git-ignored and never leaves
your machine.

Requires Python 3.10+. Any Python environment with `requirements.txt`
installed works (a venv, or conda's `base`); `./run_enrich.sh` finds
`venv/` or `.venv/` by itself.

**Mac and Windows.** The Python steps run on both. `./run_enrich.sh` and
`caffeinate` are Mac/Linux only: on Windows use `run_enrich.ps1` (see
*Enrichment* below), drop `caffeinate -i` from the match command, and keep the
PC awake for a long match run through its power settings. A new Windows PC,
step by step (Python, Git, venv, `.env` in Notepad, copying `data/`, power
settings): **[Setting up on Windows](#setting-up-on-windows)** below.

**Memory.** Embeddings are kept in SQLite (`data/cache/embeddings.db`,
about 1 GB). A match run reads only the companies in its list - on a
7,000-company list a run needs about 0.5 GB of memory, and the saved data
opens in under a second. (Until December 2026 they were in `embeddings.json`,
about 4 GB, read whole every run; it was copied into the database once and
is kept as a backup - see *The data/ folder*.)

Check the install — no API key or network needed:

```bash
python run_tests.py                  # 645 tests
```

---

## Setting up on Windows

BridgeAI runs on Windows (the whole test suite passes there). Everything is
typed in **PowerShell** - the Windows terminal, whose prompt starts with `PS`.
Mac-only commands such as `./run_enrich.sh`, `caffeinate`, `open -e`,
`source venv/bin/activate` and `cp` do not exist there; the Windows versions
are below.

### 1. Install Python and Git (once)

- **Python 3.13** from <https://www.python.org/downloads/windows/> (Windows
  installer, 64-bit). On the first screen tick **"Add python.exe to PATH"**.
  If you missed it, nothing breaks: use `py` instead of `python` to create the
  venv (step 3); inside the venv `python` works. The message *"Python was not
  found; run without arguments to install from the Microsoft Store"* means
  Python is not installed or not on PATH.
- **Git:** `winget install --id Git.Git -e --source winget`, then close and
  reopen PowerShell. (Without Git: on GitHub, **Code → Download ZIP**,
  extract it and rename `NexusAI-main` to `NexusAI` - but you cannot
  `git push` from that copy.)

### 2. Get the code

```powershell
cd $HOME\Downloads
git clone https://github.com/ipooja0920/NexusAI.git
cd NexusAI
```

`git clone` creates the `NexusAI` folder itself - do not create it first.

### 3. Python packages (once)

```powershell
py -m venv venv
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned    # once - lets "activate" run
venv\Scripts\activate
pip install -r requirements.txt
python run_tests.py                                    # should end: All ... tests passed
```

- Never copy the `venv` folder from the Mac; it does not work on Windows.
- If `activate` says *"running scripts is disabled on this system"*, run the
  `Set-ExecutionPolicy` line. If that is refused (IT policy), run
  `Set-ExecutionPolicy -Scope Process Bypass` in each new window instead.
- A notice that a new pip release is available is harmless.
- **In every new PowerShell window:** `cd $HOME\Downloads\NexusAI`, then
  `venv\Scripts\activate`. The prompt then starts with `(venv)`.

### 4. `.env` - your keys (Notepad)

`.env` is not on GitHub. Make it from the template and fill it in:

```powershell
Copy-Item .env.example .env
notepad .env
```

| Line in `.env` | What to put after the `=` | Needed by |
|---|---|---|
| `OPENAI_API_KEY=` | your OpenAI key | enrichment and matching |
| `CONTACT_EMAIL=` | your email address | `fetch_sec_xbrl.py` (SEC requires it) |
| `OPENALEX_API_KEY=` | your free key from <https://openalex.org/settings/api> | `fetch_openalex_ties.py` |
| `OPENAI_BASE_URL=` | `https://us.api.openai.com/v1` - **only** if OpenAI answers *"Attempted to access resource with incorrect regional hostname. Please make your request to us.api.openai.com"* (a key whose OpenAI project is tied to the US region) | enrichment and matching |

Rules:

- A line that starts with `#` is ignored. In the template, `OPENALEX_API_KEY`,
  `CONTACT_EMAIL` and `OPENAI_BASE_URL` start with `# ` - delete the `#`
  **and** the space after it.
- The value goes straight after the `=`: no quotes, no spaces.
- Save with **Ctrl+S** (the `*` in Notepad's title disappears). Windows 11
  Notepad can keep an edit in its tab without writing it to the file, so
  always check (this prints the key **names** only, never the keys):

  ```powershell
  python -c "from dotenv import dotenv_values; print(sorted(dotenv_values('.env')))"
  ```

- If an edit does not stick, set one key from PowerShell instead (paste the key
  when asked):

  ```powershell
  $k = Read-Host "Paste your OpenAlex key"
  (Get-Content .env) -replace '^#? ?OPENALEX_API_KEY=.*', "OPENALEX_API_KEY=$k" | Set-Content .env -Encoding ascii
  ```

- Never paste a key into a chat, email or Teams; if one was shared, make a new
  one and replace it here.

### 5. The `data` folder (copied by hand)

`data/` is never on GitHub (licensed Capital IQ data and faculty
information). Copy it from the Mac. Folder and file names must be exactly
these - for example `input` sits inside `data`, and the SEC folder is
`xbrl` (not `xblr`):

```
NexusAI\data\
├── companies_enriched.xlsx                      needed for matching
├── input\                                       needed (whole folder)
│   ├── BDIFR Faculty Registration From-documents.csv
│   ├── companies_raw.xlsx
│   ├── faculty_notes.yaml
│   └── publications\  (scholarly-contributions CSVs)
├── cache\
│   ├── embeddings.db                            needed for matching (most important)
│   ├── alignment_scores.json, company_scores.json        needed for matching
│   ├── geocode.json, company_profiles.json               needed to re-enrich
│   └── sbir_clean.csv, ctgov_clean.csv, formd_clean.csv,
│       xbrl_clean.csv, openalex_companies.csv            needed to re-enrich
├── sources\xbrl\company_tickers.json            needed to re-enrich
├── datasets\<list>\companies_enriched.xlsx      needed for faculty-notes leads
└── output\                                      past match workbooks (the app reads them)
```

Not needed: `cache\embeddings.json` (the old backup - if you do copy it, it
must be complete; an incomplete copy makes every run start copying it into
`embeddings.db` again), `review\`, and the other `sources\` folders (they can
be downloaded again). `sources\openalex\` only saves OpenAlex calls when the
ties for a list were fetched before.

**Moving it:** zip on the Mac, from the project folder:

```bash
zip -r ~/Downloads/bridgeai_data.zip data/companies_enriched.xlsx data/input data/cache/embeddings.db data/cache/alignment_scores.json data/cache/company_scores.json data/cache/geocode.json data/cache/company_profiles.json data/cache/sbir_clean.csv data/cache/ctgov_clean.csv data/cache/formd_clean.csv data/cache/xbrl_clean.csv data/cache/openalex_companies.csv data/sources/xbrl/company_tickers.json data/datasets data/output -x "*.DS_Store"
```

Upload the zip privately (your own OneDrive, or a Teams chat with yourself -
never a shared channel) and stay on the page until the upload has finished.
On Windows, download it and unzip it **with `tar`**, in the `NexusAI` folder.
File Explorer's own unzip fails on large zips with *"Access to the compressed
(zipped) folder is denied"*:

```powershell
Unblock-File $HOME\Downloads\bridgeai_data.zip
tar -xf $HOME\Downloads\bridgeai_data.zip -C .
```

If you unzip it somewhere else first, `Move-Item` the `data` folder into
`NexusAI` - a move on the same drive takes seconds; a copy takes long.
Teams/SharePoint adds a few KB to each Excel file it stores; the data inside
is unchanged (checked December 2026).

Check it:

```powershell
python check_export.py                       # ends with: OK - every column found ...
python match_faculty.py --row 19 --dry-run   # no AI calls, no cost
```

### 6. Keep the PC awake during long runs

- **Settings → System → Power → Screen, sleep, & hibernate timeouts →
  "Make my device sleep after" → Never** (plugged in), or once in PowerShell:
  `powercfg /change standby-timeout-ac 0`. It stays set. The screen turning
  off is fine; Hibernate stops a run just like Sleep.
- **Windows+L** (lock) does not stop a run. Signing out, restarting, shutting
  down, the power button (set to Sleep) or a Windows Update restart do - run
  the same command again; cached work is kept.
- `run_enrich.ps1` keeps the PC awake by itself while it runs.
- Close Excel files BridgeAI writes before a run: Windows does not let a
  program save a workbook that is open in Excel.
- **One run at a time.** Do not start a second enrichment (or match) in
  another window on the same data: the caches are saved whole, so the run that
  saves last drops the other's new answers, both write the same workbooks,
  and the AI calls for the same companies are paid twice. `run_enrich.ps1`
  does not block a second run the way `./run_enrich.sh` does on the Mac.

### 7. Mac commands and their Windows versions

| Mac (Terminal) | Windows (PowerShell) |
|---|---|
| `cd ~/Downloads/NexusAI` | `cd $HOME\Downloads\NexusAI` |
| `source venv/bin/activate` | `venv\Scripts\activate` |
| `cp .env.example .env` | `Copy-Item .env.example .env` |
| `open -e .env` | `notepad .env` |
| `./run_enrich.sh` | `powershell -ExecutionPolicy Bypass -File .\run_enrich.ps1`, or `python combine_companies.py` then `python enrich_companies.py` |
| `caffeinate -i python match_faculty.py --faculty "First Last"` | `python match_faculty.py --faculty "First Last"` (sleep set to Never) |
| `unzip file.zip` | `tar -xf file.zip -C .` |

**OpenAlex on a new PC:** run `python fetch_openalex.py` first - it makes
`data\sources\openalex\openalex_raw_*.json`, which `fetch_openalex_ties.py`
needs - then `python fetch_openalex_ties.py` and `python clean_openalex.py`.

**Saving output to a file** (`> log.txt`): run `setx PYTHONUTF8 1` once and
open a new window, so names with accents or Turkish letters do not stop the
run.

---

## Input files

| File | What it is | Notes |
|---|---|---|
| `data/input/companies_raw.xlsx` | Capital IQ screening export | Must be a real `.xlsx` (see below). Exact name. |
| `data/input/BDIFR Faculty Registration From-documents.csv` | BD-IFR faculty registration form export | **Exact name** — "From", not "Form". Research answers, name, school and department are used; email, submitter and ID columns are never read. |
| `data/input/publications/*.csv` | Scholarly-contributions exports, one or more | Matched to the faculty member by the `Name` column; only Name, Title, Type and Year are used. |
| `data/input/faculty_notes.yaml` | Optional per-faculty adjustments | See *Faculty notes* below. |
| `data/input/Faculty Database.xlsx` | Older faculty list with a `Flag` column | Run with no `--faculty` / `--row` to match everyone with `Flag = N`; `--faculty` also looks here if the name is not on the registration form. |

**Registration form downloads get renamed.** Google Sheets often saves it
as `BDIFR Faculty Registration From-documents - BDIFR Faculty Registration
From-documents.csv.csv`. Rename it to the exact name above and remove or
rename the older copy. If the file is missing, `match_faculty.py --faculty`
reports "not found" and lists only the Faculty Database names.

**Publications files** must sit in `data/input/publications/` — a CSV left
directly in `data/input/` is not read. The file name does not matter; the
`Name` column does. Names are matched ignoring accents, case and
punctuation (letters such as ı, ø, ł and ß spelled out: "Bıyıklı" =
"Biyikli"), and then by first + last name, so "Mary Amalaradjou" matches
"Mary Anne Roshni Amalaradjou" and "Md Uddin" matches "Md Elias Uddin".
Check the titles: these exports can contain another researcher's papers
under the same name (use `ignore_publications` in the faculty notes).

---

## The Capital IQ export

**Screen criteria** used so far:

- **Industry Classifications** — the faculty member's sector(s), e.g.
  *Pharmaceuticals, Biotechnology and Life Sciences*. Pick every industry
  their work touches; companies outside the screen can never be matched
  (an ocean-waves researcher needs more than *Software & Services*).
- **Geographic Locations** — *Northeast* and *Midatlantic*. Capital IQ does
  not put **Pennsylvania** in either: add it as its own location (search
  "Pennsylvania" in the location picker), or Philadelphia/Pittsburgh
  companies are missing.
- **Company Type** — Public Company, Private Company.
- **Company Status** — Operating, Operating Subsidiary (Reorganizing is
  also kept). Acquired, Out of Business and Liquidating companies are left
  out of every tab anyway.

**Columns (data items) to export** — any order; they are found by header
name on row 8:

| Required | Optional |
|---|---|
| Company Name, Industry Classifications, Company Type, Total Employees [Latest Annual], Total Revenue [LTM] ($USDmm, Historical rate), Offices, Business Description, Website, Company Status | Exchange:Ticker |

Other columns (Geographic Locations, Competitors, ...) are allowed and
ignored.

**Save as `.xlsx`.** Capital IQ downloads `.xls`; renaming it is not enough
(it fails with `BadZipFile`). Open it in Excel and *Save As → Excel Workbook
(.xlsx)*.

**Two exports for one list** (e.g. Northeast + Midatlantic, and Pennsylvania
separately) must be stitched into one sheet with one header row before
`check_export.py`. A company in both should appear once.

Then:

```bash
python check_export.py               # every needed column found and filled in?
```

---

## Running each step

### Enrichment — `./run_enrich.sh`

Runs `combine_companies.py` (Capital IQ + SBIR, Form D, SEC XBRL,
ClinicalTrials.gov, OpenAlex → `data/companies_combined.xlsx`) and then
`enrich_companies.py` (geocoding, distance, size and funding scores, AI
company profiles, embeddings → `data/companies_enriched.xlsx`). The job runs
in the background under `caffeinate`, so it carries on if you close Terminal
or the screen sleeps, and it shows progress live with a time estimate.

```bash
./run_enrich.sh              # start and watch
./run_enrich.sh --no-watch   # start and get the prompt back
./run_enrich.sh --watch      # watch a running job again
./run_enrich.sh --status     # one line: running or not, last progress
./run_enrich.sh --stop       # stop the job
```

- **Ctrl-C while watching stops only the watching** — the job keeps going.
  (The "Terminated: 15 tail -n 20 -f" line at the end is that watcher
  closing, not an error.)
- It refuses to start a second run while one is going.
- **Keep the lid open.** Closing it sleeps the Mac and pauses the job. With
  power and an external display, clamshell mode works.
- Re-running is cheap for companies already done: geocodes, AI profiles and
  embeddings are cached; only new or changed companies cost time.

Foreground alternatives (testing): `python combine_companies.py` then
`python enrich_companies.py` with `--skip-geocode`, `--skip-embeddings` or
`--skip-profiles`.

**On Windows**, from the project folder in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\run_enrich.ps1
powershell -ExecutionPolicy Bypass -File .\run_enrich.ps1 --skip-geocode   # options go to enrich_companies.py
```

It runs the same two steps, with the same logs (`logs\combine_last.log`,
`logs\enrich_<date_time>.log`), and keeps the PC from sleeping until the
enrichment ends. It runs in that window, not in the background: leave the
window open, keep the PC plugged in and the lid open (or set Power Options
to "Do nothing" when the lid is closed). Ctrl-C stops it. Close the Excel
files it writes first - Windows does not let a program save a workbook that
is open in Excel.

### Matching — `match_faculty.py`

```bash
caffeinate -i python match_faculty.py --faculty "Sharon Casavant"
caffeinate -i python match_faculty.py --row 19          # row on the registration form
python match_faculty.py --row 19 --dry-run              # what it would do, no API spend
python match_faculty.py --row 19 --sample 200           # small cost / speed test
caffeinate -i python match_faculty.py --row 19 --full   # AI-score EVERY small company (hours)
python match_faculty.py                                 # Faculty Database: everyone with Flag = N
```

- **`caffeinate -i`** keeps the Mac from idle-sleeping until the run ends
  (the lid must still stay open).
- **To stop a run, press Ctrl-C.** AI answers so far are cached; running the
  same command again resumes from there.
- **Do not press Ctrl-Z** — it *pauses* the run instead of stopping it. If
  you did, type `jobs` and then `kill %1` (the number `jobs` shows).
- Lines like `python(1234) MallocStackLogging: can't turn off malloc stack
  logging ...` are a harmless macOS message.
- The first run for a faculty member on a large list makes many AI calls
  (three per company scored), so it can take a while; named leads add more.
  If OpenAI reports rate-limit errors, lower `openai.concurrency` in
  `config.yaml`.

### Faculty notes — `data/input/faculty_notes.yaml` (optional)

Adjusts **one** faculty member's run. Anyone not listed runs exactly as
usual. Names are matched like `--faculty`. Every field is optional:

```yaml
"Sharon Casavant":
  extra_research: |
    A refined research description the faculty member sent.
  distance_full_score_miles: 400      # full distance score up to 400 miles
  leads:                              # companies they named
    - name: Jazz Pharmaceuticals
      note: What they told you about it (interest, grants, caveats).
    - GW Pharmaceuticals              # a name alone is fine
  ignore_publications:                # leave out titles containing these words
    - HIV stigma
```

- **extra_research** — added to the research profile, and also searched on
  its own when the shortlist is built (Found By "researcher's notes").
- **distance_full_score_miles** — companies up to this distance get the full
  distance score; beyond it the usual decline starts from there.
- **leads** — the companies *named* like each lead (or, if none is, those
  naming it as their parent) are always AI-scored, shown on a
  **Researcher's leads** sheet (first sheet), and not penalised for
  distance. The note is read by the AI with the company's profile. Companies
  the lead acquired are not treated as the lead. A lead missing from the
  export is taken from the lists under `faculty_notes: lead_sources:` in
  `config.yaml`. Each lead's description is also searched for similar
  companies ("like lead: …" in Found By) — with many leads this adds a lot of
  scoring time.
- **ignore_publications** — any title containing one of these words is left
  out.
- Run Info gets a **Faculty notes used** line. A misspelt field name stops
  the run with a message naming it.

### Keeping several company lists

Only one list is active at a time (`companies_raw.xlsx` → enriched). To keep
a list for later, copy its raw export (and, optionally, its
`companies_enriched.xlsx`) into a folder under `data/datasets/<name>/`. To
switch back, copy the raw export to `data/input/companies_raw.xlsx` and run
steps 3–5 of the quick start; cached work makes this much faster than the
first time. Make sure `companies_enriched.xlsx` is the right list before
matching — Run Info shows the number of companies used.

---

## Reading the output

- **Verdict** (start of each justification) — research fit only: Best
  (alignment 7–9), Better (5–6), Good (1–4), Fit unclear (no score).
  Workbooks made before 29 November 2026 say Strong / Moderate / Weak for the
  same bands.
- **Overall Score** — research fit (30%) plus distance (25%), partnership
  likelihood (15%), revenue (15%), funding available (10%) and employees
  (5%). Tabs are sorted by it, so a nearby, well-funded Good fit can rank
  above a distant Best fit (`funnel.tab_order: verdict_first` lists Best
  first instead).
- Mid and Large list only companies with alignment 4 or more; hospitals and
  clinics also need 4 or more. A company the AI could not score (NA) is never
  listed on a tab — it stays in All Companies.
- One company per corporate group is listed; the others show "Same group as
  … (listed)" in All Companies.
- A justification ending "Note: Capital IQ has no website for this company"
  flags a record that may be out of date — check it still operates.
- **All Companies → Stage / Found By** tell you how far each company got and
  which search brought it in.

- **Automatic QA.** Every match run ends with `[QA] <Name> match workbook:
  passed N/N checks` — or **FAILED** and the checks that failed. It re-reads
  the workbook it just wrote: at most 50 per tab, ranks, order, minimum
  research-fit scores (Mid/Large and hospitals/clinics 4), no unscored or
  excluded-status company listed, clinics only on their sheet, verdict =
  score, no "my work", the website note, scores in range, partnership and
  funding present, no company on two tabs, All Companies agrees, hidden
  columns, Run Info weights. The result is also in Run Info ("Output QA").
  Enrichment ends the same way (`[QA] enriched file`): every company's
  distance, employee, revenue, funding and academic scores re-computed from
  their inputs, same companies as the combined file. These check the real
  output; `python run_tests.py` (below) checks the code.
- **Hidden columns.** On the top-50 and Researcher's leads tabs only Rank,
  Company, Size, Justification and Company Profile show. Column D
  (Organisation Type) and F–W (Overall Score through Parent Company) are
  hidden, not removed. To see them, select the columns either side (e.g. C and X), right-click the column letters → **Unhide**; or select all (Cmd/Ctrl-A) → Format → Hide & Unhide → Unhide Columns. The list is
  `output.hidden_columns` in `config.yaml` (`[]` shows everything). All
  Companies and Run Info are never hidden.

Column-by-column definitions: [docs/DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md).

---

## Shared companies app — `python -m streamlit run app.py`

A browser screen that lists the companies matched by **two or more** faculty
members, from their match workbooks.

```bash
pip install -r requirements.txt     # once - adds Streamlit
python -m streamlit run app.py      # opens http://localhost:8501
```

`python -m streamlit` uses the Streamlit of the Python you activated (the
project's `venv`). A plain `streamlit run` can pick up another installation —
e.g. Anaconda's older one — which is what caused an earlier "'str' object
cannot be interpreted as an integer" error. Same command on Mac and Windows.

- **QA before results:** every time, the app checks its result against the
  workbooks, read a second time with separate code (`nexus/overlap_check.py`):
  the companies, the faculty for each, every verdict, Best-fit count, sort
  order, each detail row (where listed, verdict, scores, justification) and
  the Excel download. The table appears only under **"QA passed: 19/19
  checks"**; if any check fails it shows **"QA failed"** with what failed, and
  no result.
- **Workbooks:** upload them, or choose *Use the ones in data/output*. One
  workbook per faculty member is used — the newest run; older ones are set
  aside and listed.
- **What counts as a match:** a company listed for that faculty member on a
  Small / Mid / Large top-50 tab, the Hospitals & Clinics tab or the
  Researcher's leads sheet (All Companies is not used).
- **Result:** Company · Faculty count · Faculty ("Na Li, Sharon Casavant") ·
  each one's verdict · how many have it as a Best fit; most-shared first.
  For each company the faculty are in order of their overall score for it,
  highest first (in the table and in the detail). Pick a company to see, per
  faculty member, the verdict, where it is listed (e.g. "Mid #3"), the
  overall score and the justification. **Download
  Excel** (Shared companies, Details, Faculty) or **CSV**.
- **Filters** (left): faculty, shared by at least N, which verdicts and which
  lists count, company search.
- The verdict comes from the research-fit score, so workbooks made before the
  rename (Strong / Moderate / Weak) show Best / Better / Good too.
- Companies are matched by name, ignoring case, spacing and a trailing ticker
  such as "(NasdaqGS:JAZZ)". The same company written differently in two
  company lists counts as two.
- **Local only:** it runs at `localhost`, reads the files in memory and
  writes nothing; `.streamlit/config.toml` turns off Streamlit's usage
  statistics and hides its Deploy button (the workbooks hold licensed
  Capital IQ data). Stop it with **Ctrl-C** in Terminal.

---

## The `data/` folder

`data/` is git-ignored — licensed Capital IQ data, faculty files and
results never go to GitHub.

```
data/
├── input/                      files YOU provide (never written by the programs,
│                               except the Faculty Database Flag)
│   ├── companies_raw.xlsx
│   ├── BDIFR Faculty Registration From-documents.csv
│   ├── publications/            scholarly-contributions CSVs
│   ├── faculty_notes.yaml       optional
│   └── Faculty Database.xlsx    older faculty list (Flag column)
├── sources/                    downloaded public data (re-downloadable)
│   ├── formd/  sbir/  xbrl/  openalex/  ...
├── cache/                      computed by us (delete only to force a rebuild);
│   │                           about 1.6 GB, plus the 3.9 GB embeddings.json backup;
│   │                           copy it when moving computers
│   ├── embeddings.db                                embeddings (SQLite), read per company
│   ├── embeddings.json                              the old embeddings - backup only, no
│   │                                                longer used; delete it to free 3.9 GB
│   ├── geocode.json, company_profiles.json
│   ├── alignment_scores.json, company_scores.json   AI answers
│   ├── *_clean.csv, openalex_*.csv                  cleaned source data
│   └── funding_*.json, rd_xbrl.json                 older scripts (not used now)
├── datasets/                   saved company lists (also the lead sources)
├── review/                     sheets to check by eye (export_formd_raw.py, older scripts)
├── output/                     one workbook per faculty run
├── companies_combined.xlsx     Capital IQ + source facts  (combine_companies.py)
└── companies_enriched.xlsx     + scores and profiles      (enrich_companies.py)
```

| You manage | The programs manage |
|---|---|
| everything in `input/`, the downloads in `sources/formd/` and `sources/sbir/`, saved lists in `datasets/` | `cache/`, `review/`, `output/`, the combined and enriched workbooks |

If a workbook is open in Excel when a program writes it, you get a message
to close it and re-run; nothing is lost.

---

## Where to download each source

Everything in `data/sources/` is public data you fetch yourself. This section
is the record of *where from*, so a refresh a year from now doesn't start with
hunting for the right page.

### SEC Form D — private capital raises

**Download from:**
<https://www.sec.gov/data-research/sec-markets-data/form-d-data-sets>

Or navigate there from the top of <https://www.sec.gov>:

```
Data & Research  →  SEC & Markets Data  →  Form D Data Sets
```

(The URL mirrors that path, so if the menu is reorganised the address above
still tells you where it used to live.)

Form D is the notice a company files when it raises private capital without
registering with the SEC. It gives a dated dollar amount from the company's
own filing, and it covers exactly the young private companies Capital IQ
has no revenue for.

**SEC posts a new quarter every quarter**, so this page keeps growing — a
quarter you downloaded is final and never changes, but there is always a
newer one to add. Their stated rule: anything filed after 5:30pm Eastern on
the last business day of a quarter lands in the *next* quarterly posting. So
after a quarter closes, give it a few weeks before expecting the file.

To stay current you only ever download the quarters you don't already have;
you never re-download the old ones.

SEC ships this **one .zip per quarter**, so you pick your history at download
time — grab every quarter back as far as you want to go. Put each one in its
own folder:

```
data/sources/formd/
├── 2023Q1_d/          ← unzipped folder, or leave it as 2023q1.zip
├── 2023Q2_d/
└── ...                  both forms work; the folder names don't matter
```

The reader scans the folder for anything that looks like a quarter, so adding
one later is just dropping it in and re-running. Only three files inside each
quarter are used — `ISSUERS.tsv`, `OFFERING.tsv`, `FORMDSUBMISSION.tsv` — but
leaving the rest in place is harmless.

> Note: <https://www.sec.gov/data-research/final-data-quality-assurance-guidelines>
> is **not** this. That page is the SEC's 2002 information-quality policy —
> no datasets on it. Easy to land on by mistake when searching sec.gov.

### SBIR / STTR — federal R&D awards

**Download from:** <https://www.sbir.gov/awards>

Grant money is not a securities offering, so a company living on SBIR awards
files no Form D at all. That makes this the complement to Form D rather than
an overlap — same reason both are worth having.

Scroll past the search filters to this line on the page:

> "Download all SBIR.gov award data either with **award abstracts** (290MB)
> or without award abstracts (65MB)."

Click **award abstracts** — direct link:
<https://data.www.sbir.gov/mod_awarddatapublic/award_data.csv>

Save it as `data/sources/sbir/award_data.csv`.

The abstracts are why we take the larger file. They describe the actual
research each award funded, which for a tiny R&D company is far richer than
its one-line Capital IQ description. Without-abstracts
(<https://data.www.sbir.gov/mod_awarddatapublic_no_abstract/award_data_no_abstract.csv>,
65MB) carries the same dollar amounts and dates if you only want the funding
signal.

**Ignore the year filter on the website.** The page lets you filter by year,
agency, phase, program and state before downloading — but take the whole file
anyway. Unlike Form D, SBIR is a
single CSV covering every award since 1983, so history is free here. Filtering
at download time just means re-downloading when you change your mind.

There is also an Award API at <https://www.sbir.gov/api>. Don't use it: it was
under maintenance as of September 2026, it exposes fewer fields than the bulk
file, and 200k awards over the network is slower than one file you re-read for
free.

SBIR refreshes the file monthly.

### SEC XBRL — R&D, revenue and cash for public companies

**No manual download** — `fetch_sec_xbrl.py` pulls it from SEC's API, and
`clean_xbrl.py` turns it into `data/cache/xbrl_clean.csv`:

```bash
python fetch_sec_xbrl.py                    # last 3 filed years + the last 4 quarter-ends
python fetch_sec_xbrl.py --years 2024 2025
python fetch_sec_xbrl.py --quarters 2026Q1 2026Q2
python fetch_sec_xbrl.py --refresh          # ignore the cache and refetch
python clean_xbrl.py
```

The years move forward by themselves: R&D and revenue for the last 3 years
whose annual reports are filed (year end + 90 days, so 2023-2025 until
30 March 2027, then 2024-2026), cash for the last 4 quarter-ends. What counts
as *recent* money in the funding score follows the same date:
`combine.formd_recent_from`, `funding.oa_funded_from` and
`funding.recency.fresh_year` in `config.yaml` are `auto` (2025 in December
2026); write a year or date there instead to fix one.

It fetches R&D expense and revenue (money over a year) and cash and
short-term investments (money held at a quarter-end). Capital IQ says how big
a company is, not how much it spends on research or has in the bank; for a
partnership those are the more useful numbers. Revenue is read from several
XBRL tags, because companies split between the older "Revenues" tag and the
newer contract-revenue tags.

It downloads from two places:

| What | Where |
|---|---|
| One concept, one period, every filer | `https://data.sec.gov/api/xbrl/frames/us-gaap/<Tag>/USD/CY2024.json` |
| Ticker → CIK map | <https://www.sec.gov/files/company_tickers.json> |

SEC requires a `User-Agent` header naming a contact and returns a bare `403`
without one; the script builds it from `CONTACT_EMAIL` in `.env` and stops
with a message if that is not set. XBRL only reaches publicly listed companies — a private
company files none — so it improves what you know about companies you
already have rather than reaching new ones.

### OpenAlex — research and funding track record

No manual download — `fetch_openalex.py` pulls it from the API into
`data/sources/openalex/`, and `fetch_openalex_ties.py` asks, for each company
that could be one of yours, which universities it funded or co-wrote papers
with (counts only — no titles or author names). `clean_openalex.py` turns
that into `data/cache/openalex_companies.csv` and `openalex_ties.csv`.
`fetch_openalex_ties.py` **requires** an API key (about $1 of free calls a
day; if the day's allowance runs out it stops cleanly and the next run carries
on). `fetch_openalex.py` runs without one at $0.10 a day. Get a key free at
<https://openalex.org/settings/api> and add it to `.env` as
`OPENALEX_API_KEY=...`.

**Keeping OpenAlex up to date.** Saved data is reused, so a re-run asks only
what is missing - a company's OpenAlex data stays as it was when first
fetched. To bring it up to date:

```bash
python fetch_openalex.py --refresh                # company list and research topics
python fetch_openalex_ties.py --refresh           # every saved tie asked again
python fetch_openalex_ties.py --older-than 180    # or: only ties fetched over 180 days ago
python clean_openalex.py
./run_enrich.sh                                   # Windows: .\run_enrich.ps1
```

A saved tie is also asked again by itself when its question changes: in a new
year the "since 2024" and per-year questions cover one more year (about two
thirds of the questions; about $0.25 for a 7,000-company list). The old
answer stays until its new one has arrived, and a `--refresh` that runs out of
the day's allowance carries on with the next `--refresh` run. Companies whose
OpenAlex text changes get new AI profiles and embeddings at enrichment, and
their research-fit questions are asked again at the next match.

### Refreshing a source

```bash
python clean_sbir.py              # or clean_formd.py / clean_xbrl.py /
                                  # clean_clinicaltrials.py / clean_openalex.py
./run_enrich.sh                   # rebuilds the combined file, then enriches
```

ClinicalTrials.gov downloads itself (run from your own Terminal):

```bash
python fetch_clinicaltrials.py --test     # 3 trials, check it works
python fetch_clinicaltrials.py
python clean_clinicaltrials.py
```

Order does not matter: a clean file that does not exist yet leaves its
columns blank. (`enrich_funding.py`, `enrich_sbir.py` and `enrich_xbrl.py`
are the older path and no longer feed the enriched file — but keep them:
`clean_formd.py` reads Form D through `enrich_funding.py`.)

To check a Form D figure by eye:

```bash
python export_formd_raw.py --company Agilix   # → data/review/formd_raw.csv
python inspect_formd.py "Agilix"              # straight to the screen
```

---

## Configuration

Everything tunable is in `config.yaml`: paths, Capital IQ header row, hidden
output columns, AI
models and concurrency, alignment votes, shortlist sizes, size tiers, tab
size and order, minimum scores, score weights and component formulas,
funding and university-track-record settings, faculty-notes lead sources.
No code changes are needed to retune a run.

## Tests

```bash
python run_tests.py          # 645 tests, stubbed AI, no network
python run_tests.py -v       # each test name
python run_tests.py --catalogue   # every test as Markdown (PRODUCT_SPEC Appendix A)
```

Every test builds its own throwaway project, so it never touches `data/`.
Run it after any code change. PRODUCT_SPEC.md §9 lists every test group
and Appendix A every test; adding or removing a test fails the
"Docs in step with the tests" group until §9 and Appendix A are updated
(Appendix A comes from `--catalogue`).

## Saving changes to GitHub

```bash
cd ~/Downloads/NexusAI
git status
git push origin main         # no dot at the end
```

`git push` succeeded when the last line reads like `abc123..def456  main -> main`.
If git reports a `.lock` file "File exists", no other git command is
running, and you did not create it, the lock is left over and can be removed.

## Troubleshooting

| Message | Cause and fix |
|---|---|
| `Faculty '…' not found in the database. Names available: Ioulia Valla` | The registration CSV is missing or misnamed — see *Input files*. |
| `'…' matches more than one faculty … use --row N` | Two people share a first + last name; use `--row`. |
| `Publications used: none found` in Run Info | No CSV in `data/input/publications/` has a matching `Name`. |
| `CONTACT_EMAIL is not set` (fetch_sec_xbrl.py) | Add `CONTACT_EMAIL=you@example.com` (your real address) to `.env`. |
| `BadZipFile: File is not a zip file` | The export is an `.xls` renamed to `.xlsx` — re-save it as a real `.xlsx`. |
| `check_export.py` reports a missing or empty column | Add that data item to the Capital IQ screen and export again. |
| `Killed`, or the computer slows to a crawl, during a match run | Should no longer happen (embeddings are read per company from `embeddings.db`). If it does, close other programs and check `embeddings.db` exists in `data/cache`. |
| `[cache] moving embeddings.json into embeddings.db` at the start of a run | One time only, when the database does not exist yet (about a minute); later runs skip it. The old file is left untouched. |
| Results show the wrong number of companies | `companies_enriched.xlsx` is another list — re-run `./run_enrich.sh` for the right export. |
| Windows: `Python was not found; run without arguments to install from the Microsoft Store` | Python is not installed, or not on PATH - install it, or use `py` (see *Setting up on Windows*). |
| Windows: `git : The term 'git' is not recognized` | Install Git (`winget install --id Git.Git -e --source winget`) and open a new PowerShell window. |
| Windows: `... cannot be loaded because running scripts is disabled on this system` | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once (or `-Scope Process Bypass` in each window). |
| Windows: `The term 'open' (or 'source', 'cp') is not recognized` | A Mac command - use the Windows version (*Setting up on Windows*, step 7). |
| Windows: *"Access to the compressed (zipped) folder is denied"* when unzipping | File Explorer's unzip fails on large zips - use `tar -xf file.zip -C .` in PowerShell. |
| `No OPENALEX_API_KEY in .env` although you added it | The line still starts with `#`, or Notepad did not save - check with the `dotenv_values` command in *Setting up on Windows*, step 4. |
| `FileNotFoundError: ... openalex_raw_institutions.json` | Run `python fetch_openalex.py` first - it makes that file. |
| `401 - Attempted to access resource with incorrect regional hostname. Please make your request to us.api.openai.com` | Add `OPENAI_BASE_URL=https://us.api.openai.com/v1` to `.env`. |
