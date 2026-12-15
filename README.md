# Carotte

Carotte turns Quebec's public historical exploration reports (GM statutory work reports in SIGÉOM /
EXAMINE) for the Val-d'Or – Bourlamaque area into drill-hole tables (collar, survey, lithology, assay)
where every value links to the printed line it came from. A geologist reviews flagged rows with the
keyboard, then exports plain CSV and GeoPackage for modelling software.

*Independent project, not affiliated with any mining company.*

![Map of the area: SIGÉOM regional geology, 9,025 SIGÉOM drill holes, extracted holes by status](docs/img/map.jpg)

![Hole view in the public demo: SIGÉOM checks, collar with provenance, strip log, lithology as printed in metres, and the evidence panel linking to the official page](docs/img/hole_demo.png)

## What it does

- **Reads** a scanned report page by page. The model only *transcribes* (values as printed, with the
  printed row as evidence). Code converts units: feet and the French `pi` to metres, oz/t and dwt/t
  to g/t from unit definitions, ppb, French decimal commas, half-feet (`28½`) and feet-and-inches
  (`92'2"`), compass bearings. `Trace`, `Nil` and `<0.01` stay below detection and are never turned
  into 0. Gold printed as a dollar value per ton is converted only after a reviewer enters the gold
  price the report used.
- **Flags instead of guessing**: a missing depth unit, from ≥ to, overlaps (nested sub-units are
  told apart from real overlaps), depths beyond the hole length, Au over 100 g/t, local mine grids
  (never converted).
- **Checks against SIGÉOM** automatically: each hole is linked to its SIGÉOM record and its length
  (1 %), azimuth and dip (2°) compared. SIGÉOM collar coordinates are used for matched holes.
- **Shows the evidence**: in the hole view, clicking a value opens the source page with the row
  outlined.
- **Reviews and exports**: approve, edit or reject rows (`j`/`k`/`a`/`x`/`e`/`u`), and add rows the
  model missed (`n`). Every action is logged with the original value. Export `collar.csv`, `survey.csv`, `lithology.csv`, `assay.csv`,
  `collars.gpkg` and `metadata.json`.
- **Chooses what to extract**: a few holes per report that SIGÉOM lists, so every extracted hole can
  be checked automatically (`carotte select`, then `extract --queued`).
- **Answers questions** in English or French with citations: from the report pages (BM25; hybrid
  with local embeddings measured worse and is optional) or, for numbers, by a read-only SQL query over the extracted tables that
  is shown to the user. No evidence means "Not found in the indexed reports."
- **Runs locally**: extraction through Claude Code on a Pro login (`claude -p`, no API key) or with a
  local vision model in Ollama (no key, no internet). Measured: a 4B local model on a 6 GB laptop
  GPU completed only 2 of 10 pages, so fully local extraction needs a larger model on a workstation
  GPU. Q&A answers, translations and embeddings run on local models by default and work well.
  Local telemetry records every run (Operations page).

## Results so far

From `uv run carotte eval` (`eval/results.json`) and `uv run carotte qa-eval` (`eval/qa_results.json`),
on 28 public reports from 1929 to 2005 (20 with extracted holes: 2 SIGÉOM-listed holes per report,
90 pages). **Provisional**: the 30-hole gold set has not yet been verified by a person, so there are
no field-accuracy numbers yet.

| Check | Result | n |
|---|---|---|
| Extracted holes matched to their SIGÉOM record | 81.8 % | 55 holes |
| Hole length within 1 % of SIGÉOM | 91.7 % | 36 comparable |
| Azimuth within 2° / dip within 2° of SIGÉOM | 100 % / 97.1 % | 24 / 34 comparable |
| Extraction outputs that failed the JSON schema | 0 | 80 Phase 3 pages |
| Gold values converted to g/t / below detection / kept unconverted | 195 / 110 / 66 | 371 printed values |
| Field accuracy (gold set) | not yet verified | 0 of 30 gold holes |
| Model time per page (Claude Code, Pro) | 21 s (Haiku), 32 s (Sonnet) | 48 / 42 pages |
| API-equivalent cost per page (estimate from `claude -p`, not billed on Pro) | $0.003 (Haiku), $0.069 (Sonnet) | 48 / 42 pages |
| Local extraction (qwen3-vl 4B, 6 GB laptop GPU): valid output | 2 of 10 pages, about 7 min per page | 10 pages, `eval/local_backend.json` |
| Q&A: correct answer with an expected page cited | 88.9 % | 18 questions |
| Q&A: "not found" when the reports do not contain the answer | 100 % | 2 questions |

What the checks found:
- **The 10 unmatched holes are not matching errors:** 7 are listed on one page of GM 56657 but not
  recorded by SIGÉOM for that report, one is printed as "Not drilled", one is a handwritten water-well
  entry ("d'eau"), one has no hole number.
- **The 3 length disagreements go to a geologist**, and one looks like an error in SIGÉOM itself:
  GM 17211 hole E-171 prints 446.2 under a FEET header (136 m), while SIGÉOM records 446 m.
- **Most pre-1970 gold values are dollars per ton** (49 values). They stay as printed until a reviewer
  enters the report's gold price; the other 17 unconverted values are on pages that print no unit.

The Q&A figures use BM25 retrieval and the local `qwen3:4b` model on a 20-question bilingual set
(`eval/qa_testset.json`). Retrieval rules were tuned on the same set, so they are optimistic; every
post-hoc change is listed in the file.

## Run it

Requirements: Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22. For extraction: the
Claude Code CLI logged in with a Claude subscription, or [Ollama](https://ollama.com) with
`ollama pull qwen3-vl:4b-instruct`. Never set `ANTHROPIC_API_KEY`: Carotte refuses to start if it is set.

```bash
uv sync
cp .env.example .env                 # then edit: backend, models, call cap, contact e-mail
uv run carotte refdata               # SIGÉOM datasets (CC-BY 4.0) + AOI + 9,025 holes
uv run carotte tiles                 # geology base-map tiles for the AOI (110 tiles, ~4 min)
uv run carotte all --limit 5         # acquire → triage → ocr → extract → normalize → validate → match → export
uv run carotte status                # what is in the store
uv run carotte eval                  # every metric, written to eval/results.json
uv run carotte index                 # Q&A index: page text, hole cards, local embeddings if pulled
uv run carotte ask "Quelle compagnie a foré le trou L-81-4A ?"
uv run carotte qa-eval               # Q&A test set, written to eval/qa_results.json
uv run carotte bench-extract         # local vision model vs Claude on the same pages (eval/local_backend.json)
uv run carotte demo                  # read-only snapshot for a static demo (no scans)
```

Bigger runs extract selected holes, not whole reports:

```bash
uv run carotte acquire --list sample_data/phase3_reports.csv && uv run carotte triage
uv run carotte select --list sample_data/phase3_reports.csv   # 2 SIGÉOM-listed holes per report
uv run carotte ocr --queued && uv run carotte extract --queued --max-calls 40
```

App (two terminals):

```bash
uv run uvicorn carotte.api.app:app --port 8000
cd web && npm install && npm run dev  # http://localhost:3000
```

Or with Docker: `docker compose up` (the pipeline runs on the host; the containers serve the API and
the app over `./data`).

Tests and checks: `uv run pytest`, `uv run mypy`, `uv run ruff check src tests`,
`cd web && npm run lint && npm run typecheck && npm run build`.

## Limitations

- **Accuracy is not established yet.** Field metrics, including recall (reviewers add the rows the
  model missed), need the gold set verified by a person.
- **The existing OCR is poor on tables.** Evidence boxes are found for 78 % of lithology rows but
  only 10 % of assay rows. Those rows show the printed text and the page instead of an outline.
- **Depth units are often missing** on continuation sheets. They are carried from other pages or
  proposed from the SIGÉOM length, always flagged for confirmation, and otherwise left empty.
- **Local mine grids are never converted.** Matched holes use SIGÉOM collars; unmatched holes have
  no map position.
- **Page triage is a keyword heuristic**, unvalidated and over-inclusive (it labelled report prose
  as logs on one sample report).
- **Cost**: one model call per page. Extracting 40 whole reports would take about 1,800 calls, so
  the plan is to extract selected holes (ADR-016).
- **Gold in dollars per ton** (common before 1970) stays unconverted until a reviewer enters the
  report's gold price; the price is not guessed from the year.
- **Machine translation of French descriptions** uses a small local model (qwen3:4b): useful as a
  reading aid, but it sometimes leaves or drops abbreviations ("Su verte" lost "Su"). The original
  text is always shown and exported as the reference.
- **Q&A copies OCR errors** when the page text is wrong ("0,4 Enneville" for Senneville), and misses
  facts whose words the OCR garbled ("VVANKIRK"). Questions about named places (a headframe, a mine)
  cannot be answered spatially: no place coordinates are in the data, and the model is told not to
  invent them.

## Data and licences

- SIGÉOM drill holes, EXAMINE footprints and the SIGÉOM geology WMS: CC-BY 4.0. Contains data from
  SIGÉOM, Ministère des Ressources naturelles et des Forêts du Québec, published on Données Québec
  under CC-BY 4.0.
- The report scans have no open licence. They are downloaded for local analysis only and are not in
  this repository or any public demo; the app links to the official copy on gq.mines.gouv.qc.ca.

## Documentation

[docs/OVERVIEW.md](docs/OVERVIEW.md) (product overview for a geology and IT audience) ·
[docs/EVAL.md](docs/EVAL.md) (what is measured, failure cases, local backend) ·
[docs/DECISIONS.md](docs/DECISIONS.md) (27 decisions) ·
[docs/RECON.md](docs/RECON.md) (sources and sample) ·
[docs/DATA_SOURCES.md](docs/DATA_SOURCES.md)
