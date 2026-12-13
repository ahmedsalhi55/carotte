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
- **Why:** 565 of 575 sample pages already have a text layer (ministry OCR). It is good on prose and typed logs and bad on table columns. Re-OCR costs time and a system install. It will be added when a measurement shows it beats the existing layer.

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
- **Why:** covers the eras and layouts the eval needs, while staying small (575 pages).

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
