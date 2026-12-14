"""Pipeline stages as plain functions, shared by the CLI and the API.

Every stage runs inside a telemetry `Run`, processes documents one by one, and never lets a
failure on one document stop the others: the error is recorded as a `doc_error` event and
the run is marked `partial`.
"""

from __future__ import annotations

import csv
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from carotte.config import Settings
from carotte.http import HardStopError, PoliteClient
from carotte.log import get_logger
from carotte.sources.examine import normalize_doc_id
from carotte.telemetry import Run

log = get_logger(__name__)


class PipelineError(RuntimeError):
    """A precondition is missing (e.g. no reference data, no Claude CLI)."""


@dataclass
class StageResult:
    stage: str
    lines: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    totals: dict[str, Any] = field(default_factory=dict)


def _per_doc(run: Run, stage: str, doc_ids: list[str], fn: Callable[[str], dict[str, Any]]) -> StageResult:
    res = StageResult(stage)
    for doc_id in doc_ids:
        try:
            with run.timed(stage, doc_id) as detail:
                counts = fn(doc_id)
                detail.update(counts)
            res.lines.append(f"{doc_id:<12} " + (" ".join(f"{k}={v}" for k, v in counts.items()) or "-"))
            for k, v in counts.items():
                if isinstance(v, int | float):
                    res.totals[k] = res.totals.get(k, 0) + v
        except HardStopError:
            raise
        except Exception as exc:
            msg = f"{doc_id:<12} ERROR {type(exc).__name__}: {exc}"
            res.errors.append(msg)
            log.error(f"{stage}.doc_error", doc_id=doc_id, error=str(exc))
    return res


def read_doc_list(path: Path) -> list[str]:
    with path.open(newline="", encoding="utf-8") as f:
        return [row["doc_id"] for row in csv.DictReader(f)]


def acquired_docs(con: duckdb.DuckDBPyConnection, doc: list[str], limit: int | None = None) -> list[str]:
    rows = [
        str(r[0])
        for r in con.execute("select doc_id from documents where status = 'ok' order by 1").fetchall()
    ]
    wanted = {normalize_doc_id(d) for d in doc}
    out = [d for d in rows if not wanted or d in wanted]
    return out[:limit] if limit is not None else out


def docs_with(con: duckdb.DuckDBPyConnection, table: str, doc: list[str]) -> list[str]:
    if doc:
        return [normalize_doc_id(d) for d in doc]
    return [str(r[0]) for r in con.execute(f"select distinct doc_id from {table} order by 1").fetchall()]


# --- stages -----------------------------------------------------------------------------


def acquire(con: duckdb.DuckDBPyConnection, s: Settings, run: Run, ids: list[str]) -> StageResult:
    from carotte.stages.acquire import acquire_one

    with PoliteClient(s.user_agent, s.data_dir / "cache" / "http", s.http_min_interval_s) as c:

        def one(doc_id: str) -> dict[str, Any]:
            r = acquire_one(c, con, doc_id, s.data_dir)
            if r.status == "error":
                raise RuntimeError(r.error)
            return {"status": r.status}

        return _per_doc(run, "acquire", [normalize_doc_id(d) for d in ids], one)


def triage(con: duckdb.DuckDBPyConnection, s: Settings, run: Run, ids: list[str]) -> StageResult:
    from carotte.stages.ocr import triage_document

    paths = dict(con.execute("select doc_id, local_path from documents").fetchall())
    return _per_doc(run, "triage", ids, lambda d: {"pages": triage_document(con, d, Path(paths[d]))})


def ocr(
    con: duckdb.DuckDBPyConnection, s: Settings, run: Run, ids: list[str], queued_only: bool = False
) -> StageResult:
    from carotte.stages.ocr import ocr_document

    paths = dict(con.execute("select doc_id, local_path from documents").fetchall())
    return _per_doc(
        run, "ocr", ids, lambda d: {"rendered": ocr_document(con, d, Path(paths[d]), s.data_dir, queued_only)}
    )


def make_backend(s: Settings) -> Any:
    """The extraction backend chosen in .env (EXTRACTOR_BACKEND)."""
    if s.extractor_backend == "claude_cli":
        from carotte.extract.claude_cli import ClaudeCliBackend

        if shutil.which(s.claude_bin) is None:
            raise PipelineError(
                f"Claude Code CLI not found ({s.claude_bin!r}). Install it and log in, set CLAUDE_BIN, "
                "or use EXTRACTOR_BACKEND=ollama to run fully locally."
            )
        workdir = s.claude_workdir.expanduser().resolve()
        if workdir.is_relative_to(Path.cwd().resolve()):
            raise PipelineError("CLAUDE_WORKDIR must be outside the project (CLAUDE.md would be sent)")
        return ClaudeCliBackend(s.claude_bin, workdir, s.data_dir / "usage_ledger.csv")
    if s.extractor_backend == "ollama":
        from carotte.extract.ollama import OllamaBackend

        return OllamaBackend(s.ollama_host, s.ollama_vision_model, s.data_dir / "usage_ledger.csv")
    raise PipelineError(
        "EXTRACTOR_BACKEND=anthropic_api is a documented stub (carotte.extract.anthropic_api); "
        "it is never called in this project."
    )


def extract(
    con: duckdb.DuckDBPyConnection, s: Settings, run: Run, ids: list[str] | None,
    max_calls: int | None = None, page_limit: int | None = None, pages: list[int] | None = None,
    queued_only: bool = False,
) -> StageResult:  # fmt: skip
    from carotte.stages.extract import run_extract

    backend = make_backend(s)
    fast, strong = (
        (s.claude_model_fast, s.claude_model_strong)
        if s.extractor_backend == "claude_cli"
        else (s.ollama_vision_model, s.ollama_vision_model)
    )
    cap = s.max_claude_calls_per_run if max_calls is None else max_calls
    sm = run_extract(
        con, backend, s.data_dir / "extract" / "cache", cap, fast, strong, ids, page_limit, pages, queued_only
    )
    res = StageResult("extract")
    res.totals = {k: v for k, v in sm.__dict__.items() if isinstance(v, int)}
    res.totals["stopped"] = sm.stopped
    run.event("extract", "summary", detail={**res.totals, "backend": backend.name})
    res.lines.append(
        f"backend={backend.name} calls={sm.calls} ok={sm.ok} cached={sm.cached} invalid={sm.invalid} "
        f"errors={sm.errors} already_done={sm.skipped_done} stopped={sm.stopped}"
    )
    if sm.resume_at:
        doc_id, page = sm.resume_at
        line = (
            f"- {datetime.now(UTC):%Y-%m-%d %H:%M} UTC: extract stopped ({sm.stopped}) at {doc_id} "
            f"p{page}. Resume: `uv run carotte extract` (done pages are skipped)."
        )
        _append_resume_log(line)
        res.lines.append(line)
    return res


def _append_resume_log(line: str) -> None:
    progress = Path("PROGRESS.md")
    if not progress.exists():
        return
    text = progress.read_text(encoding="utf-8")
    if "## Resume log" not in text:
        text = text.rstrip("\n") + "\n\n## Resume log\n"
    progress.write_text(text.rstrip("\n") + "\n" + line + "\n", encoding="utf-8")


def normalize(con: duckdb.DuckDBPyConnection, s: Settings, run: Run, ids: list[str]) -> StageResult:
    from carotte.stages.normalize import normalize_document

    return _per_doc(run, "normalize", ids, lambda d: normalize_document(con, d))


def validate(con: duckdb.DuckDBPyConnection, s: Settings, run: Run, ids: list[str]) -> StageResult:
    from carotte.stages.validate import validate_document

    return _per_doc(run, "validate", ids, lambda d: validate_document(con, d))


def match(con: duckdb.DuckDBPyConnection, s: Settings, run: Run, ids: list[str]) -> StageResult:
    from carotte.stages.match import match_document
    from carotte.stages.validate import validate_document

    n = con.execute("select count(*) from sigeom_holes").fetchone()
    if not n or not n[0]:
        raise PipelineError("sigeom_holes is empty: run `carotte refdata` first")

    def one(doc_id: str) -> dict[str, Any]:
        c = match_document(con, doc_id)
        if c["proposed_units"]:
            validate_document(con, doc_id)  # rows changed: re-run the rules
        return c

    return _per_doc(run, "match", ids, one)


def export(
    con: duckdb.DuckDBPyConnection, s: Settings, run: Run, out: Path, include: str, ids: list[str] | None
) -> StageResult:
    from carotte.stages.export import export_all

    meta = export_all(con, out, "approved" if include == "approved" else "all", ids)
    run.event("export", "done", detail={"out": str(out), **meta["rows"]})
    res = StageResult("export", totals=meta["rows"])
    res.lines.append(
        f"{out}: " + " ".join(f"{k}={v}" for k, v in meta["rows"].items())
        + f" gpkg_collars={meta['collars_in_geopackage']}"
    )  # fmt: skip
    return res
