"""Local telemetry: every pipeline run and per-document event, stored in DuckDB.

Nothing is sent anywhere. The app's Operations page reads these tables, together with
data/usage_ledger.csv, to show throughput, errors and model usage over time.

    with track(con, "extract", {"doc": [...]}) as run:
        ...
        run.event("extract", "doc_done", doc_id="GM 1", duration_ms=1234, detail={...})
"""

from __future__ import annotations

import json
import socket
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import duckdb

from carotte import PIPELINE_VERSION


@dataclass
class Run:
    con: duckdb.DuckDBPyConnection
    run_id: str
    command: str
    status: str = "ok"

    def event(
        self, stage: str, event: str, doc_id: str | None = None, page: int | None = None,
        duration_ms: float | None = None, detail: dict[str, Any] | None = None,
    ) -> None:  # fmt: skip
        self.con.execute(
            "insert into run_events values (?, ?, ?, ?, ?, ?, ?, ?)",
            [self.run_id, datetime.now(UTC), stage, doc_id, page, event, duration_ms,
             json.dumps(detail or {}, ensure_ascii=False, default=str)],
        )  # fmt: skip

    @contextmanager
    def timed(self, stage: str, doc_id: str) -> Iterator[dict[str, Any]]:
        """Time one document through one stage; records doc_done or doc_error."""
        detail: dict[str, Any] = {}
        t0 = time.monotonic()
        try:
            yield detail
        except Exception as exc:
            ms = (time.monotonic() - t0) * 1000
            self.event(stage, "doc_error", doc_id, None, ms, {"error": f"{type(exc).__name__}: {exc}"})
            self.status = "partial"
            raise
        self.event(stage, "doc_done", doc_id, None, (time.monotonic() - t0) * 1000, detail)


@contextmanager
def track(con: duckdb.DuckDBPyConnection, command: str, args: dict[str, Any] | None = None) -> Iterator[Run]:
    run = Run(con, str(uuid.uuid4()), command)
    con.execute(
        "insert into runs values (?, ?, ?, ?, ?, null, 'running', null, ?)",
        [run.run_id, command, json.dumps(args or {}, default=str), PIPELINE_VERSION,
         datetime.now(UTC), socket.gethostname()],
    )  # fmt: skip
    try:
        yield run
    except BaseException as exc:
        status = "stopped" if isinstance(exc, KeyboardInterrupt) else "error"
        con.execute(
            "update runs set finished_at = ?, status = ?, error = ? where run_id = ?",
            [datetime.now(UTC), status, f"{type(exc).__name__}: {exc}"[:2000], run.run_id],
        )
        raise
    con.execute(
        "update runs set finished_at = ?, status = ? where run_id = ?",
        [datetime.now(UTC), run.status, run.run_id],
    )


def summary(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    """One snapshot of the whole store, for `carotte status` and the Operations page."""

    def one(sql: str) -> Any:
        row = con.execute(sql).fetchone()
        return row[0] if row else None

    return {
        "documents": dict(con.execute("select status, count(*) from documents group by 1").fetchall()),
        "pages_total": one("select coalesce(sum(pages), 0) from documents where status = 'ok'"),
        "pages_triaged": one("select count(*) from page_triage"),
        "pages_rendered": one("select count(*) from pages"),
        "pages_extracted": one("select count(*) from extractions where status = 'ok'"),
        "extraction_failures": one("select count(*) from extractions where status <> 'ok'"),
        "holes": one("select count(*) from holes"),
        "holes_matched": one("select count(*) from hole_matches where sigeom_id is not null"),
        "rows": {t: one(f"select count(*) from {t}") for t in ("lithology", "assays", "surveys")},
        "flags": dict(con.execute("select severity, count(*) from flags group by 1").fetchall()),
        "reviews": dict(con.execute("select status, count(*) from reviews group by 1").fetchall()),
        "length_checks": dict(
            con.execute("select length_check, count(*) from hole_matches group by 1").fetchall()
        ),
        "runs": [
            {"command": r[0], "started_at": str(r[1]), "status": r[2], "seconds": r[3]}
            for r in con.execute(
                "select command, started_at, status, "
                "round(epoch(finished_at) - epoch(started_at), 1) from runs "
                "order by started_at desc limit 10"
            ).fetchall()
        ],
    }
