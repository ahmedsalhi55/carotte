# Phase 0 – Recon

Date: 2026-12-13. Every count below is reproduced by `uv run python scripts/recon_counts.py`
after `uv run carotte refdata`. PDF numbers come from `scripts/recon_pdf_profile.py` and
`carotte acquire --list sample_data/recon_sample.csv`.

## 1. Sources checked

| Source | Verified how | Result |
|---|---|---|
| Données Québec `sondages` | CKAN `package_search` API | Licence **CC-BY 4.0**, publisher MRN. GPKG / SHP / FGDB / CSV / WMS. |
| Données Québec `document-examine` | CKAN `package_search` API | Licence **CC-BY 4.0**, publisher MRN. Footprints and metadata only, no documents. |
| EXAMINE documents | Directory listing on `gq.mines.gouv.qc.ca` | Free PDF downloads, no login, no CAPTCHA, no terms wall. **No open licence on the scans** (see §4). |
| SIGÉOM WMS | Listed in both CKAN packages | `https://servicesvectoriels.atlas.gouv.qc.ca/IDS_SGM_WMS/service.svc/get` (not yet tested; Phase 4). |
| `robots.txt` on gq.mines.gouv.qc.ca | Fetched | Only `/wp-admin/` is disallowed; `/documents/` is allowed. |

## 2. SIGÉOM drill holes (`sondages` GPKG)

File: `SIGEOM_QC_Sondages_GPKG.zip` (53.7 MB) → `sigeom.gpkg`, all layers in **EPSG:4269** (NAD83 geographic).

| Layer | Rows (Quebec) | What it holds |
|---|---|---|
| `F5E02_FORAGE_DIAMANT` | 190,441 | One row per hole: collar, original hole ID, year, azimuth, dip, length, report number |
| `F5E05_UNITE_LITHOLOGIQUE` | 1,150,524 | Lithology units as SIGÉOM codes (e.g. `I1C[VN]QZ,PY`) with **end depth in metres** |
| `F5E06_SEQUENCE_MINERALISATION` | 337,963 | "Main mineralised intersections": length + grade + element, **no from/to depth** |

Useful fields in `F5E02_FORAGE_DIAMANT`: `NUMR_FORG_DIAMN` (SIGÉOM hole key), `NUMR_ORGN_FORG`
(company hole ID), `AN_FORG` (year), `ESTN`/`NORD`/`FUS` (UTM easting, northing, zone), `ALTT`
(elevation, m), `AZMT_DEPR`/`AZMT_FIN` (azimuth at start/end), `PLON_DEPR`/`PLON_FIN` (dip at
start/end), `LONG_TOTAL` (length, m), `NUMR_RAPR` (report number, e.g. `GM 41901`),
`CODE_PREC_LOCL` (collar location precision), `NOM_CANT_SEIGN` (township).

Things to know before using it:

- **No company field.** `COMN_FORG_DIAMN` is a free-text *comment* (e.g. "Le forage 97-09C est un
  wedge du 97-09"), not the company. Companies come from EXAMINE (`E6E03_AUTEUR_COMPAGNIE`).
- **Sentinels.** Dip `-99` = unknown (documented as "99"; 885 holes in the AOI). Azimuth `999`
  (70 holes) is undocumented but out of range, so it is treated as unknown too. Year `9999` on the 194 holes of
  compilation `CG 032C/04`. Dips are stored negative (−55), although the documentation says 0–90.
  Azimuth valid range is 1–360 (360 = north). All of these become `null` on load.
- **Location precision** (`CODE_PREC_LOCL`): 0 undetermined (5,520 holes in the AOI), 1 low (504),
  2 medium (455), 3 high (2,546). So 61% of AOI collars have an undetermined precision.
- **Mineralised sequences are not assay tables.** They list only intersections above an indicator
  threshold, sometimes as weighted averages, with a length but no depth. In the AOI: 16,260
  sequences on 3,691 holes, 14,092 of them Au in ppb. Full from/to assay tables exist only in the
  reports. **That gap is what Carotte fills.**
- **Lithology is coded and coarse.** 42,386 units on 8,446 AOI holes (~5 per hole) in the
  SIGÉOM legend (DV 2014-06). The original wording of the geologist's description is not kept.

## 3. EXAMINE document footprints (`document-examine` GPKG)

File: `SIGEOM_QC_Examine_GPKG.zip` (48.6 MB). Layers: `E6E02_DOCUMENT` (89,498 documents),
`E6E03_AUTEUR_COMPAGNIE`, `E6E04_AUTEUR_INDIVIDU`, `E6E05_DETENTEUR`, `E6E13_CARTE_DETAIL`,
`E6E23_MINERALISATION`, `E6R08_DOCUMENT_NATURE_TRAVAUX`.

`E6E02_DOCUMENT` gives the title, publication year, page count (often empty), **declared number of
drill holes** (`NOMB_TROU_SOND`) and language flags (`CODE_INDC_LANG_FRAN/ANGL/BILN`).
`URL_NUMR_RAPR` is **empty for every document in the AOI**, so the download URL must be built (§4).

## 4. How GM reports are actually accessed

```
https://gq.mines.gouv.qc.ca/documents/EXAMINE/<FOLDER>/      (Apache directory index)
FOLDER = report number without space or hyphen:  "GM 08416-B" -> "GM08416B"
```

- The folder holds `<FOLDER>.pdf` (the report) and often `<FOLDER>PLAN*.pdf` (maps and sections).
  PLAN files can be very large: `GM08416BPLAN_1-20.pdf` is 356 MB.
- The documentation page says digital data (Excel, CSV, Geosoft…) is attached "when available"
  in a ZIP. None of the 10 sample folders had one. Modern reports should be checked: an attached
  assay CSV would be free ground truth.
- The server sometimes drops long downloads (`peer closed connection`) on files over 10 MB. This happened
  twice in Phase 0 and both downloads resumed via HTTP Range.
- **Licence of the scans: not open.** The CC-BY 4.0 licence covers the two datasets, not the
  documents. The site footer links to quebec.ca/droit-auteur: "Le gouvernement du Québec détient
  les droits exclusifs (…) sur tous les documents (…) qu'il produit, publie ou diffuse", with
  reproduction or publication requiring prior authorisation. GM reports were written by companies
  and filed under the Mining Act. **Redistributing scans or page images is legally unclear: hard
  stop (c), raised with the operator.** Until decided, scans and page images stay local (ADR-006).

## 5. Counts inside the AOI

AOI: lat 48.00–48.20 N, lon 77.95–77.55 W (ADR-003). All SIGÉOM holes inside report UTM zone 18.

| | Holes (SIGÉOM) | Reports with SIGÉOM holes |
|---|---:|---:|
| before 1960 | 1,517 | 130 |
| 1960–1989 | 4,225 | 459 |
| 1990 and later | 3,089 | 199 |
| year unknown (`CG 032C/04`) | 194 | 1 |
| **Total** | **9,025** | **785** (784 GM + 1 CG) |

Holes per report: median 5 (p25 2, p75 11, p90 26).

EXAMINE: 2,775 documents touch the AOI (2,438 GM). 862 GM reports declare drill holes (10,308
holes declared). Language flags of those 862: English 597, French 263, both 2.

**Language by era** (reports with SIGÉOM holes): before 1960 almost all English (129 EN, 1 FR);
1960–89 mostly English (322 EN, 137 FR); 1990+ about half and half (88 EN, 104 FR). The French
material is mostly post-1960. Pre-1960 is the hardest era because of scan quality and imperial
units, not because of language.

## 6. Ten-report sample

Chosen to cover the three eras, both languages and different layouts (rule in ADR-009). All 10
downloaded in about 75 s at 1 request / 2 s.

Scan quality (my judgement from one log page per report; to be confirmed during gold-set work):
**A** clean typewriter or computer print · **B** typed on forms, with stamps or some handwriting ·
**C** mostly handwritten or degraded.

| Report | Drill year | Lang | Pages | Text layer | Scan | What the log/assay pages look like |
|---|---|---|---:|---|---|---|
| GM 08416-B | 1937 | EN | 49 | 48/49 pages | A | Typed logs `0.0 -- 45.0 --- Casing.`, depths in feet, "Core lost" rows. Binder holes. |
| GM 06922 | 1936 | EN | 6 | 6/6 | B | Typed examination letter (1939) + logs with assays; stamps. |
| GM 01130 | 1950 | EN | 21 | 20/21 | A | Typed assay sheets: From / To / Oz Au per ton, sludge assays, `Trace`, `Nil`. |
| GM 04429 | 1956 | EN | 52 | 51/52 | B | "Diamond Drill Record" printed forms, typed entries, local grid `LAT / DEP`. |
| GM 13856 | 1962 | FR/EN | 5 | 4/5 | B | Bilingual Ministère des Mines form "Journal de sondages au diamant", sparse. |
| GM 35028 | 1979 | FR | 17 | 17/17 | **C** | Handwritten log on a printed form, microfilm borders; `de / à`, Cu, Au, Ag columns. |
| GM 37630 | 1981 | EN | 48 | 47/48 | B | Typed records; feet; gold in **oz/ton** plus sludge; local grid `19+15 N / 140+00 E`; dip at top and bottom of hole. |
| GM 51295 | 1991 | FR | 53 | 53/53 | A | Computer-printed logs; depths in **feet written `pi`** (pieds); Au in ppb **and** g/t. |
| GM 56594 | 1999 | EN | 201 | 196/201 | A | Report text, logs, lab certificates; metres. |
| GM 68585 | 2013 | EN | 124 | 123/124 | A | Modern lithology report with assay columns in ppm, values like `<0.01`. |

Findings:

1. **Every page is a 300 dpi scan and almost every page already has a text layer** (565 of 575).
   The ministry ran OCR on them. Tesseract is therefore not on the critical path for Phase 1.
2. **That text layer is unreliable for tables.** Typed prose and typed logs read well. Table
   columns lose their order, and digits are misread (`17,0`, `1C0`, `ç).01`, `7.5.7.`). Values must
   come from the page image (vision model). The text layer stays useful for triage, Q&A and word
   boxes for evidence highlighting.
3. **Unit gotchas confirmed on real pages**: feet (`ft`, `'`, and the French `pi`), oz/ton, ppb,
   ppm, g/t, `Trace`, `Nil`, `<0.01`, French decimal commas, local mine grids in chainage notation.
   One 1991 French report gives Au in two units on the same row.

## 7. Model-usage projection (calls; tokens still to be measured)

**No `claude -p` test was run in Phase 0.** The Claude Code CLI is not installed on this machine.
Only the copy bundled inside the desktop app exists, under a version-pinned path, and there is no
standalone login. The pipeline has to run from a terminal on the operator's own Pro login, so the
first measured call waits for that setup (see PROGRESS.md).

What can be projected now: the extract stage makes **one call per page that triage marks as a
table or log**. With the provisional heuristic triage (`carotte.stages.triage`, not yet validated):

| Report | Pages | Flagged for extraction |
|---|---:|---:|
| GM 13856 | 5 | 4 |
| GM 06922 | 6 | 4 |
| GM 35028 | 17 | 16 |
| GM 01130 | 21 | 19 |
| GM 51295 | 53 | 44 |
| GM 37630 | 48 | 46 |
| GM 08416-B | 49 | 47 |
| GM 04429 | 52 | 51 |
| GM 68585 | 124 | 121 |
| GM 56594 | 201 | 187 |
| **Total** | **575** | **539** (median 45 per report) |

The heuristic is probably over-inclusive, but this sample was picked for drill content, so most
pages really are logs or certificates. **Projection: 40 reports × ~45 pages ≈ 1,800 calls.** That
is too many for a Pro plan shared with everyday use. Phase 1 has to cut it (open problem P-1):
extract per target hole rather than per report, skip lab-certificate pages that repeat the log
assays, send typed pages with a good text layer to the local model, and use the fast model for
simple pages.

Token estimate per page call, **to be replaced by ledger numbers**: page image resized to
~1,200×1,568 px ≈ 2,500 input tokens; text layer 400–900; prompt + JSON schema ≈ 1,500; Claude
Code's own system prompt: unknown, to measure; output 1,500–4,000 tokens for a dense page.

### Update 2026-12-14: measured

Ten real calls (2 pages × 5 reports) are in `data/usage_ledger.csv`. Per page: about 19.5k input
tokens, most of them cache reads and cache writes (system prompt, schema, image), and 3.6k
(sonnet) to 8.1k (haiku, dense pages) output tokens. Four turns per call; 25–30 s per page.
Projection for 40 full reports: about 1,800 calls, 13 h of model time, $69 API-equivalent as
estimated by the CLI. This led to ADR-016 (extract per hole). Details are in PROGRESS.md.

## 8. Machine and tooling

| Tool | State |
|---|---|
| Python 3.12, uv, Node 22, Docker | installed |
| NVIDIA RTX 3050 6 GB | works (`nvidia-smi`) |
| Ollama | installed; `qwen3:4b-instruct-2507-q4_K_M` (2.5 GB) available |
| DuckDB spatial extension | installed; reads GPKG with `ST_Read` |
| Claude Code CLI (`claude` on PATH) | **missing**; needed for extraction |
| Tesseract / ocrmypdf | **missing** (needs `sudo apt`); not blocking (finding 1) |
| GDAL command-line tools | missing; not needed (DuckDB reads GPKG) |
