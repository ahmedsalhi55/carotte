"""HTTP API for the Carotte app (local). Read endpoints, review actions, page images, export.

Run:  uv run uvicorn carotte.api.app:app --port 8000
The database is DuckDB (one writer per file). If a pipeline run holds the file, requests
answer 503 "busy" instead of waiting.
"""

from __future__ import annotations

import io
import json
import threading
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import duckdb
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from carotte import PIPELINE_VERSION, aoi
from carotte.config import Settings, get_settings
from carotte.manual import add_row, manual_rows
from carotte.pdf import render_page_png
from carotte.review import EDITABLE, ReviewError, current_rows, edit_value, set_status
from carotte.sources.examine import folder_url
from carotte.sources.sigeom import ATTRIBUTION, LICENCE
from carotte.store import connect
from carotte.telemetry import summary
from carotte.translate import lookup as lookup_translations

app = FastAPI(
    title="Carotte", version=PIPELINE_VERSION, docs_url="/api/docs", openapi_url="/api/openapi.json"
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)
_write_lock = threading.RLock()  # re-entrant: write endpoints call db(), which may init the schema


def settings() -> Settings:
    return get_settings()


_schema_ready: set[str] = set()


def _ensure_schema() -> None:
    """Create/migrate the schema once per data directory, under the write lock."""
    key = str(settings().data_dir)
    if key in _schema_ready:
        return
    with _write_lock:
        if key in _schema_ready:
            return
        try:
            connect(settings().data_dir).close()
        except duckdb.IOException as exc:
            raise HTTPException(503, "Database busy: a pipeline run is writing. Retry in a moment.") from exc
        _schema_ready.add(key)


@contextmanager
def db() -> Iterator[duckdb.DuckDBPyConnection]:
    _ensure_schema()
    try:
        con = connect(settings().data_dir, init=False)
    except duckdb.IOException as exc:
        raise HTTPException(503, "Database busy: a pipeline run is writing. Retry in a moment.") from exc
    try:
        yield con
    finally:
        con.close()


def _rows(con: duckdb.DuckDBPyConnection, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    cur = con.execute(sql, params or [])
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


def _depth_order(table: str) -> Any:
    key = "depth_m" if table == "surveys" else "from_m"

    def order(r: dict[str, Any]) -> tuple[bool, float, int, int]:
        return (r[key] is None, r[key] or 0.0, r["page"], r["row_no"])

    return order


@lru_cache(maxsize=1)
def _to_lonlat() -> Any:
    from pyproj import Transformer

    return Transformer.from_crs("EPSG:26918", "EPSG:4326", always_xy=True)


def _flags(con: duckdb.DuckDBPyConnection, table: str, ids: list[str]) -> dict[str, list[dict[str, str]]]:
    out: dict[str, list[dict[str, str]]] = {}
    if not ids:
        return out
    for r in _rows(
        con,
        "select row_id, stage, code, severity, message from flags "
        "where row_table = ? and list_contains(?, row_id) "
        "order by case severity when 'error' then 0 when 'warning' then 1 else 2 end, code",
        [table, ids],
    ):
        out.setdefault(r.pop("row_id"), []).append(r)
    return out


# --- meta -------------------------------------------------------------------------------


@app.get("/api/health")
def health() -> dict[str, Any]:
    s = settings()
    return {"ok": True, "version": PIPELINE_VERSION, "backend": s.extractor_backend}


@app.get("/api/meta")
def meta() -> dict[str, Any]:
    return {
        "version": PIPELINE_VERSION,
        "licence": LICENCE,
        "attribution": ATTRIBUTION,
        "aoi": aoi.geojson(),
        "editable": EDITABLE,
    }


@app.get("/api/summary")
def get_summary() -> dict[str, Any]:
    with db() as con:
        return summary(con)


# --- map --------------------------------------------------------------------------------


@app.get("/api/map/sigeom")
def sigeom_points() -> dict[str, Any]:
    """All SIGÉOM collars in the AOI as compact GeoJSON (for the map background layer)."""
    with db() as con:
        rows = con.execute(
            "select sigeom_id, hole_id, report, year, lon, lat, length_m from sigeom_holes"
        ).fetchall()
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [round(r[4], 6), round(r[5], 6)]},
                "properties": {"id": int(r[0]), "hole": r[1], "report": r[2], "year": r[3], "len": r[6]},
            }
            for r in rows
            if r[4] is not None and r[5] is not None
        ],
    }


@app.get("/api/holes")
def list_holes() -> list[dict[str, Any]]:
    with db() as con:
        holes = current_rows(con, "holes")
        matches = {r["hole_uid"]: r for r in _rows(con, "select * from hole_matches")}
        sig = {r["sigeom_id"]: r for r in _rows(con, "select sigeom_id, lon, lat from sigeom_holes")}
        counts = {
            r["hole_uid"]: r
            for r in _rows(
                con,
                """select hole_uid, count(*) filter (where t = 'lithology') lithology,
                          count(*) filter (where t = 'assays') assays,
                          count(*) filter (where t = 'surveys') surveys,
                          count(*) filter (where status is not null) reviewed
                   from (select 'lithology' t, row_id, hole_uid from lithology union all
                         select 'assays', row_id, hole_uid from assays union all
                         select 'surveys', row_id, hole_uid from surveys) x
                   left join reviews r on r.row_id = x.row_id
                   group by 1""",
            )
        }
        sev = {
            r["row_id"]: r
            for r in _rows(
                con,
                """select h.hole_uid row_id,
                          count(*) filter (where f.severity = 'error') errors,
                          count(*) filter (where f.severity = 'warning') warnings
                   from holes h
                   left join (select row_id, hole_uid from lithology union all
                              select row_id, hole_uid from assays union all
                              select row_id, hole_uid from surveys union all
                              select hole_uid, hole_uid from holes) x on x.hole_uid = h.hole_uid
                   left join flags f on f.row_id = x.row_id
                   group by 1""",
            )
        }
    out = []
    for h in holes:
        m = matches.get(h["hole_uid"], {})
        if m.get("canonical_uid") and m["canonical_uid"] != h["hole_uid"]:
            continue  # another spelling of the same SIGÉOM hole: shown once
        lon = lat = None
        if m.get("sigeom_id") in sig:
            lon, lat = sig[m["sigeom_id"]]["lon"], sig[m["sigeom_id"]]["lat"]
        elif h["easting"] is not None and h["grid_type"] == "utm":
            lon, lat = _to_lonlat().transform(h["easting"], h["northing"])
        c = counts.get(h["hole_uid"], {})
        e = sev.get(h["hole_uid"], {})
        n_rows = int(c.get("lithology", 0) + c.get("assays", 0) + c.get("surveys", 0))
        status = "unmatched" if not m.get("sigeom_id") else "matched"
        if e.get("errors"):
            status = "needs_review"
        out.append(
            {
                "hole_uid": h["hole_uid"], "doc_id": h["doc_id"], "hole_id": h["hole_id_raw"],
                "sigeom_hole_id": m.get("sigeom_hole_id"), "year": h["year"],
                "length_m": h["length_m"], "depth_unit": h["depth_unit"],
                "depth_unit_source": h["depth_unit_source"], "lon": lon, "lat": lat,
                "status": status, "length_check": m.get("length_check"),
                "azimuth_check": m.get("azimuth_check"), "dip_check": m.get("dip_check"),
                "rows": n_rows, "reviewed": int(c.get("reviewed", 0)),
                "errors": int(e.get("errors", 0)), "warnings": int(e.get("warnings", 0)),
                "pages": h["pages"], "model": h["model"], "method": h["method"],
                "review_status": h["review_status"],
            }
        )  # fmt: skip
    return sorted(out, key=lambda r: (r["doc_id"], r["hole_id"] or ""))


@app.get("/api/holes/{hole_uid}")
def get_hole(hole_uid: str) -> dict[str, Any]:
    with db() as con:
        rows = current_rows(con, "holes", "hole_uid = ?", [hole_uid])
        if not rows:
            raise HTTPException(404, "hole not found")
        h = rows[0]
        m = _rows(con, "select * from hole_matches where hole_uid = ?", [hole_uid])
        uids = [hole_uid] + [
            r["hole_uid"]
            for r in _rows(
                con,
                "select hole_uid from hole_matches where canonical_uid = ? and hole_uid <> ?",
                [hole_uid, hole_uid],
            )
        ]
        sig = None
        if m and m[0]["sigeom_id"] is not None:
            got = _rows(con, "select * from sigeom_holes where sigeom_id = ?", [m[0]["sigeom_id"]])
            sig = got[0] if got else None
        tables: dict[str, list[dict[str, Any]]] = {}
        interval_tables: tuple[Literal["lithology", "assays", "surveys"], ...] = (
            "lithology",
            "assays",
            "surveys",
        )
        for t in interval_tables:
            data = current_rows(con, t, "list_contains(?, hole_uid)", [uids])
            data.sort(key=_depth_order(t))
            if t == "lithology":
                tr = lookup_translations(con, [r["description_raw"] for r in data if r["description_raw"]])
                for r in data:
                    hit = tr.get(r["description_raw"]) if r["description_raw"] else None
                    r["description_en"], r["description_en_model"] = hit if hit else (None, None)
            fl = _flags(con, t, [r["row_id"] for r in data])
            for r in data:
                r["flags"] = fl.get(r["row_id"], [])
            if t in ("lithology", "assays"):
                for r in manual_rows(con, t, uids):  # rows a reviewer added (missed by the model)
                    r["flags"] = [
                        {"stage": "review", "code": "added_by_reviewer", "severity": "info",
                         "message": f"Added by {r['added_by']}: the model missed this row."}
                    ]  # fmt: skip
                    data.append(r)
                data.sort(key=_depth_order(t))
            tables[t] = data
        h["flags"] = _flags(con, "holes", uids).get(hole_uid, []) + [
            f for u in uids[1:] for f in _flags(con, "holes", [u]).get(u, [])
        ]
        h["field_provenance"] = json.loads(h["field_provenance"] or "{}")
        overrides = _rows(
            con,
            "select * from unit_overrides where doc_id = ? and hole_key = ?",
            [h["doc_id"], h["hole_key"]],
        )
        doc = _rows(con, "select doc_id, url, pages from documents where doc_id = ?", [h["doc_id"]])
        price = _rows(con, "select * from gold_prices where doc_id = ?", [h["doc_id"]])
    return {
        "hole": h, "match": m[0] if m else None, "sigeom": sig, "unit_overrides": overrides,
        "gold_price": price[0] if price else None,
        "document": doc[0] if doc else {"doc_id": h["doc_id"], "url": folder_url(h["doc_id"])},
        **tables,
    }  # fmt: skip


# --- geology base-map tiles (SIGÉOM WMS through a disk cache; see sources/wms.py) -------

_tile_client: Any = None
_tile_lock = threading.Lock()


@app.get("/api/tiles/geology/{z}/{x}/{y}.png")
def geology_tile(z: int, x: int, y: int) -> Response:
    from carotte.http import PoliteClient
    from carotte.sources import wms

    global _tile_client
    s = settings()
    cache = s.data_dir / "cache"
    path = wms.tile_path(cache, z, x, y)
    if not path.exists():
        if not wms.MIN_ZOOM <= z <= wms.MAX_ZOOM:
            raise HTTPException(404, "zoom out of range")
        with _tile_lock:
            if _tile_client is None:
                _tile_client = PoliteClient(s.user_agent, cache / "http", s.http_min_interval_s)
            try:
                wms.get_tile(_tile_client, cache, z, x, y)
            except Exception as exc:
                raise HTTPException(502, f"geology tile unavailable: {exc}") from exc
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "max-age=604800"})


# --- documents and page images (local only: scans are never redistributed, ADR-006) -----


@app.get("/api/documents")
def documents() -> list[dict[str, Any]]:
    with db() as con:
        return _rows(
            con,
            """select d.doc_id, d.url, d.pages, d.status, d.fetched_at,
                      (select count(*) from page_triage t where t.doc_id = d.doc_id
                         and t.label in ('drill_log', 'assay_table', 'collar_table', 'survey_table'))
                       as extractable,
                      (select count(*) from extractions e
                        where e.doc_id = d.doc_id and e.status = 'ok') as extracted,
                      (select count(*) from holes h where h.doc_id = d.doc_id) holes
               from documents d order by d.doc_id""",
        )


@app.get("/api/documents/{doc_id}/pages/{page}.png")
def page_image(doc_id: str, page: int, dpi: int = Query(110, ge=50, le=200)) -> Response:
    with db() as con:
        row = con.execute(
            "select local_path from documents where doc_id = ? and status = 'ok'", [doc_id]
        ).fetchone()
    if not row:
        raise HTTPException(404, "document not acquired")
    cache = settings().data_dir / "viewer" / doc_id.replace(" ", "_") / f"p{page:04d}_{dpi}.png"
    if not cache.exists():
        try:
            png, _ = render_page_png(Path(row[0]), page, dpi)
        except IndexError as exc:
            raise HTTPException(404, "page out of range") from exc
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(png)
    return FileResponse(cache, media_type="image/png", headers={"Cache-Control": "max-age=86400"})


@app.get("/api/documents/{doc_id}/pages/{page}/size")
def page_size(doc_id: str, page: int) -> dict[str, float]:
    """Page size in PDF points, to place evidence boxes (stored in points) on the image."""
    with db() as con:
        r = con.execute(
            "select width_pt, height_pt from pages where doc_id = ? and page = ?", [doc_id, page]
        ).fetchone()
        if r:
            return {"width_pt": r[0], "height_pt": r[1]}
        row = con.execute("select local_path from documents where doc_id = ?", [doc_id]).fetchone()
    if not row:
        raise HTTPException(404, "document not acquired")
    _, (w, h) = render_page_png(Path(row[0]), page, 10)
    return {"width_pt": w, "height_pt": h}


# --- review -----------------------------------------------------------------------------


class StatusIn(BaseModel):
    table: Literal["holes", "lithology", "assays", "surveys"]
    row_id: str
    status: Literal["approved", "rejected", "unreviewed"]
    reviewer: str = Field(min_length=1, max_length=80)
    note: str | None = None


class EditIn(BaseModel):
    table: Literal["holes", "lithology", "assays", "surveys"]
    row_id: str
    field: str
    value: str | None
    reviewer: str = Field(min_length=1, max_length=80)
    note: str | None = None


class UnitIn(BaseModel):
    doc_id: str
    hole_key: str
    unit: Literal["ft", "m"]
    reviewer: str = Field(min_length=1, max_length=80)
    note: str | None = None


@app.post("/api/review/status")
def review_status(body: StatusIn) -> dict[str, Any]:
    with _write_lock, db() as con:
        try:
            set_status(con, body.table, body.row_id, body.status, body.reviewer, body.note)
        except ReviewError as exc:
            raise HTTPException(400, str(exc)) from exc
    return {"ok": True}


@app.post("/api/review/edit")
def review_edit(body: EditIn) -> dict[str, Any]:
    with _write_lock, db() as con:
        try:
            edit_value(con, body.table, body.row_id, body.field, body.value, body.reviewer, body.note)
        except ReviewError as exc:
            raise HTTPException(400, str(exc)) from exc
        row = current_rows(
            con, body.table, f"{'hole_uid' if body.table == 'holes' else 'row_id'} = ?", [body.row_id]
        )
    return {"ok": True, "row": row[0] if row else None}


@app.post("/api/review/unit")
def review_unit(body: UnitIn) -> dict[str, Any]:
    """A reviewer sets the depth unit of a hole (when none is printed). Re-runs the
    document's normalize, validate and match so every depth is recomputed."""
    from carotte.stages.match import match_document
    from carotte.stages.normalize import normalize_document
    from carotte.stages.validate import validate_document

    with _write_lock, db() as con:
        con.execute(
            "insert or replace into unit_overrides values (?, ?, ?, 'reviewer', ?, ?, ?)",
            [body.doc_id, body.hole_key, body.unit, body.reviewer, datetime.now(UTC), body.note],
        )
        con.execute(
            "insert into edit_log values (gen_random_uuid()::varchar, 'holes', ?, 'depth_unit', null, ?, "
            "'edit', ?, ?, ?)",
            [f"{body.doc_id}|{body.hole_key}", body.unit, body.reviewer, datetime.now(UTC), body.note],
        )
        normalize_document(con, body.doc_id)
        validate_document(con, body.doc_id)
        match_document(con, body.doc_id)
    return {"ok": True}


class GoldPriceIn(BaseModel):
    doc_id: str
    price_per_oz: float | None = Field(default=None, gt=0, le=100_000)  # None clears it
    evidence: str | None = Field(default=None, max_length=300)
    reviewer: str = Field(min_length=1, max_length=80)
    note: str | None = None


@app.post("/api/review/gold-price")
def review_gold_price(body: GoldPriceIn) -> dict[str, Any]:
    """A reviewer enters the gold price ($ per troy ounce) a report used for assays printed as
    dollar values per ton (ADR-027), or clears it. Re-runs the report's normalize, validate, match."""
    from carotte.stages.match import match_document
    from carotte.stages.normalize import normalize_document
    from carotte.stages.validate import validate_document

    now = datetime.now(UTC)
    with _write_lock, db() as con:
        old = con.execute("select price_per_oz from gold_prices where doc_id = ?", [body.doc_id]).fetchone()
        if body.price_per_oz is None:
            con.execute("delete from gold_prices where doc_id = ?", [body.doc_id])
        else:
            con.execute(
                "insert or replace into gold_prices values (?, ?, ?, ?, ?, ?)",
                [body.doc_id, body.price_per_oz, body.evidence, body.reviewer, now, body.note],
            )
        con.execute(
            "insert into edit_log values (gen_random_uuid()::varchar, 'documents', ?, 'gold_price_per_oz', "
            "?, ?, 'edit', ?, ?, ?)",
            [body.doc_id, None if old is None else str(old[0]),
             None if body.price_per_oz is None else str(body.price_per_oz), body.reviewer, now,
             body.evidence or body.note],
        )  # fmt: skip
        normalize_document(con, body.doc_id)
        validate_document(con, body.doc_id)
        match_document(con, body.doc_id)
    return {"ok": True}


class AddRowIn(BaseModel):
    table: Literal["lithology", "assays"]
    hole_uid: str
    page: int = Field(ge=1)
    from_raw: str | None = None
    to_raw: str | None = None
    description_raw: str | None = None
    sample_id: str | None = None
    au_value_raw: str | None = None
    au_unit_raw: str | None = None
    reviewer: str = Field(min_length=1, max_length=80)
    note: str | None = None


@app.post("/api/review/add-row")
def review_add_row(body: AddRowIn) -> dict[str, Any]:
    """A row the model missed, typed by a reviewer from the page (counts against recall)."""
    with _write_lock, db() as con:
        try:
            rid = add_row(
                con, body.table, body.hole_uid, body.page, body.reviewer, body.from_raw, body.to_raw,
                body.description_raw, body.sample_id, body.au_value_raw, body.au_unit_raw, body.note,
            )  # fmt: skip
        except ReviewError as exc:
            raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "row_id": rid}


@app.get("/api/review/log")
def review_log(row_id: str | None = None, limit: int = Query(200, le=2000)) -> list[dict[str, Any]]:
    with db() as con:
        if row_id:
            return _rows(con, "select * from edit_log where row_id = ? order by edited_at desc", [row_id])
        return _rows(con, "select * from edit_log order by edited_at desc limit ?", [limit])


@app.get("/api/review/queue")
def review_queue(limit: int = Query(300, le=5000)) -> list[dict[str, Any]]:
    """Unreviewed rows that carry an error or warning, most severe first."""
    with db() as con:
        return _rows(
            con,
            """select f.row_table, f.row_id, f.doc_id, f.code, f.severity, f.message,
                      coalesce(l.hole_uid, a.hole_uid, s.hole_uid, h.hole_uid) hole_uid,
                      coalesce(l.page, a.page, s.page) page,
                      coalesce(l.evidence_text, a.evidence_text, s.evidence_text) evidence_text
               from flags f
               left join lithology l on f.row_table = 'lithology' and l.row_id = f.row_id
               left join assays a on f.row_table = 'assays' and a.row_id = f.row_id
               left join surveys s on f.row_table = 'surveys' and s.row_id = f.row_id
               left join holes h on f.row_table = 'holes' and h.hole_uid = f.row_id
               left join reviews r on r.row_table = f.row_table and r.row_id = f.row_id
               where r.status is null and f.severity in ('error', 'warning')
               order by case f.severity when 'error' then 0 else 1 end, f.doc_id, page, f.code
               limit ?""",
            [limit],
        )


# --- operations (telemetry) -------------------------------------------------------------


@app.get("/api/operations")
def operations() -> dict[str, Any]:
    s = settings()
    ledger = s.data_dir / "usage_ledger.csv"
    with db() as con:
        runs = _rows(
            con,
            """select run_id, command, status, started_at, finished_at, error,
                      round(epoch(coalesce(finished_at, now())) - epoch(started_at), 1) as seconds
               from runs order by started_at desc limit 50""",
        )
        stages = _rows(
            con,
            """select stage, count(*) docs, count(*) filter (where event = 'doc_error') errors,
                      round(avg(duration_ms)) avg_ms, round(sum(duration_ms) / 1000, 1) total_s
               from run_events where event in ('doc_done', 'doc_error') group by 1 order by 1""",
        )
        errors = _rows(
            con,
            "select ts, stage, doc_id, detail from run_events where event = 'doc_error' "
            "order by ts desc limit 20",
        )
        usage: list[dict[str, Any]] = []
        if ledger.exists():
            usage = _rows(
                con,
                f"""select backend, model, count(*) calls, count(*) filter (where not ok) failed,
                           sum(coalesce(input_tokens, 0) + coalesce(cache_read_tokens, 0)
                               + coalesce(cache_creation_tokens, 0)) input_tokens,
                           sum(coalesce(output_tokens, 0)) output_tokens,
                           round(avg(duration_s), 1) avg_s,
                           round(sum(coalesce(total_cost_usd_reported, 0)), 3) api_equivalent_usd
                    from read_csv('{ledger}', header = true, auto_detect = true)
                    group by all order by 1, 2""",
            )
    return {"summary": get_summary(), "runs": runs, "stages": stages, "errors": errors, "usage": usage}


# --- export -----------------------------------------------------------------------------


@app.post("/api/export")
def make_export(include: Literal["approved", "all"] = "all") -> Response:
    from carotte.stages.export import export_all

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = settings().data_dir / "export" / f"{stamp}_{include}"
    with _write_lock, db() as con:
        export_all(con, out, include)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(out.iterdir()):
            zf.write(f, f"carotte_{stamp}/{f.name}")
    return Response(
        buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="carotte_{stamp}_{include}.zip"'},
    )


# --- Q&A -------------------------------------------------------------------------------

_retriever_cache: dict[str, Any] = {}


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)


@app.post("/api/ask")
def ask_question(body: AskIn) -> dict[str, Any]:
    """Answer from the indexed pages (cited) or, for numbers, from the extracted tables (SQL shown)."""
    from dataclasses import asdict

    from carotte.qa.answer import ask
    from carotte.qa.index import Retriever
    from carotte.qa.llm import LlmError
    from carotte.qa.service import make_embedder, make_llm
    from carotte.qa.sql import ensure_views

    s = settings()
    with _write_lock, db() as con:
        state = con.execute(
            "select (select count(*) from qa_chunks), (select count(*) from qa_embeddings)"
        ).fetchone()
        if not state or not state[0]:
            raise HTTPException(409, "The Q&A index is empty: run `uv run carotte index` first.")
        ensure_views(con)
        key = f"{s.data_dir}|{state[0]}|{state[1]}"
        retriever = _retriever_cache.get(key)
        if retriever is None:
            _retriever_cache.clear()
            retriever = _retriever_cache.setdefault(key, Retriever(con, make_embedder(s)))
        retriever.con = con
        try:
            answer = ask(body.question.strip(), con, retriever, make_llm(s))
        except LlmError as exc:
            raise HTTPException(503, f"The answer model is not available: {exc}") from exc
    out = asdict(answer)
    out["rows"] = [
        [v if isinstance(v, int | float | str | bool) or v is None else str(v) for v in r]
        for r in out["rows"]
    ]
    return out


@app.get("/api/ask/examples")
def ask_examples() -> list[dict[str, str]]:
    path = Path("eval/qa_testset.json")
    if not path.exists():
        return []
    qs = json.loads(path.read_text(encoding="utf-8"))["questions"]
    return [{"lang": q["lang"], "question": q["question"]} for q in qs][:20]


# --- evaluation (written by `carotte eval`) ---------------------------------------------


@app.get("/api/evaluation")
def evaluation() -> dict[str, Any]:
    path = Path("eval/results.json")
    if not path.exists():
        return {"available": False}
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return {"available": True, **data}
