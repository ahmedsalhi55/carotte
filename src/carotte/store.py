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

-- Normalised tables. Units: metres, degrees, g/t. Raw strings are kept next to values.
-- Row ids are deterministic (doc, page, table, row number), so a re-run updates the same
-- rows and human reviews/edits (separate tables below) are never lost.

create table if not exists holes (
    hole_uid        varchar primary key,     -- sha1(doc_id|hole_key)[:16]
    doc_id          varchar not null,
    hole_key        varchar not null,        -- separator-free key, e.g. 'UB190'
    hole_id_raw     varchar,
    hole_id_norm    varchar,
    company         varchar,
    year            integer,
    easting         double,
    northing        double,
    easting_raw     varchar,
    northing_raw    varchar,
    crs_raw         varchar,
    grid_type       varchar,                 -- utm | mtm | latlon | local_mine_grid | unknown
    coords_source   varchar,                 -- report | sigeom | null
    elevation       double,
    azimuth         double,
    dip             double,
    length_m        double,
    length_raw      varchar,
    depth_unit      varchar,                 -- ft | m | null
    depth_unit_source varchar,               -- page | hole | report | sigeom_length | none
    pages           integer[],
    field_provenance json,                   -- {field: {page, evidence_text, confidence}}
    method          varchar,
    model           varchar,
    normalized_at   timestamptz
);

create table if not exists lithology (
    row_id          varchar primary key,
    hole_uid        varchar not null,
    doc_id          varchar not null,
    page            integer not null,
    row_no          integer not null,
    from_m          double,
    to_m            double,
    from_raw        varchar,
    to_raw          varchar,
    depth_unit      varchar,
    rock_code_raw   varchar,
    description_raw varchar,
    description_en  varchar,                 -- machine translation, labelled in the UI
    description_en_model varchar,
    evidence_text   varchar,
    bbox            double[],                -- PDF points x0, y0, x1, y1 (null if not located)
    legible         boolean,
    confidence      varchar,
    method          varchar,
    model           varchar,
    extracted_at    timestamptz
);

create table if not exists assays (
    row_id          varchar primary key,
    hole_uid        varchar not null,
    doc_id          varchar not null,
    page            integer not null,
    row_no          integer not null,
    sample_id       varchar,
    from_m          double,
    to_m            double,
    from_raw        varchar,
    to_raw          varchar,
    depth_unit      varchar,
    au_value_raw    varchar,
    au_unit_raw     varchar,
    au_gpt          double,
    below_detection boolean,
    detection_limit_gpt double,
    evidence_text   varchar,
    bbox            double[],
    legible         boolean,
    confidence      varchar,
    method          varchar,
    model           varchar,
    extracted_at    timestamptz
);

create table if not exists surveys (
    row_id          varchar primary key,
    hole_uid        varchar not null,
    doc_id          varchar not null,
    page            integer not null,
    row_no          integer not null,
    depth_m         double,
    depth_raw       varchar,
    azimuth         double,
    azimuth_raw     varchar,
    dip             double,
    dip_raw         varchar,
    depth_unit      varchar,
    evidence_text   varchar,
    bbox            double[],
    legible         boolean,
    confidence      varchar,
    method          varchar,
    model           varchar,
    extracted_at    timestamptz
);

-- One row per problem found. Each stage replaces only its own flags.
create table if not exists flags (
    doc_id          varchar not null,
    row_table       varchar not null,        -- holes | lithology | assays | surveys
    row_id          varchar not null,        -- hole_uid for holes
    stage           varchar not null,        -- normalize | validate | match
    code            varchar not null,
    severity        varchar not null,        -- info | warning | error
    message         varchar
);

-- Links between extracted holes and SIGÉOM records, with the automatic checks.
create table if not exists hole_matches (
    hole_uid        varchar primary key,
    sigeom_id       double,                  -- NUMR_FORG_DIAMN
    sigeom_hole_id  varchar,
    method          varchar,                 -- exact_key | suffix_key | none
    length_sigeom_m double,
    length_diff_pct double,
    azimuth_sigeom  double,
    azimuth_diff    double,
    dip_sigeom      double,
    dip_diff        double,
    length_check    varchar,                 -- pass | fail | n/a | excluded
    azimuth_check   varchar,
    dip_check       varchar,
    matched_at      timestamptz
);

-- Human review. Never touched by pipeline re-runs.
create table if not exists reviews (
    row_table       varchar not null,
    row_id          varchar not null,
    status          varchar not null,        -- approved | edited | rejected
    reviewer        varchar not null,
    reviewed_at     timestamptz not null,
    primary key (row_table, row_id)
);

create table if not exists edit_log (
    edit_id         varchar primary key,
    row_table       varchar not null,
    row_id          varchar not null,
    field           varchar not null,
    old_value       varchar,
    new_value       varchar,
    action          varchar not null,        -- approve | edit | reject | revert
    editor          varchar not null,
    edited_at       timestamptz not null,
    note            varchar
);

-- Telemetry: every pipeline run and stage, stored locally. Nothing is sent anywhere.
create table if not exists runs (
    run_id          varchar primary key,
    command         varchar not null,
    args            json,
    pipeline_version varchar,
    started_at      timestamptz not null,
    finished_at     timestamptz,
    status          varchar,                 -- running | ok | error | stopped
    error           varchar,
    host            varchar
);

create table if not exists run_events (
    run_id          varchar not null,
    ts              timestamptz not null,
    stage           varchar not null,
    doc_id          varchar,
    page            integer,
    event           varchar not null,        -- e.g. page_done, doc_error, call
    duration_ms     double,
    detail          json
);
"""


def connect(data_dir: Path, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    data_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(data_dir / "carotte.duckdb"), read_only=read_only)
    if not read_only:
        con.execute(SCHEMA)
    return con
