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
