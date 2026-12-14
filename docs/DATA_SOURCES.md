# Data sources and licences

Checked 2026-12-13. Only public sources. No internal company data is used.

| Source | URL | Licence | Used for | Redistributed? |
|---|---|---|---|---|
| SIGÉOM – Sondages (diamond drill holes) | https://www.donneesquebec.ca/recherche/dataset/sondages · file `https://gq.mines.gouv.qc.ca/documents/SIGEOM/TOUTQC/FRA/GPKG/SIGEOM_QC_Sondages_GPKG.zip` | CC-BY 4.0 (CKAN `license_id: cc-by`) | Hole matching, automatic accuracy checks, map | Derived subsets may be, with attribution |
| SIGÉOM – Document Examine (footprints) | https://www.donneesquebec.ca/recherche/dataset/document-examine · file `https://gq.mines.gouv.qc.ca/documents/SIGEOM/TOUTQC/FRA/GPKG/SIGEOM_QC_Examine_GPKG.zip` | CC-BY 4.0 | Finding reports in the AOI, titles, companies, language | Derived subsets may be, with attribution |
| EXAMINE documents (GM reports, PDF) | `https://gq.mines.gouv.qc.ca/documents/EXAMINE/<FOLDER>/` | **No open licence found.** Site footer: © Gouvernement du Québec, reproduction needs authorisation (https://www.quebec.ca/droit-auteur). Authors are the filing companies. | Local extraction only | **No.** Not committed, not in the public demo; the demo links to the official PDF instead (operator decision, ADR-006) |
| SIGÉOM WMS (regional geology and faults) | `https://servicesvectoriels.atlas.gouv.qc.ca/IDS_SGM_WMS/service.svc/get` (layers `SGM:Geologie_regionale`, `SGM:Failles_regionales`, EPSG:3857) | CC-BY 4.0, stated in the WMS capabilities ("Licence du gouvernement ouvert - Québec"), checked 2026-12-14 | Map background | Tiles cached on disk and served by the Carotte API with attribution (the WMS refuses browser requests; ADR-019) |

## Attribution text

Used in the README, the UI footer and every export's `metadata.json`
(`carotte.sources.sigeom.ATTRIBUTION`):

> Contains data from SIGÉOM, Ministère des Ressources naturelles et des Forêts du Québec,
> published on Données Québec under CC-BY 4.0.

## Politeness

`carotte.http.PoliteClient`: at most 1 request / 2 s, exponential backoff on 429/5xx and dropped
connections, resumable downloads, an on-disk cache so no URL is fetched twice, and a descriptive
User-Agent. `CONTACT_EMAIL` is added to the User-Agent once the operator sets it in `.env`.
Login pages, CAPTCHAs and terms walls raise `HardStopError`.
