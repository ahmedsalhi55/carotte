"""SIGÉOM reference datasets from Données Québec (CC-BY 4.0).

Verified 2026-12-13 through the Données Québec CKAN API (package_search):
- package `sondages` (diamond drill holes), licence cc-by, publisher MRN
- package `document-examine` (EXAMINE document footprints), licence cc-by, publisher MRN
"""

from __future__ import annotations

import json
import zipfile
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from carotte.http import DownloadResult, PoliteClient
from carotte.log import get_logger

log = get_logger(__name__)

LICENCE = "CC-BY 4.0"
ATTRIBUTION = (
    "Contains data from SIGÉOM, Ministère des Ressources naturelles et des Forêts du Québec, "
    "published on Données Québec under CC-BY 4.0."
)


@dataclass(frozen=True)
class Dataset:
    key: str
    ckan_package: str
    url: str
    licence: str = LICENCE


DATASETS: dict[str, Dataset] = {
    "sondages": Dataset(
        "sondages",
        "sondages",
        "https://gq.mines.gouv.qc.ca/documents/SIGEOM/TOUTQC/FRA/GPKG/SIGEOM_QC_Sondages_GPKG.zip",
    ),
    "examine": Dataset(
        "examine",
        "document-examine",
        "https://gq.mines.gouv.qc.ca/documents/SIGEOM/TOUTQC/FRA/GPKG/SIGEOM_QC_Examine_GPKG.zip",
    ),
}


def fetch_dataset(client: PoliteClient, ds: Dataset, data_dir: Path) -> Path:
    """Download and unzip one dataset into data/refdata/<key>/. Returns the extract dir."""
    raw = data_dir / "refdata" / "raw"
    out = data_dir / "refdata" / ds.key
    zpath = raw / Path(ds.url).name
    res: DownloadResult = client.download(ds.url, zpath)
    if not out.exists() or not any(out.iterdir()):
        out.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zpath) as zf:
            for member in zf.namelist():
                target = (out / member).resolve()
                if not target.is_relative_to(out.resolve()):  # zip-slip guard
                    raise ValueError(f"unsafe path in zip: {member}")
            zf.extractall(out)
    manifest = {
        **asdict(ds),
        "sha256": res.sha256,
        "bytes": res.bytes,
        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "files": sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file()),
    }
    (out / "_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    log.info("refdata.ready", dataset=ds.key, bytes=res.bytes, cached=res.from_cache)
    return out


def load_sigeom_holes(con: duckdb.DuckDBPyConnection, data_dir: Path) -> int:
    """Load SIGÉOM drill holes inside the AOI into `sigeom_holes`, sentinels as null
    (ADR-008): dip -99, azimuth 999, year >= 9990."""
    from carotte.aoi import ENVELOPE_SQL
    from carotte.stages.normalize import hole_key

    gpkg = data_dir / "refdata" / "sondages" / "sigeom.gpkg"
    con.execute("install spatial; load spatial;")
    con.execute("delete from sigeom_holes")
    con.execute(
        f"""insert into sigeom_holes
        select NUMR_FORG_DIAMN, NUMR_ORGN_FORG, null, NUMR_RAPR,
               case when AN_FORG >= 9990 then null else AN_FORG end,
               ST_X(geom), ST_Y(geom), ESTN, NORD, FUS, ALTT,
               case when AZMT_DEPR between 1 and 360 then AZMT_DEPR % 360 end,
               case when PLON_DEPR = -99 or PLON_DEPR = 99 then null
                    else -abs(PLON_DEPR) end,
               LONG_TOTAL, CODE_PREC_LOCL, NOM_CANT_SEIGN, COMN_FORG_DIAMN
        from ST_Read('{gpkg}', layer='F5E02_FORAGE_DIAMANT')
        where ST_Intersects(geom, {ENVELOPE_SQL})"""
    )
    rows = con.execute("select sigeom_id, hole_id from sigeom_holes").fetchall()
    con.executemany(
        "update sigeom_holes set hole_key = ? where sigeom_id = ?",
        [(hole_key(h), sid) for sid, h in rows],
    )
    n = len(rows)
    log.info("sigeom.loaded", holes=n)
    return n
