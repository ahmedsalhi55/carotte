"""DuckDB store: the single source of truth at data/carotte.duckdb.

Tables are created here so every stage sees the same schema. Stages write status
rows so that each one is idempotent and resumable.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

SCHEMA = """
create table if not exists documents (
    doc_id        varchar primary key,   -- 'GM 08416-B' (SIGÉOM spelling)
    url           varchar,
    local_path    varchar,
    sha256        varchar,
    bytes         bigint,
    pages         integer,
    licence       varchar,
    fetched_at    timestamptz,
    status        varchar not null,      -- ok | skipped | error
    error         varchar
);
"""


def connect(data_dir: Path, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    data_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(data_dir / "carotte.duckdb"), read_only=read_only)
    if not read_only:
        con.execute(SCHEMA)
    return con
