# Carotte — product overview for a geology and IT audience

*Independent project, not affiliated with any mining company. Built and tested on public data from
the Val-d'Or – Bourlamaque district (SIGÉOM / EXAMINE).*

## 1. The problem

Quebec's statutory work reports (GM) hold decades of drill logs, assay sheets and down-hole
surveys around Val-d'Or. They are public, but as scans:
- typewritten or handwritten, in English or French;
- in feet and ounces per short ton;
- with collars in local mine grids;
- with an OCR layer that scrambles tables.

The government database (SIGÉOM) indexes 9,025 drill holes in a 30 × 22 km area around the Lamaque
complex. It keeps collars and coded summaries, but not the full from/to assay tables or the
geologists' descriptions. Getting those back means re-typing pages by hand, hours per report,
with transcription and unit errors that nobody can trace afterwards.

## 2. What Carotte does

Carotte turns those reports into checked drill-hole tables (collar, survey, lithology, assay). Every
value carries the page and the printed line it came from.

1. **Finds and downloads** the reports for an area, politely and resumably, from the public
   archive.
2. **Sorts the pages** (logs, assay tables, prose, maps) with cheap rules, and **renders** the
   table pages.
3. **Reads each page** with a vision model that only *transcribes* (values exactly as printed, plus
   the printed row as evidence). It never converts or guesses: unreadable means empty and flagged.
4. **Converts in code, with tests.** Feet and the French `pi` become metres; oz/t and dwt/t become
   g/t (factors from the unit definitions); French decimal commas and compass bearings are handled.
   "Trace", "Nil" and "<0.01" stay *below detection* and are never turned into 0.
5. **Flags instead of fixing.** Examples: from ≥ to, real overlaps (nested sub-units are told
   apart), depth beyond the hole length, Au over 100 g/t, missing units, local grids. Grids are
   never converted.
6. **Checks against SIGÉOM**: each hole is matched to its government record, its length (1 %),
   azimuth and dip (2°) are compared, and SIGÉOM collar coordinates are used.
7. **Lets a geologist review fast.** The source page opens next to the table with the row
   outlined. Keyboard: approve, correct, reject, add a missed row. Every action is logged with the
   original value. Human edits survive pipeline re-runs.
8. **Exports** plain CSV (collar, survey, lithology, assay) and a GeoPackage of collars, in metres
   and g/t, with provenance columns and a metadata file (units, CRS, licence, review filter).
9. **Answers questions** in English or French. Facts come from the pages, numbers from a read-only
   SQL query that is shown. There is always a page citation, or "Not found in the indexed reports."
10. **Measures itself.**
    - `carotte eval` reports matches, SIGÉOM agreement and gold-set accuracy, by era and scan quality.
    - `carotte qa-eval` scores the Q&A.
    - Local telemetry records every run, error and model call.

## 3. Why it can be trusted

- **Traceability**: every number links to report, page and printed text; every human change is in
  an append-only log.
- **The model's job is small**: copy what is printed. Arithmetic and unit logic are deterministic,
  tested code (about 190 tests).
- **Independent checks**: agreement with SIGÉOM is measured on every matched hole.
- **Honest limits**: accuracy stays labelled *provisional* until a person verifies the gold set,
  and limitations are listed in the README.

## 4. Architecture

```
 EXAMINE (public PDFs) ──► acquire ─► triage ─► page images ─► extract (vision model, JSON schema)
 SIGÉOM (CC-BY) ────────► refdata                                     │
                                                                        ▼
       review UI ◄── FastAPI ◄── DuckDB (one file) ◄── normalize ─► validate ─► match (SIGÉOM)
          │                         │                                          │
          ▼                         ├── Q&A index (BM25 + local embeddings)      ▼
     approve / edit / add           └── telemetry (runs, events, ledger)      export CSV/GPKG
```

| Layer | Choice | Why |
|---|---|---|
| Pipeline | Python 3.12, uv, Typer CLI | Boring, typed (mypy strict), one command per stage, each idempotent |
| Store | DuckDB, one file | SQL, spatial extension, no server; Parquet/GeoPackage export |
| Extraction | Pluggable backend: Claude through the Claude Code CLI, a local Ollama vision model, or the Anthropic API (stub) | Same prompt rules and JSON schema for all; results labelled by backend |
| API | FastAPI | Thin layer over the store; review writes under a lock |
| App | Next.js + TypeScript, MapLibre, IBM Plex | Map, hole view with evidence, review, Q&A, operations, export |
| Packaging | Docker Compose; GitHub Actions CI | API + app over a mounted data folder |

## 5. Running it inside a company

- **Nothing has to leave the network.**
  - Extraction can run on the company's own model account, or on a local vision model in Ollama.
    Measured honestly: a small 4B model on a 6 GB laptop GPU completed only 2 of 10 dense log pages,
    so a local deployment needs a larger open model on a workstation GPU, benchmarked with
    `carotte bench-extract` before anyone relies on it.
  - Q&A answers, translation and embeddings run locally by default.
  - No API key is needed to use the app.
- **Inputs**: the company's own archive (scanned logs, lab certificates, survey files). Digital lab
  certificates, where they exist, become ground truth for the assay metric.
- **Outputs**: CSV and GeoPackage that load into GIS and modelling software. Column templates for
  specific packages (acQuire, Leapfrog, Datamine, Micromine) are a short adaptation.
- **Governance**: reviewers are named in every logged action. Exports can be limited to approved
  rows. Accuracy is reported per era and per document type before anyone relies on a number.

## 6. Results so far

Every figure comes from `carotte eval` or `carotte qa-eval` and can be reproduced from the repository.
The data: 28 public reports from 1929 to 2005; 2 SIGÉOM-listed holes extracted per report (90 pages,
55 holes, 1,215 table rows).

| What was measured | Result |
|---|---|
| Holes linked to their government record | 45 of 55 (the other 10 are not in SIGÉOM for that report) |
| Hole length agrees with SIGÉOM within 1 % | 33 of 36 comparable holes |
| Azimuth / dip agree within 2° | 24 of 24 / 33 of 34 |
| Model outputs rejected by the schema | 0 of 80 |
| Q&A answers correct with the right page cited | 16 of 18; "not found" correctly 2 of 2 |
| Field accuracy against a person-verified gold set | pending: 30 holes chosen, not yet verified |

**What the checks caught.** One length disagreement looks like an error in the government record:
the 1950s log of hole E-171 (GM 17211) prints 446.2 under a FEET header, and SIGÉOM stores 446 m.
Most gold values before 1970 are printed in dollars per ton; Carotte keeps them as printed and
converts them only when a reviewer enters the gold price the report used.

**Cost and speed** (Claude Code on a Pro plan, no API key): 21 s per page with the small model and
32 s with the large one; the API-equivalent estimate is $0.003 and $0.07 per page. Choosing which
holes to extract keeps the volume to a few pages per report.

**Limits.** Until the gold set is verified, accuracy is labelled provisional. Old OCR text makes the
row outline unavailable for about half the rows (the printed text and page are always shown).
Local mine grids are not converted.
