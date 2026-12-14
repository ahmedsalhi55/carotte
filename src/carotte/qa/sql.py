"""Text-to-SQL over four documented, read-only views of the extracted tables.

The model sees only the view descriptions below. Its SQL is accepted only if DuckDB parses it
as exactly one SELECT, it reads only these views (or its own CTEs), and it calls none of the
functions that touch files or settings. It runs inside a transaction that is always rolled
back, with a row limit. The SQL is always shown to the user.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import duckdb

VIEWS_SQL = """
create or replace view qa_holes as
select coalesce(m.sigeom_hole_id, h.hole_id_raw) as hole_id, h.doc_id as report, h.pages[1] as page,
       h.company, h.year, h.length_m, h.length_raw, h.depth_unit, h.azimuth, h.dip,
       s.year as sigeom_year, s.length_m as sigeom_length_m, s.azimuth as sigeom_azimuth, s.dip as sigeom_dip,
       s.utm_e as easting, s.utm_n as northing, s.lon, s.lat,
       (select max(a.au_gpt) from assays a where a.hole_uid = h.hole_uid) as max_au_gpt,
       (select count(*) from assays a where a.hole_uid = h.hole_uid) as n_assays
from holes h
left join hole_matches m using (hole_uid)
left join sigeom_holes s on s.sigeom_id = m.sigeom_id
where coalesce(m.canonical_uid, h.hole_uid) = h.hole_uid;

create or replace view qa_assays as
select coalesce(m.sigeom_hole_id, h.hole_id_raw) as hole_id, a.doc_id as report, a.sample_id,
       a.from_m, a.to_m, a.au_gpt, a.below_detection, a.au_value_raw, a.au_unit_raw, a.page
from assays a
join holes h using (hole_uid)
left join hole_matches m on m.hole_uid = h.hole_uid
left join reviews r on r.row_table = 'assays' and r.row_id = a.row_id
where coalesce(r.status, '') <> 'rejected';

create or replace view qa_lithology as
select coalesce(m.sigeom_hole_id, h.hole_id_raw) as hole_id, l.doc_id as report,
       l.from_m, l.to_m, l.description_raw as description, l.page
from lithology l
join holes h using (hole_uid)
left join hole_matches m on m.hole_uid = h.hole_uid
left join reviews r on r.row_table = 'lithology' and r.row_id = l.row_id
where coalesce(r.status, '') <> 'rejected';

create or replace view qa_sigeom_holes as
select hole_id, report, year, length_m, azimuth, dip, utm_e as easting, utm_n as northing,
       lon, lat, township
from sigeom_holes;
"""

SCHEMA_DOC = """Views (DuckDB SQL). Units: metres, degrees, g/t. Dip negative = downward.
qa_holes(hole_id, report, page, company, year, length_m, length_raw, depth_unit, azimuth, dip,
         sigeom_year, sigeom_length_m, sigeom_azimuth, sigeom_dip, easting, northing, lon, lat,
         max_au_gpt, n_assays)
  -- holes extracted from the reports. year, length_m, azimuth, dip, company: as read from the report
  -- (null if not printed). sigeom_*: the government database's values for the same hole, kept
  -- separate; say which one you use. easting/northing: SIGÉOM collar, NAD83 UTM 18N metres.
qa_assays(hole_id, report, sample_id, from_m, to_m, au_gpt, below_detection, au_value_raw, au_unit_raw, page)
  -- gold assays; au_gpt is null when below detection (below_detection = true). Never treat null as 0.
qa_lithology(hole_id, report, from_m, to_m, description, page)
  -- rock descriptions as printed (English or French).
qa_sigeom_holes(hole_id, report, year, length_m, azimuth, dip, easting, northing, lon, lat, township)
  -- all 9,025 SIGÉOM drill holes in the area (government database, no assays).
Distances: sqrt((e1 - e2)^2 + (n1 - n2)^2) in metres, using easting/northing.
Select hole_id and the values the question asks about, plus `report` and `page` (for citations).
"""

ALLOWED = frozenset({"qa_holes", "qa_assays", "qa_lithology", "qa_sigeom_holes"})
_FORBIDDEN = re.compile(
    r"\b(read_\w+|glob|sniff_csv|parquet_\w+|attach|detach|copy|install|load|pragma|export|import|"
    r"call|set|reset|create|insert|update|delete|drop|alter|vacuum|checkpoint|duckdb_\w+|"
    r"current_setting|getenv|query_table|query)\s*\(?",
    re.IGNORECASE,
)
_SOURCES = re.compile(r"\b(?:from|join)\s+([a-zA-Z_][\w.]*)", re.IGNORECASE)
_CTE = re.compile(r"(?:\bwith\s+(?:recursive\s+)?|,\s*)([a-zA-Z_]\w*)\s+as\s*\(", re.IGNORECASE)
ROW_LIMIT = 200


class UnsafeSqlError(ValueError):
    pass


def ensure_views(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(VIEWS_SQL)


def check_sql(con: duckdb.DuckDBPyConnection, sql: str) -> str:
    """Return the cleaned SQL if it is one SELECT over the allowed views; raise otherwise."""
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned:
        raise UnsafeSqlError("empty SQL")
    try:
        statements = con.extract_statements(cleaned)
    except duckdb.Error as exc:
        raise UnsafeSqlError(f"does not parse: {exc}") from exc
    if len(statements) != 1:
        raise UnsafeSqlError("exactly one statement is allowed")
    if statements[0].type != duckdb.StatementType.SELECT:
        raise UnsafeSqlError(f"only SELECT is allowed, got {statements[0].type.name}")
    if m := _FORBIDDEN.search(cleaned):
        raise UnsafeSqlError(f"forbidden keyword or function: {m.group(1)}")
    ctes = {c.lower() for c in _CTE.findall(cleaned)}
    for src in _SOURCES.findall(cleaned):
        if src.lower() not in ALLOWED and src.lower() not in ctes:
            raise UnsafeSqlError(f"table {src!r} is not one of the Q&A views")
    return cleaned


@dataclass
class SqlResult:
    sql: str
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool


def run_sql(con: duckdb.DuckDBPyConnection, sql: str) -> SqlResult:
    safe = check_sql(con, sql)
    con.begin()
    try:
        cur = con.execute(f"select * from ({safe}) as q limit {ROW_LIMIT + 1}")
        cols = [d[0] for d in cur.description]
        rows = [list(r) for r in cur.fetchall()]
    finally:
        con.rollback()
    return SqlResult(safe, cols, rows[:ROW_LIMIT], len(rows) > ROW_LIMIT)


_SIMPLE_AGG = re.compile(
    r"^\s*select\s+(?P<select>.+?)\s+from\s+(?P<view>qa_\w+)(?P<where>\s+where\s+.+?)?\s*$",
    re.IGNORECASE | re.DOTALL,
)
_COMPLEX = re.compile(r"\b(join|group\s+by|union|with|having|order\s+by|limit)\b", re.IGNORECASE)


def provenance_sql(sql: str) -> str | None:
    """For a simple aggregate over one view (e.g. COUNT(*) ... WHERE ...), the query listing the
    report pages behind it: same view, same filter. None when the query is not that simple."""
    m = _SIMPLE_AGG.match(sql.strip().rstrip(";"))
    if not m or _COMPLEX.search(sql) or m.group("view").lower() not in ALLOWED:
        return None
    return (
        f"select distinct report, page from {m.group('view')}{m.group('where') or ''} order by report, page"
    )
