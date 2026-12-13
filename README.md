# Carotte

Carotte turns Quebec's public historical exploration reports (GM statutory work reports in
SIGÉOM / EXAMINE) for the Val-d'Or – Bourlamaque area into drill-hole tables: collar, survey,
lithology, assay. Every value is traceable to its page. A geologist reviews the tables, then
exports them as CSV or GeoPackage.

*Independent project, not affiliated with any mining company.*

## Status

Phase 0 (recon) is done: see [docs/RECON.md](docs/RECON.md). Phase 1 is in progress: the pipeline up to `extract` is built and tested offline, but has not run on a real page yet,
so there are no accuracy numbers yet.

## Run

```bash
uv sync
uv run carotte refdata                                  # SIGÉOM datasets + data/aoi.geojson
uv run carotte acquire --list sample_data/recon_sample.csv
uv run python scripts/recon_counts.py                   # reproduces the RECON numbers
uv run pytest && uv run mypy && uv run ruff check src tests
```

Configuration goes in `.env` (copy `.env.example`). `ANTHROPIC_API_KEY` must not be set; Carotte
refuses to start if it is.

## Data and licences

- SIGÉOM drill holes and EXAMINE footprints: CC-BY 4.0. Contains data from SIGÉOM, Ministère des
  Ressources naturelles et des Forêts du Québec, published on Données Québec under CC-BY 4.0.
- The report scans themselves have no open licence. They are downloaded for local analysis and
  are not redistributed in this repository. Details: [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md).

## Limitations

Written as they are found. So far:

- The PDFs' existing OCR text is unreliable inside tables, so values must be read from the page
  image and checked.
- Many old collars are in local mine grids. Carotte does not convert unknown grids; it takes
  coordinates from the matching SIGÉOM record when there is one.
- 61% of SIGÉOM collars in the area have an undetermined location precision.
