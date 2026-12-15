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
    canonical_uid   varchar,                 -- first extracted hole linked to the same record
    sigeom_id       double,                  -- NUMR_FORG_DIAMN
    sigeom_hole_id  varchar,
    method          varchar,                 -- exact_key | core_size | suffix_key | none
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

-- Hole-level depth unit when none is printed: proposed by the match stage from the
-- SIGÉOM length (source 'sigeom_length') or set by a reviewer (source 'reviewer').
create table if not exists unit_overrides (
    doc_id          varchar not null,
    hole_key        varchar not null,
    unit            varchar not null,        -- ft | m
    source          varchar not null,        -- sigeom_length | reviewer
    set_by          varchar,
    set_at          timestamptz,
    note            varchar,
    primary key (doc_id, hole_key, source)
);

-- Outputs of a second backend run by `carotte bench-extract`, kept apart from `extractions`
-- so normalize never mixes backends (results in eval/local_backend.json).
create table if not exists bench_extractions (
    doc_id          varchar not null,
    page            integer not null,
    backend         varchar not null,
    model           varchar not null,
    prompt_version  varchar not null,
    status          varchar not null,        -- ok | invalid | error
    payload         json,
    error           varchar,
    seconds         double,
    run_at          timestamptz,
    primary key (doc_id, page, backend, model, prompt_version)
);

-- Gold price ($ per troy ounce) a report used for assays printed as dollar values per ton.
-- Set by a reviewer from the report's text (ADR-027); never assumed.
create table if not exists gold_prices (
    doc_id          varchar primary key,
    price_per_oz    double not null,
    evidence        varchar,                 -- where it is printed, e.g. "p. 2: gold at $35.00"
    set_by          varchar not null,
    set_at          timestamptz,
    note            varchar
);

-- SIGÉOM drill holes inside the AOI (loaded by `carotte refdata`), sentinels as null.
create table if not exists sigeom_holes (
    sigeom_id       double primary key,      -- NUMR_FORG_DIAMN
    hole_id         varchar,                 -- NUMR_ORGN_FORG
    hole_key        varchar,
    report          varchar,                 -- NUMR_RAPR, e.g. 'GM 08416-B'
    year            integer,
    lon             double,
    lat             double,
    utm_e           double,
    utm_n           double,
    utm_zone        integer,
    elevation       double,
    azimuth         double,
    dip             double,
    length_m        double,
    location_precision varchar,              -- 0 undetermined, 1 low, 2 medium, 3 high
    township        varchar,
    comment         varchar
);

-- Rows a reviewer added because the model missed them (carotte/manual.py).
create table if not exists manual_rows (
    row_id          varchar primary key,
    row_table       varchar not null,        -- lithology | assays
    hole_uid        varchar not null,
    doc_id          varchar not null,
    page            integer not null,
    from_raw        varchar,
    to_raw          varchar,
    depth_unit      varchar,
    from_m          double,
    to_m            double,
    description_raw varchar,
    sample_id       varchar,
    au_value_raw    varchar,
    au_unit_raw     varchar,
    au_gpt          double,
    below_detection boolean,
    detection_limit_gpt double,
    evidence_text   varchar,
    added_by        varchar not null,
    added_at        timestamptz not null,
    note            varchar
);

-- Machine translations of descriptions, cached by source text and model (carotte/translate.py).
create table if not exists translations (
    source_hash varchar not null,
    target_lang varchar not null,
    model       varchar not null,
    source_text varchar,
    translated  varchar,
    created_at  timestamptz,
    primary key (source_hash, target_lang, model)
);

-- Gold-set holes for evaluation (carotte/evaluation.py).
create table if not exists gold_holes (
    hole_uid     varchar primary key,
    era          varchar,
    scan_quality varchar,
    language     varchar,
    selected_at  timestamptz,
    note         varchar
);

-- Q&A index (carotte/qa): page text chunks and their embeddings.
create table if not exists qa_chunks (
    chunk_id    varchar primary key,         -- doc_id|page|chunk_no
    doc_id      varchar not null,
    page        integer not null,
    chunk_no    integer not null,
    text        varchar not null,
    lang        varchar
);

create table if not exists qa_embeddings (
    chunk_id    varchar not null,
    model       varchar not null,
    vec         float[] not null,
    primary key (chunk_id, model)
);

-- Pages chosen for extraction (carotte select, ADR-016).
create table if not exists extract_queue (
    doc_id      varchar not null,
    page        integer not null,
    hole_key    varchar,
    reason      varchar,                 -- hole_pages | no_id_found
    primary key (doc_id, page)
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


# Ordered, append-only list of changes to tables that already exist in older databases.
# `SCHEMA` creates missing tables; migrations alter existing ones. Never edit a migration
# that has shipped: add a new one.
MIGRATIONS: list[tuple[int, str]] = [
    (1, "alter table hole_matches add column if not exists canonical_uid varchar"),
    (2, "alter table flags add column if not exists doc_id varchar"),
]


def migrate(con: duckdb.DuckDBPyConnection) -> list[int]:
    con.execute(
        "create table if not exists schema_migrations "
        "(version integer primary key, applied_at timestamptz default current_timestamp)"
    )
    done = {int(r[0]) for r in con.execute("select version from schema_migrations").fetchall()}
    applied = []
    for version, sql in MIGRATIONS:
        if version in done:
            continue
        con.execute(sql)
        con.execute("insert into schema_migrations (version) values (?)", [version])
        applied.append(version)
    return applied


def init_schema(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(SCHEMA)
    migrate(con)


def connect(data_dir: Path, read_only: bool = False, init: bool = True) -> duckdb.DuckDBPyConnection:
    """Open the store. `init=False` skips schema creation (the API initialises once at startup:
    concurrent `create table if not exists` on a missing table conflicts in DuckDB)."""
    data_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(data_dir / "carotte.duckdb"), read_only=read_only)
    if init and not read_only:
        init_schema(con)
    return con
