"""Stage 4, extract: send triaged page images to the model backend, one page per call.

Guarantees:
- cache by (page PNG sha256, prompt version, model): a re-run never pays twice;
- at most `max_calls` real model calls per run (MAX_CLAUDE_CALLS_PER_RUN);
- a usage-limit error stops the run cleanly; everything done so far is saved and the
  summary says where to resume;
- the model's output is validated with Pydantic; invalid output is stored as `invalid`
  with the reason and the run continues.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import duckdb
from pydantic import ValidationError

from carotte.extract.base import (
    Backend,
    BackendError,
    BackendUnavailableError,
    PageRequest,
    UsageLimitError,
)
from carotte.extract.prompt import PROMPT_VERSION
from carotte.log import get_logger
from carotte.schemas.extraction import PageExtraction

log = get_logger(__name__)

# Pages whose text layer is mostly clean tokens are usually typed or printed: the fast
# model is tried there. Messy pages (handwriting, dense tables) get the strong model.
# The threshold is a starting point, to be calibrated against the gold set.
FAST_MODEL_MIN_TEXT_QUALITY = 0.80


def choose_model(text_quality: float | None, fast: str, strong: str) -> str:
    if text_quality is not None and text_quality >= FAST_MODEL_MIN_TEXT_QUALITY:
        return fast
    return strong


def cache_key(png_sha256: str, model: str) -> str:
    return hashlib.sha256(f"{png_sha256}|{PROMPT_VERSION}|{model}".encode()).hexdigest()


@dataclass
class ExtractSummary:
    calls: int = 0
    cached: int = 0
    ok: int = 0
    invalid: int = 0
    errors: int = 0
    skipped_done: int = 0
    stopped: Literal["completed", "budget", "usage_limit", "backend_unavailable"] = "completed"
    resume_at: tuple[str, int] | None = None
    messages: list[str] = field(default_factory=list)


def _pending_pages(
    con: duckdb.DuckDBPyConnection,
    doc_ids: list[str] | None,
    page_nos: list[int] | None = None,
    queued_only: bool = False,
) -> list[tuple[str, int, str, str, str, float | None]]:
    sql = """select doc_id, page, png_path, png_sha256, coalesce(text, ''), text_quality
             from pages where png_path is not null"""
    params: list[object] = []
    if doc_ids:
        sql += " and list_contains(?, doc_id)"
        params.append(doc_ids)
    if page_nos:
        sql += " and list_contains(?, page)"
        params.append(page_nos)
    if queued_only:
        sql += " and (doc_id, page) in (select doc_id, page from extract_queue)"
    rows = con.execute(sql + " order by doc_id, page", params).fetchall()
    return [(str(r[0]), int(r[1]), str(r[2]), str(r[3]), str(r[4]), r[5]) for r in rows]


def _store(
    con: duckdb.DuckDBPyConnection, doc_id: str, page: int, backend: str, model: str,
    key: str, status: str, payload: str | None, error: str | None, from_cache: bool,
) -> None:  # fmt: skip
    con.execute(
        "insert or replace into extractions values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [doc_id, page, backend, model, PROMPT_VERSION, key, status, payload, error, from_cache,
         datetime.now(UTC)],
    )  # fmt: skip


def run_extract(
    con: duckdb.DuckDBPyConnection,
    backend: Backend,
    cache_dir: Path,
    max_calls: int,
    fast_model: str,
    strong_model: str,
    doc_ids: list[str] | None = None,
    page_limit: int | None = None,
    page_nos: list[int] | None = None,
    queued_only: bool = False,
) -> ExtractSummary:
    cache_dir.mkdir(parents=True, exist_ok=True)
    s = ExtractSummary()
    pages = _pending_pages(con, doc_ids, page_nos, queued_only)
    if page_limit is not None:
        pages = pages[:page_limit]
    for doc_id, page, png_path, png_sha, text, quality in pages:
        model = choose_model(quality, fast_model, strong_model)
        done = con.execute(
            "select 1 from extractions where doc_id=? and page=? and prompt_version=? "
            "and model=? and status='ok'",
            [doc_id, page, PROMPT_VERSION, model],
        ).fetchone()
        if done:
            s.skipped_done += 1
            continue
        key = cache_key(png_sha, model)
        cached = cache_dir / f"{key}.json"
        if cached.exists():
            _store(con, doc_id, page, backend.name, model, key, "ok", cached.read_text(), None, True)
            s.cached += 1
            continue
        if s.calls >= max_calls:
            s.stopped, s.resume_at = "budget", (doc_id, page)
            s.messages.append(f"call cap {max_calls} reached")
            break
        s.calls += 1
        try:
            resp = backend.extract_page(PageRequest(doc_id, page, Path(png_path), text, model))
        except UsageLimitError as exc:
            s.stopped, s.resume_at = "usage_limit", (doc_id, page)
            s.messages.append(str(exc))
            log.warning("extract.usage_limit", doc_id=doc_id, page=page)
            break
        except BackendUnavailableError as exc:
            s.calls -= 1  # nothing was processed
            s.stopped, s.resume_at = "backend_unavailable", (doc_id, page)
            s.messages.append(str(exc))
            log.error("extract.backend_unavailable", error=str(exc))
            break
        except BackendError as exc:
            _store(con, doc_id, page, backend.name, model, key, "error", None, str(exc), False)
            s.errors += 1
            continue
        try:
            validated = PageExtraction.model_validate(resp.structured)
        except ValidationError as exc:
            raw = json.dumps(resp.structured, ensure_ascii=False)
            _store(con, doc_id, page, backend.name, model, key, "invalid", raw, str(exc)[:2000],
                   False)  # fmt: skip
            s.invalid += 1
            continue
        payload = validated.model_dump_json()
        cached.write_text(payload, encoding="utf-8")
        _store(con, doc_id, page, backend.name, model, key, "ok", payload, None, False)
        s.ok += 1
    log.info("extract.summary", **{k: v for k, v in s.__dict__.items() if k != "messages"})
    return s
