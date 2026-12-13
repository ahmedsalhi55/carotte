"""Schema creation and migrations."""

from __future__ import annotations

import duckdb

from carotte.store import MIGRATIONS, init_schema, migrate


def test_init_schema_twice_is_safe() -> None:
    con = duckdb.connect()
    init_schema(con)
    init_schema(con)
    versions = [r[0] for r in con.execute("select version from schema_migrations order by 1").fetchall()]
    assert versions == [v for v, _ in MIGRATIONS]


def test_old_database_gets_new_column() -> None:
    con = duckdb.connect()
    con.execute("create table hole_matches (hole_uid varchar primary key, method varchar)")
    con.execute("create table flags (row_table varchar, row_id varchar)")
    assert migrate(con) == [v for v, _ in MIGRATIONS]
    cols = {r[0] for r in con.execute("describe hole_matches").fetchall()}
    assert "canonical_uid" in cols
