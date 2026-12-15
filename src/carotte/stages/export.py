"""Stage 9, export: modelling-software-friendly files (CLAUDE.md section 5, Export).

collar.csv, survey.csv, lithology.csv, assay.csv  (metres, degrees, g/t; one hole_id per hole)
collars.gpkg                                       (EPSG:26918 points, for holes with UTM collars)
metadata.json                                      (CRS, units, licence, pipeline version, filter)

hole_id is "<report>_<hole>", e.g. "GM08416B_S-2-9": unique across reports and traceable.
Two extracted spellings of the same SIGÉOM hole are exported as one hole (canonical id).
Human edits are applied; rejected rows are left out unless `include` is "all".
"""

from __future__ import annotations

import csv
import json
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import duckdb

from carotte import PIPELINE_VERSION
from carotte.log import get_logger
from carotte.manual import manual_rows
from carotte.review import current_rows
from carotte.sources.sigeom import ATTRIBUTION, LICENCE
from carotte.translate import lookup as lookup_translations

log = get_logger(__name__)
Include = Literal["approved", "all"]

PROVENANCE = ["doc_id", "page", "evidence_text", "confidence", "method", "model", "review_status", "flags"]

COLUMNS = {
    "collar": ["hole_id", "easting", "northing", "elevation", "azimuth", "dip", "length_m", "crs",
               "coords_source", "grid_type", "easting_raw", "northing_raw", "year", "company",
               "sigeom_id", "sigeom_hole_id", "length_check", "doc_id", "pages", "review_status",
               "flags"],
    "survey": ["hole_id", "depth_m", "azimuth", "dip", "depth_raw", "dip_raw", *PROVENANCE],
    "lithology": ["hole_id", "from_m", "to_m", "rock_code_raw", "description_raw", "description_en",
                  "description_en_model",
                  "from_raw", "to_raw", "depth_unit", *PROVENANCE],
    "assay": ["hole_id", "sample_id", "from_m", "to_m", "au_gpt", "below_detection",
              "detection_limit_gpt", "au_value_raw", "au_unit_raw", "from_raw", "to_raw",
              "depth_unit", *PROVENANCE],
}  # fmt: skip


def export_id(doc_id: str, hole: str) -> str:
    return f"{doc_id.replace(' ', '').replace('-', '')}_{hole}"


def _flags_by_row(con: duckdb.DuckDBPyConnection) -> dict[str, str]:
    return {
        str(r[0]): str(r[1])
        for r in con.execute(
            "select row_id, string_agg(distinct code, ';' order by code) from flags group by row_id"
        ).fetchall()
    }


def _keep(row: dict[str, Any], include: Include) -> bool:
    status = row.get("review_status", "unreviewed")
    return status in ("approved", "edited") if include == "approved" else True


def _fmt(v: Any) -> Any:
    if isinstance(v, float):
        return f"{v:.4f}".rstrip("0").rstrip(".")
    if isinstance(v, list):
        return ";".join(str(x) for x in v)
    return "" if v is None else v


def _write_csv(path: Path, columns: list[str], rows: Iterable[dict[str, Any]]) -> int:
    n = 0
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(columns)
        for r in rows:
            w.writerow([_fmt(r.get(c)) for c in columns])
            n += 1
    return n


def export_all(
    con: duckdb.DuckDBPyConnection, out_dir: Path, include: Include = "all",
    doc_ids: list[str] | None = None,
) -> dict[str, Any]:  # fmt: skip
    out_dir.mkdir(parents=True, exist_ok=True)
    flags = _flags_by_row(con)
    where = "true" if not doc_ids else "list_contains(?, doc_id)"
    params: list[Any] = [] if not doc_ids else [doc_ids]

    holes = current_rows(con, "holes", where, params)
    matches = {
        str(r[0]): r
        for r in con.execute(
            "select hole_uid, canonical_uid, sigeom_id, sigeom_hole_id, length_check from hole_matches"
        ).fetchall()
    }
    # canonical hole per extracted hole, and its export id
    canon: dict[str, str] = {}
    hid: dict[str, str] = {}
    for h in holes:
        m = matches.get(h["hole_uid"])
        canon[h["hole_uid"]] = str(m[1]) if m and m[1] else h["hole_uid"]
    by_uid = {h["hole_uid"]: h for h in holes}
    for h in holes:
        c = by_uid.get(canon[h["hole_uid"]], h)
        m = matches.get(c["hole_uid"])
        name = str(m[3]) if m and m[3] else (c["hole_id_norm"] or c["hole_key"])
        hid[h["hole_uid"]] = export_id(c["doc_id"], name)

    collars = []
    for h in holes:
        if canon[h["hole_uid"]] != h["hole_uid"] or not _keep(h, include):
            continue
        m = matches.get(h["hole_uid"])
        crs = "EPSG:26918" if h["coords_source"] == "sigeom" or h["grid_type"] == "utm" else h["grid_type"]
        collars.append(h | {
            "hole_id": hid[h["hole_uid"]], "crs": crs if h["easting"] is not None else "",
            "sigeom_id": int(m[2]) if m and m[2] else None, "sigeom_hole_id": m[3] if m else None,
            "length_check": m[4] if m else None, "flags": flags.get(h["hole_uid"], ""),
        })  # fmt: skip

    def interval_rows(table: Literal["lithology", "assays", "surveys"]) -> list[dict[str, Any]]:
        rows = current_rows(con, table, where, params)
        if table == "lithology":
            tr = lookup_translations(con, [r["description_raw"] for r in rows if r["description_raw"]])
            for r in rows:
                hit = tr.get(r["description_raw"]) if r["description_raw"] else None
                r["description_en"], r["description_en_model"] = hit if hit else (None, None)
        if table in ("lithology", "assays"):
            rows += manual_rows(con, table, list(hid))  # rows a reviewer added
        out = []
        for r in rows:
            if not _keep(r, include) or r["hole_uid"] not in hid:
                continue
            out.append(r | {"hole_id": hid[r["hole_uid"]], "flags": flags.get(r["row_id"], "")})
        key = "depth_m" if table == "surveys" else "from_m"
        out.sort(key=lambda r: (r["hole_id"], r[key] is None, r[key] or 0.0, r["page"], r["row_no"]))
        return out

    counts = {
        "collar": _write_csv(out_dir / "collar.csv", COLUMNS["collar"], collars),
        "survey": _write_csv(out_dir / "survey.csv", COLUMNS["survey"], interval_rows("surveys")),
        "lithology": _write_csv(out_dir / "lithology.csv", COLUMNS["lithology"], interval_rows("lithology")),
        "assay": _write_csv(out_dir / "assay.csv", COLUMNS["assay"], interval_rows("assays")),
    }
    gpkg = _write_gpkg(con, out_dir / "collars.gpkg", collars)
    meta = {
        "generator": "Carotte",
        "pipeline_version": PIPELINE_VERSION,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "review_filter": "approved and edited rows only" if include == "approved" else "all rows",
        "rows": counts,
        "collars_in_geopackage": gpkg,
        "units": {"depth": "m", "length": "m", "angles": "degrees", "au": "g/t"},
        "conventions": {
            "dip": "negative = downward",
            "azimuth": "degrees clockwise from north, 0-360",
            "below_detection": "au_gpt is empty, below_detection=true, detection_limit_gpt if printed",
            "oz_per_ton": "troy ounces per short ton x 34.2857 = g/t",
            "dollar_values": "assays printed as dollars per ton have au_gpt only for reports listed in "
            "gold_prices (price per troy ounce confirmed by a reviewer); others keep au_gpt empty",
        },
        "gold_prices": [
            {"doc_id": r[0], "price_per_oz": r[1], "evidence": r[2], "set_by": r[3]}
            for r in con.execute(
                "select doc_id, price_per_oz, evidence, set_by from gold_prices order by doc_id"
            ).fetchall()
        ],
        "crs": {
            "collar.csv easting/northing": "EPSG:26918 (NAD83 / UTM 18N) when crs says so; "
            "local mine grid values are never converted and are left in easting_raw/northing_raw",
            "collars.gpkg": "EPSG:26918",
        },
        "provenance": "Each row has doc_id, page and evidence_text (the printed row). "
        "Source documents: EXAMINE, https://gq.mines.gouv.qc.ca/documents/EXAMINE/<report>/",
        "licence": {
            "sigeom": f"{LICENCE}. {ATTRIBUTION}",
            "reports": "Values were read from public GM statutory reports (EXAMINE). The scans are "
            "not open-licensed and are not included in this export.",
        },
        "flags": "Codes in the `flags` column (e.g. from_not_less_than_to, au_dollar_value); "
        "the app shows each flag's message next to the row.",
        "translations": "description_en is a machine translation of description_raw by the local model "
        "named in description_en_model. The original text in description_raw is the reference.",
    }
    (out_dir / "metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("export.done", out=str(out_dir), include=include, **counts)
    return meta


def _write_gpkg(con: duckdb.DuckDBPyConnection, path: Path, collars: list[dict[str, Any]]) -> int:
    pts = [c for c in collars if c["crs"] == "EPSG:26918" and c["easting"] and c["northing"]]
    path.unlink(missing_ok=True)
    if not pts:
        return 0
    con.execute("install spatial; load spatial; set geometry_always_xy = true;")
    con.execute(
        "create or replace temp table _collars (hole_id varchar, easting double, northing double, "
        "elevation double, azimuth double, dip double, length_m double, doc_id varchar, "
        "coords_source varchar, review_status varchar)"
    )
    con.executemany(
        "insert into _collars values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [[c["hole_id"], c["easting"], c["northing"], c["elevation"], c["azimuth"], c["dip"],
          c["length_m"], c["doc_id"], c["coords_source"], c["review_status"]] for c in pts],
    )  # fmt: skip
    con.execute(
        f"""copy (select * exclude (easting, northing), easting, northing,
                         ST_Point(easting, northing) as geom from _collars)
            to '{path}' with (format gdal, driver 'GPKG', srs 'EPSG:26918', layer_name 'collars')"""
    )
    return len(pts)
