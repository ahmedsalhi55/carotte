"""Rows a reviewer adds because the model missed them.

Kept in their own table (`manual_rows`), so pipeline re-runs never delete them, with
method 'manual'. Depths and grades go through the same normalisation functions as machine
rows. They count as missed rows (false negatives) in the recall metric of `carotte eval`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

import duckdb

from carotte.normalize.units import DepthUnit, depth_to_m, normalize_gold
from carotte.review import ReviewError


def add_row(
    con: duckdb.DuckDBPyConnection,
    table: Literal["lithology", "assays"],
    hole_uid: str,
    page: int,
    reviewer: str,
    from_raw: str | None,
    to_raw: str | None,
    description_raw: str | None = None,
    sample_id: str | None = None,
    au_value_raw: str | None = None,
    au_unit_raw: str | None = None,
    note: str | None = None,
) -> str:
    hole = con.execute("select doc_id, depth_unit from holes where hole_uid = ?", [hole_uid]).fetchone()
    if hole is None:
        raise ReviewError(f"hole {hole_uid} not found")
    doc_id, unit = str(hole[0]), hole[1]
    du: DepthUnit | None = unit if unit in ("ft", "m") else None
    f, t = depth_to_m(from_raw, du), depth_to_m(to_raw, du)
    g = normalize_gold(au_value_raw, au_unit_raw) if table == "assays" else None
    evidence = " ".join(x for x in (from_raw, to_raw, description_raw, sample_id, au_value_raw) if x)
    rid = f"manual-{uuid.uuid4().hex[:12]}"
    con.execute(
        "insert into manual_rows values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [rid, table, hole_uid, doc_id, page, from_raw, to_raw, du, f.value, t.value, description_raw,
         sample_id, au_value_raw, au_unit_raw, g.au_gpt if g else None, g.below_detection if g else None,
         g.detection_limit_gpt if g else None, evidence or None, reviewer, datetime.now(UTC), note],
    )  # fmt: skip
    con.execute(
        "insert into edit_log values (?, ?, ?, '_row', null, ?, 'add', ?, ?, ?)",
        [str(uuid.uuid4()), table, rid, evidence, reviewer, datetime.now(UTC), note],
    )
    return rid


def manual_rows(
    con: duckdb.DuckDBPyConnection, table: Literal["lithology", "assays"], hole_uids: list[str] | None = None
) -> list[dict[str, Any]]:
    """Manual rows shaped like machine rows (method 'manual', approved, no flags)."""
    sql = "select * from manual_rows where row_table = ?"
    params: list[Any] = [table]
    if hole_uids is not None:
        sql += " and list_contains(?, hole_uid)"
        params.append(hole_uids)
    cur = con.execute(sql, params)
    cols = [d[0] for d in cur.description]
    out = []
    for r in cur.fetchall():
        d = dict(zip(cols, r, strict=True))
        d |= {
            "row_no": 10_000, "bbox": None, "legible": True, "confidence": "high", "method": "manual",
            "model": None, "extracted_at": d["added_at"], "review_status": "approved", "edited_fields": [],
            "rock_code_raw": None, "description_en": None, "description_en_model": None,
        }  # fmt: skip
        out.append(d)
    return out


def missed_count(con: duckdb.DuckDBPyConnection, hole_uids: list[str]) -> int:
    row = con.execute(
        "select count(*) from manual_rows where list_contains(?, hole_uid)", [hole_uids]
    ).fetchone()
    return int(row[0]) if row else 0
