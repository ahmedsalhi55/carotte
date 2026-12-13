"""Stage 1, acquire: download main GM report PDFs politely and record a manifest.

Idempotent: a document already marked `ok` with its file on disk is not fetched again.
A failure on one document is recorded and the run continues.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from carotte.http import HardStopError, PoliteClient
from carotte.log import get_logger
from carotte.pdf import page_count
from carotte.sources import examine

log = get_logger(__name__)

DOCUMENT_LICENCE = (
    "Not open-licensed: © Gouvernement du Québec / original authors. Downloaded for local "
    "analysis; not redistributed. See docs/DATA_SOURCES.md."
)
MAX_MAIN_PDF_BYTES = 150 * 1024**2


@dataclass(frozen=True)
class AcquireResult:
    doc_id: str
    status: str
    error: str = ""


def _already_done(con: duckdb.DuckDBPyConnection, doc_id: str) -> bool:
    row = con.execute(
        "select local_path from documents where doc_id = ? and status = 'ok'", [doc_id]
    ).fetchone()
    return bool(row and row[0] and Path(row[0]).exists())


def _record(con: duckdb.DuckDBPyConnection, **values: object) -> None:
    cols = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    con.execute(
        f"insert or replace into documents ({cols}) values ({marks})", list(values.values())
    )


def acquire_one(
    client: PoliteClient, con: duckdb.DuckDBPyConnection, doc_id: str, data_dir: Path
) -> AcquireResult:
    doc_id = examine.normalize_doc_id(doc_id)
    if _already_done(con, doc_id):
        return AcquireResult(doc_id, "cached")
    try:
        files = examine.list_files(client, doc_id)
        main = examine.main_report(files, doc_id)
        if main is None:
            raise FileNotFoundError(f"no main report PDF in {examine.folder_url(doc_id)}")
        if main.approx_bytes > MAX_MAIN_PDF_BYTES:
            _record(
                con,
                doc_id=doc_id,
                url=main.url,
                status="skipped",
                error=f"main PDF ~{main.approx_bytes // 1024**2} MB > limit",
            )
            return AcquireResult(doc_id, "skipped", "too large")
        dest = data_dir / "acquire" / examine.folder_name(doc_id) / main.name
        res = client.download(main.url, dest)
        pages = page_count(dest)
        _record(
            con,
            doc_id=doc_id,
            url=main.url,
            local_path=str(dest),
            sha256=res.sha256,
            bytes=res.bytes,
            pages=pages,
            licence=DOCUMENT_LICENCE,
            fetched_at=datetime.now(UTC),
            status="ok",
            error=None,
        )
        log.info("acquire.ok", doc_id=doc_id, pages=pages, bytes=res.bytes)
        return AcquireResult(doc_id, "ok")
    except HardStopError:
        raise  # a human must look at this; never continue past a login/CAPTCHA wall
    except Exception as exc:
        _record(con, doc_id=doc_id, status="error", error=f"{type(exc).__name__}: {exc}")
        log.error("acquire.error", doc_id=doc_id, error=str(exc))
        return AcquireResult(doc_id, "error", str(exc))
