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

create table if not exists page_triage (
    doc_id        varchar not null,
    page          integer not null,      -- 1-based
    label         varchar not null,
    confident     boolean not null,
    method        varchar not null,      -- heuristic-v1 | ollama:<model>
    scores        json,
    reasons       varchar,
    n_chars       integer,
    primary key (doc_id, page)
);

create table if not exists pages (
    doc_id        varchar not null,
    page          integer not null,
    width_pt      double,
    height_pt     double,
    dpi           integer,
    png_path      varchar,
    png_sha256    varchar,
    text          varchar,
    text_source   varchar,               -- pdf_text_layer | none
    n_words       integer,
    text_quality  double,                -- share of clean tokens, 0..1
    primary key (doc_id, page)
);

create table if not exists page_words (
    doc_id        varchar not null,
    page          integer not null,
    word_no       integer not null,
    x0 double, y0 double, x1 double, y1 double,  -- PDF points, origin top-left
    word          varchar,
    block_no      integer,
    line_no       integer,
    primary key (doc_id, page, word_no)
);

create table if not exists extractions (
    doc_id         varchar not null,
    page           integer not null,
    backend        varchar not null,
    model          varchar not null,
    prompt_version varchar not null,
    cache_key      varchar not null,
    status         varchar not null,     -- ok | invalid | error
    payload        json,                 -- validated PageExtraction (raw strings)
    error          varchar,
    from_cache     boolean,
    extracted_at   timestamptz,
    primary key (doc_id, page, prompt_version, model)
);
"""


def connect(data_dir: Path, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    data_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(data_dir / "carotte.duckdb"), read_only=read_only)
    if not read_only:
        con.execute(SCHEMA)
    return con
