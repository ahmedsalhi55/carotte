# Decisions (short ADRs)

Format: decision · alternatives · why.

## ADR-001 Use the GeoPackage edition of the SIGÉOM datasets
- **Decision:** download `SIGEOM_QC_*_GPKG.zip`.
- **Alternatives:** CSV (holes only, no related tables), SHP (10-character field names, many files), FGDB.
- **Why:** one file holds every layer (holes, lithology, mineralisation) with its CRS (EPSG:4269), and DuckDB reads it directly.

## ADR-002 DuckDB `spatial` reads the GPKG; no GDAL or geopandas
- **Decision:** `ST_Read` / `ST_Read_Meta` inside DuckDB.
- **Alternatives:** geopandas + pyogrio, the GDAL command-line tools.
- **Why:** DuckDB is already the store. It avoids a system GDAL install, and AOI filtering is one SQL `ST_Intersects`.

## ADR-003 Area of interest
- **Decision:** box lat 48.00–48.20 N, lon 77.95–77.55 W (EPSG:4269), defined in `carotte/aoi.py`, written to `data/aoi.geojson`.
- **Alternatives:** a tighter box around the Lamaque complex; township polygons (Bourlamaque, Dubuisson, Louvicourt).
- **Why:** reports whose title or company names Lamaque or Triangle have holes centred near 48.09 N, 77.73 W, the middle of the box. The box covers about 15 km around it (Bourlamaque, Dubuisson, part of Louvicourt, Vassan, Senneville). It holds 9,025 SIGÉOM holes from 785 reports, far more than the 30–80 reports Phase 3 needs, so it does not need to grow. All holes in it are in UTM zone 18 (no zone straddling).

## ADR-004 Download only the main report PDF
- **Decision:** fetch `<FOLDER>.pdf`, skip `<FOLDER>PLAN*.pdf`, refuse main PDFs over 150 MB (recorded as `skipped`).
- **Alternatives:** download everything in the folder.
- **Why:** PLAN files are maps and sections and can reach hundreds of MB (356 MB seen). Logs and assay tables are in the main PDF in all 10 sample reports. To revisit if a target hole's log turns out to be only in a PLAN sheet.

## ADR-005 Existing text layer first; Tesseract later and only if needed
- **Decision:** triage and evidence word boxes use the PDF's own text layer through PyMuPDF. Values are read from the page image by the vision model.
- **Alternatives:** re-OCR every page with ocrmypdf/Tesseract `fra+eng`.
- **Why:** 565 of 576 sample pages already have a text layer (ministry OCR). It is good on prose and typed logs and bad on table columns. Re-OCR costs time and a system install. It will be added when a measurement shows it beats the existing layer.

## ADR-006 Scans and page images stay local (decided by the operator, 2026-12-13)
- **Decision:** no PDF, page image or page crop goes into git, `sample_data/` or the public demo. Locally, the UI shows the page with the evidence box. The public demo shows extracted values, their `evidence_text`, doc and page number, and a link to the official PDF on gq.mines.gouv.qc.ca.
- **Alternatives:** embed page crops as evidence in the public demo; ask the ministry for reproduction authorisation.
- **Why:** the documents carry no open licence, and the Quebec copyright notice requires authorisation to reproduce or publish. The operator chose "keep scans local" at hard stop (c). Revisit only if authorisation is obtained.

## ADR-007 The User-Agent carries a contact address only when the operator sets one
- **Decision:** `Carotte/<version> (independent research project; …)` plus `contact: <CONTACT_EMAIL>` when `.env` sets it.
- **Alternatives:** fill the operator's address in automatically.
- **Why:** sending a personal address to an outside server is the operator's choice. The rest of the User-Agent is already descriptive.

## ADR-008 SIGÉOM sentinels become null on load
- **Decision:** `PLON_DEPR = -99` → dip null; `AZMT_DEPR = 999` → azimuth null; `AN_FORG >= 9990` → year null.
- **Alternatives:** keep them and filter at query time.
- **Why:** they would otherwise distort the automatic length/azimuth/dip checks. Documented: "99" = unknown dip. 999 is undocumented but outside the allowed 1–360 range.

## ADR-009 Recon sample selection
- **Decision:** 10 GM reports with 3–25 SIGÉOM holes in the AOI: 4 before 1960, 3 from 1960–89, 3 from 1990 on, at least one French report per later era. Candidates per stratum were ordered by `md5(doc_id)` (deterministic), then picked by hand for layout variety. The list is `sample_data/recon_sample.csv`.
- **Why:** covers the eras and layouts the eval needs, while staying small (576 pages).

## ADR-010 Python tooling
- **Decision:** uv, Typer CLI, structlog (JSON when not on a TTY), mypy `--strict`, ruff, pytest. PyMuPDF calls go through `carotte/pdf.py` because PyMuPDF has partial type hints.
- **Why:** boring and widely known. Strict typing catches unit and None mistakes early.

## ADR-011 Locate the Claude CLI through `CLAUDE_BIN`
- **Decision:** the extractor runs `$CLAUDE_BIN -p …` (default `claude`).
- **Alternatives:** call the copy bundled with the desktop app.
- **Why:** the bundled copy sits under a version-pinned path that changes on update, and it runs on the desktop app's session. The pipeline has to run from a terminal on the operator's own CLI login.

## ADR-012 The model transcribes; code converts
- **Decision:** the extraction schema (`schemas/extraction.py`) holds raw strings only: values as printed, the unit as printed, and `evidence_text` = the printed row. Feet to metres, oz/t to g/t, decimal commas, bearings and dip signs are converted in `carotte.normalize`.
- **Alternatives:** ask the model for metres and g/t directly.
- **Why:** a model doing arithmetic can be silently wrong and cannot be unit-tested. Deterministic code can be, and the raw string stays next to the converted value for review. Evidence is per row, not per cell: one printed row covers all its values and keeps the output (and tokens) about half the size.

## ADR-013 How `claude -p` is called
- **Decision:** `--output-format json --json-schema <inline> --model <alias> --system-prompt <ours> --tools Read --allowedTools Read --max-turns 6 --no-session-persistence --strict-mcp-config`, run from a work folder outside the project (`CLAUDE_WORKDIR`, default `~/.cache/carotte/claude-work`). The page PNG is copied there and read as `./page_NNNN.png`. `ANTHROPIC_API_KEY` is stripped from the child environment.
- **Alternatives:** `--bare` (skips CLAUDE.md, hooks and MCP); running inside the project.
- **Why:** `--bare` requires an API key, i.e. paid billing, so it is forbidden in code. Running inside the project would send the 22 KB `CLAUDE.md` with every call. A replaced system prompt and a single tool keep the fixed cost per call low. Still to confirm on the first live call: that structured output works with a replaced system prompt, and the real token counts.

## ADR-014 Model choice per page from text-layer quality
- **Decision:** pages whose text layer is at least 80% clean tokens go to `CLAUDE_MODEL_FAST`, the rest to `CLAUDE_MODEL_STRONG`.
- **Alternatives:** one model for everything; let triage decide.
- **Why:** clean text means typed or printed pages, where a small model should do. Garbled text means handwriting or dense tables. The threshold is a starting point, to be calibrated on the gold set, and the fast model's accuracy will be reported separately.

## ADR-015 Page images only for pages worth extracting
- **Decision:** the `ocr` stage renders 200 dpi PNGs only for pages that triage labels as logs or tables. The viewer renders any page from the PDF itself.
- **Why:** about 0.4 MB per PNG. There is no reason to store images of prose and map pages.

## ADR-016 Phase 3 extracts selected holes, not whole reports
- **Decision:** for each report in the target set, extract every page of a few selected holes (default 3), chosen among holes SIGÉOM also lists, and spread across eras and scan quality. A whole report is extracted only when it is small.
- **Alternatives:** extract every flagged page of 40 reports (measured projection: about 1,800 calls, 13 h of model time, $69 API-equivalent); fewer reports.
- **Why:** 1,800 calls cannot fit in a Pro plan shared with daily use. The evaluation is per hole (25–40 gold holes). Holes that SIGÉOM also lists get the automatic length/azimuth/dip check for free. The brief favours diversity over volume.

## ADR-017 A fully local extraction backend (no key, no internet)
- **Decision:** `EXTRACTOR_BACKEND=ollama` runs page extraction with a local vision model (default `qwen3-vl:4b`, fits a 6 GB GPU), with the same prompt rules, the same JSON Schema (Ollama `format`) and the same ledger as `claude_cli`. Results carry their backend and model; metrics are reported per backend, never mixed.
- **Alternatives:** Claude only; a cloud OCR service.
- **Why:** the operator asked that the product analyse documents without anyone supplying an API key, and a company would want nothing to leave its network. Claude (through the Pro login) stays the measured high-accuracy option. The local model's accuracy has to be measured before it is recommended for any field.

## ADR-018 Evidence viewer shows page images rendered by the API (not pdf.js)
- **Decision:** the API renders the requested page from the local PDF (`/api/documents/{doc}/pages/{n}.png`, cached), and the browser overlays the evidence box, converted from PDF points.
- **Alternatives:** pdf.js in the browser (the brief's default).
- **Why:** the PDF never has to be shipped to the browser, and the same component works whether or not scans may be shown (ADR-006). The bounding boxes are already in PDF points, so the overlay is one division.

## ADR-019 Geology base map through a cached tile proxy
- **Decision:** `/api/tiles/geology/{z}/{x}/{y}.png` serves SIGÉOM WMS tiles (regional geology and faults) from a disk cache, fetched once through the polite client. `carotte tiles` pre-fills the 110 AOI tiles (zoom 8–13); the map overzooms beyond 13.
- **Why:** verified 2026-12-14: the WMS returns 403 to any request carrying an `Origin` header, so a browser cannot use it directly. The licence in its capabilities is CC-BY 4.0, so cached tiles may be served with attribution.

## ADR-020 Web stack and visual identity
- **Decision:** Next.js 16 App Router (client pages) talking to the FastAPI JSON API through a rewrite (one origin). Tailwind 4 tokens: paper, ink, core grey, one oxide accent, three status colours. IBM Plex Sans and IBM Plex Mono (tabular figures) are bundled with `@fontsource`, so no request goes to a font CDN. No gradients, no illustrations, no hype wording.
- **Why:** a geologist reads dense tables. Calm typography with aligned numbers and status colours that mean one thing each is what makes values easy to check. The operator asked for no generic "AI" look.

## ADR-021 The review layer is the gold-set mechanism
- **Decision:** gold holes are verified in the normal review screen. Approved = the machine was right; edited field = wrong (the edit log keeps original and correction); rejected = misread or invented row. `carotte eval` computes accuracy from these. Metrics stay "provisional" until every gold hole is fully reviewed.
- **Alternatives:** a separate gold-entry form.
- **Why:** one workflow, the same keyboard shortcuts, and every metric is traceable to a logged human decision. Limitation: recall needs a way to add a row the model missed. Not built yet, and reported as not measurable.

## ADR-022 Nested sub-units are information, partial overlaps are warnings
- **Decision:** an interval entirely inside an earlier, longer interval of the same hole is flagged `nested_interval` (info). An interval that starts inside one and ends outside it is `overlapping_interval` (warning).
- **Why:** geologists log minor features (a vein, a fault) inside a host unit. In the sample, 26 of 28 "overlaps" were such sub-units. Warning on them would bury the real problems.

## ADR-023 Depth unit proposed from the SIGÉOM length, never silently
- **Decision:** if no unit is printed for a matched hole, the match stage proposes the unit (ft or m) that makes the deepest printed depth agree with the SIGÉOM length within 2 %, if exactly one does. It is stored in `unit_overrides` (source `sigeom_length`), flagged on every row, shown as a banner to confirm, and that hole's length check is `excluded` from the metric.
- **Why:** old continuation sheets rarely repeat the unit (5 of 10 sample pages print none). Two independent sources agreeing is evidence, but it is not a printed value, so a person must confirm it, and the circular comparison is not counted.

## ADR-024 Telemetry is local tables, not a service
- **Decision:** `runs` and `run_events` in DuckDB record every command, per-document durations and errors. The Operations page reads them together with the usage ledger.
- **Alternatives:** OpenTelemetry to a collector; a hosted analytics service.
- **Why:** nothing leaves the machine, which matches the private-deployment pitch, and SQL over two tables answers the questions an operator asks (throughput, failures, model usage). An OTel exporter can be added later behind the same `track()` calls.

## ADR-025 Q&A: BM25 written out, hole cards, local embeddings, guarded text-to-SQL
- **Decision:** retrieval over the text of every page (1,280 chunks on the sample) plus one "hole card" per extracted hole (its values with their source pages). BM25 is implemented in about 40 lines, with accent folding and joined identifier tokens ("L-81-4A" → `l814a`), fused by reciprocal rank fusion with cosine similarity on local multilingual embeddings (`snowflake-arctic-embed2` via Ollama) when they are present. Numeric questions go to text-to-SQL over four documented views: one SELECT only, those views only, no file or setting functions, a rolled-back transaction, 200 rows. Answers must cite numbered passages; invalid citations are dropped; no valid citation means "Not found in the indexed reports." Answers by the local `qwen3:4b` by default, `claude -p` optional.
- **Alternatives:** a vector database; a hosted embedding API; the DuckDB FTS extension; free-form SQL on all tables.
- **Why:**
  - At this size (about a thousand chunks) BM25 in memory takes milliseconds, and every score can be explained by hand.
  - The hole cards fixed a real failure: the page's OCR text did not connect hole L-81-4A to its depth, while the extracted record did.
  - Views keep report values and SIGÉOM values in separate columns. A first version blended them with `coalesce`, and the answer presented SIGÉOM lengths as report values.
  - Embeddings are local because nothing may leave the machine and no key may be needed.

**Update 2026-12-14 (measured):** with 28 reports indexed, BM25 alone beat BM25 + embeddings on
the 20-question set: hit@1 55.6 % vs 44.4 %, hit@3 83.3 % vs 61.1 %, MRR 0.685 vs 0.562 (hit@6 equal at
83.3 %). Questions about drill logs hinge on exact identifiers and numbers, and the page text is noisy
OCR, so lexical matching wins; equal-weight fusion let the weaker ranking pull good results down.
**BM25 is the default** (`QA_RETRIEVAL=bm25`); embeddings are still built and hybrid can be switched on.
The set was also used to tune BM25, which favours it; a held-out set could change this.

## ADR-026 Gold given in dollars per ton is kept as printed, never converted
- **Decision:** an assay whose unit is `$`, "Value" or a dollar amount is stored as printed, with `au_gpt` empty and an `au_dollar_value` warning. Long ounce headers ("ASSAY, OUNCES GOLD PER TON", "ONCES D'OR PAR TONNE") are read by their words as troy ounces per short ton. A header that names two units ("g/t (oz/t)") stays unrecognised for a reviewer.
- **Alternatives:** convert with an assumed gold price per era.
- **Why:** pre-1970s Canadian assay sheets often report the gold *value* per ton. Turning it into grams needs the gold price the assayer used, and the report does not always print it. A guessed price would make a fabricated number look exact. Found in the first Phase 3 batch: 59 of about 200 assay rows were in dollars.

## ADR-027 A reviewer enters the report's gold price to convert dollar values
- **Decision:** one price per report (`gold_prices`: $ per troy ounce, where it is printed, who set it). With it, normalize converts dollar values: $/ton ÷ $/oz = oz per short ton, × 34.2857 = g/t, and each converted row carries an `au_from_dollar_value` info flag naming the price and the reviewer. The hole view shows a banner when a hole has dollar values. The change is in the edit log, can be cleared, and is listed in the export's `metadata.json`.
- **Alternatives:** a table of historical gold prices by year; leaving dollar values unconverted forever.
- **Why:** the same pattern as the depth unit (ADR-023): a value the code cannot read from the row is supplied once by a person, with its source, and everything downstream is recomputed deterministically. A price table by year would guess which price and currency a given assayer used.

**Update to ADR-017 (local backend), 2026-12-15:** the default local model is `qwen3-vl:4b-instruct`. The
`qwen3-vl:4b` tag is the *thinking* variant: it reasons before answering even with `think: false`,
and on a drill-log page it filled the whole 12k context with reasoning (9,474 tokens) and returned no
answer. Transcription needs no reasoning. Requests also send `think: false` for models that have both modes.
