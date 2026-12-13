"""Human review: approve, edit or reject rows. Nothing here is touched by pipeline re-runs.

- `reviews` holds the current status of a row (approved | edited | rejected).
- `edit_log` is append-only: every action, with old value, new value, who and when.
- Edited values are applied on top of the machine values when rows are read
  (`current_rows`), so re-running normalize never loses a correction.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

import duckdb

Table = Literal["holes", "lithology", "assays", "surveys"]
KEY = {"holes": "hole_uid", "lithology": "row_id", "assays": "row_id", "surveys": "row_id"}

# Fields a reviewer may change, with the SQL type used to store the corrected value.
EDITABLE: dict[str, dict[str, str]] = {
    "holes": {
        "hole_id_norm": "varchar", "easting": "double", "northing": "double",
        "elevation": "double", "azimuth": "double", "dip": "double", "length_m": "double",
        "year": "integer", "company": "varchar", "grid_type": "varchar",
    },
    "lithology": {
        "from_m": "double", "to_m": "double", "rock_code_raw": "varchar",
        "description_raw": "varchar",
    },
    "assays": {
        "sample_id": "varchar", "from_m": "double", "to_m": "double", "au_gpt": "double",
        "below_detection": "boolean",
    },
    "surveys": {"depth_m": "double", "azimuth": "double", "dip": "double"},
}  # fmt: skip


class ReviewError(ValueError):
    pass


def _check(table: str, field: str | None = None) -> None:
    if table not in KEY:
        raise ReviewError(f"unknown table {table!r}")
    if field is not None and field not in EDITABLE[table]:
        raise ReviewError(f"{table}.{field} cannot be edited")


def _exists(con: duckdb.DuckDBPyConnection, table: str, row_id: str) -> Any:
    row = con.execute(f"select * from {table} where {KEY[table]} = ?", [row_id]).fetchone()
    if row is None:
        raise ReviewError(f"{table} row {row_id} not found")
    return row


def _log(
    con: duckdb.DuckDBPyConnection, table: str, row_id: str, field: str, old: object, new: object,
    action: str, editor: str, note: str | None,
) -> None:  # fmt: skip
    con.execute(
        "insert into edit_log values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [str(uuid.uuid4()), table, row_id, field,
         None if old is None else str(old), None if new is None else str(new),
         action, editor, datetime.now(UTC), note],
    )  # fmt: skip


def set_status(
    con: duckdb.DuckDBPyConnection, table: Table, row_id: str,
    status: Literal["approved", "rejected", "unreviewed"], reviewer: str, note: str | None = None,
) -> None:  # fmt: skip
    _check(table)
    _exists(con, table, row_id)
    prev = con.execute(
        "select status from reviews where row_table = ? and row_id = ?", [table, row_id]
    ).fetchone()
    if status == "unreviewed":
        con.execute("delete from reviews where row_table = ? and row_id = ?", [table, row_id])
    else:
        con.execute(
            "insert or replace into reviews values (?, ?, ?, ?, ?)",
            [table, row_id, status, reviewer, datetime.now(UTC)],
        )
    action = {"approved": "approve", "rejected": "reject", "unreviewed": "revert"}[status]
    _log(con, table, row_id, "_status", prev[0] if prev else "unreviewed", status, action, reviewer, note)


def edit_value(
    con: duckdb.DuckDBPyConnection, table: Table, row_id: str, field: str, new_value: str | None,
    editor: str, note: str | None = None,
) -> None:  # fmt: skip
    """Record a correction. The original machine value stays in the table and in the log."""
    _check(table, field)
    _exists(con, table, row_id)
    sql_type = EDITABLE[table][field]
    if new_value is not None and sql_type != "varchar":
        try:
            con.execute(f"select cast(? as {sql_type})", [new_value]).fetchone()
        except duckdb.Error as exc:
            raise ReviewError(f"{new_value!r} is not a valid {sql_type} for {field}") from exc
    current = current_rows(con, table, where=f"{KEY[table]} = ?", params=[row_id])
    old = current[0].get(field) if current else None
    _log(con, table, row_id, field, old, new_value, "edit", editor, note)
    con.execute(
        "insert or replace into reviews values (?, ?, 'edited', ?, ?)",
        [table, row_id, editor, datetime.now(UTC)],
    )


def current_rows(
    con: duckdb.DuckDBPyConnection, table: Table, where: str = "true", params: list[Any] | None = None
) -> list[dict[str, Any]]:
    """Rows with the latest human edit applied to each field, plus review_status and the
    list of edited fields. `where` is a trusted SQL fragment written in this codebase."""
    _check(table)
    key = KEY[table]
    cur = con.execute(f"select * from {table} where {where}", params or [])
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
    if not rows:
        return rows
    ids = [r[key] for r in rows]
    edits = con.execute(
        """select row_id, field, new_value from (
               select row_id, field, new_value,
                      row_number() over (partition by row_id, field order by edited_at desc) as n
               from edit_log where row_table = ? and action = 'edit' and list_contains(?, row_id))
           where n = 1""",
        [table, ids],
    ).fetchall()
    status = dict(
        con.execute(
            "select row_id, status from reviews where row_table = ? and list_contains(?, row_id)",
            [table, ids],
        ).fetchall()
    )
    by_row: dict[str, dict[str, str | None]] = {}
    for rid, field, val in edits:
        by_row.setdefault(rid, {})[field] = val
    for r in rows:
        changed = by_row.get(r[key], {})
        for field, val in changed.items():
            r[field] = _cast(val, EDITABLE[table].get(field, "varchar"))
        r["edited_fields"] = sorted(changed)
        r["review_status"] = status.get(r[key], "unreviewed")
    return rows


def _cast(value: str | None, sql_type: str) -> Any:
    if value is None:
        return None
    if sql_type == "double":
        return float(value)
    if sql_type == "integer":
        return int(value)
    if sql_type == "boolean":
        return value.strip().lower() in ("true", "1", "yes")
    return value
