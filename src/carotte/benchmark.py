"""Compare a second extraction backend with the reference extractions, without touching them.

`carotte bench-extract` runs another backend (the local Ollama vision model by default) on pages
that already have a valid reference extraction (Claude), stores its output in `bench_extractions`
only, and measures how far the two agree:

- page kind and printed depth unit;
- hole numbers on the page (separator-free keys);
- interval rows, matched by their printed from/to numbers (precision and recall vs the reference);
- gold values on the intervals both found;
- seconds per page and invalid outputs.

Agreement with Claude is not accuracy: the reference is itself unverified until a person checks the
gold set. The production `extractions` table is never written, so normalize never mixes backends.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from carotte.extract.base import Backend, BackendError, BackendUnavailableError, PageRequest
from carotte.extract.prompt import PROMPT_VERSION
from carotte.log import get_logger
from carotte.normalize.units import depth_number, parse_depth_unit, parse_number
from carotte.schemas.extraction import PageExtraction
from carotte.stages.normalize import hole_key

log = get_logger(__name__)


@dataclass
class PageScore:
    doc_id: str
    page: int
    status: str  # ok | invalid | error
    seconds: float | None = None
    kind_equal: bool | None = None
    unit_equal: bool | None = None
    holes_equal: bool | None = None
    ref_intervals: int = 0
    cand_intervals: int = 0
    common_intervals: int = 0
    gold_compared: int = 0
    gold_equal: int = 0
    error: str | None = None


@dataclass
class BenchReport:
    backend: str
    model: str
    reference: str
    pages: list[PageScore] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        ok = [p for p in self.pages if p.status == "ok"]

        def rate(vals: list[bool | None]) -> float | None:
            known = [v for v in vals if v is not None]
            return round(100 * sum(known) / len(known), 1) if known else None

        ref = sum(p.ref_intervals for p in ok)
        cand = sum(p.cand_intervals for p in ok)
        common = sum(p.common_intervals for p in ok)
        gold_n = sum(p.gold_compared for p in ok)
        secs = [p.seconds for p in self.pages if p.seconds is not None]
        return {
            "pages": len(self.pages),
            "valid_outputs": len(ok),
            "invalid_or_error": len(self.pages) - len(ok),
            "page_kind_agreement_pct": rate([p.kind_equal for p in ok]),
            "depth_unit_agreement_pct": rate([p.unit_equal for p in ok]),
            "hole_numbers_agreement_pct": rate([p.holes_equal for p in ok]),
            "interval_recall_vs_reference_pct": round(100 * common / ref, 1) if ref else None,
            "interval_precision_vs_reference_pct": round(100 * common / cand, 1) if cand else None,
            "gold_value_agreement_pct": round(100 * sum(p.gold_equal for p in ok) / gold_n, 1)
            if gold_n
            else None,
            "gold_values_compared": gold_n,
            "seconds_per_page_mean": round(sum(secs) / len(secs), 1) if secs else None,  # all pages
        }


def _interval(frm: str | None, to: str | None) -> tuple[float, float] | None:
    a, b = depth_number(frm, "unknown").value, depth_number(to, "unknown").value
    return (round(a, 2), round(b, 2)) if a is not None and b is not None else None


def _gold_same(a: str | None, b: str | None) -> bool:
    if a is None or b is None:
        return a is b
    na, nb = (
        parse_number(a.strip().lstrip("$"), "unknown").value,
        parse_number(b.strip().lstrip("$"), "unknown").value,
    )
    if na is not None and nb is not None:
        return abs(na - nb) < 1e-9
    return a.strip().rstrip(".").lower() == b.strip().rstrip(".").lower()


def compare_pages(ref: PageExtraction, cand: PageExtraction, score: PageScore) -> PageScore:
    """Fill the agreement fields of `score` from two extractions of the same page."""
    score.kind_equal = ref.page_kind == cand.page_kind
    ru, cu = parse_depth_unit(ref.depth_unit.unit_raw), parse_depth_unit(cand.depth_unit.unit_raw)
    score.unit_equal = None if ru is None and cu is None else ru == cu
    rk = {hole_key(h.hole_id_raw) for h in ref.holes if h.hole_id_raw}
    ck = {hole_key(h.hole_id_raw) for h in cand.holes if h.hole_id_raw}
    score.holes_equal = None if not rk and not ck else rk == ck

    def intervals(ex: PageExtraction) -> dict[tuple[float, float], str | None]:
        out: dict[tuple[float, float], str | None] = {}
        for r in ex.lithology:
            iv = _interval(r.from_raw, r.to_raw)
            if iv:
                out.setdefault(iv, None)
        for a in ex.assays:
            iv = _interval(a.from_raw, a.to_raw)
            if iv:
                out[iv] = a.au_value_raw
        return out

    ri, ci = intervals(ref), intervals(cand)
    common = set(ri) & set(ci)
    score.ref_intervals, score.cand_intervals, score.common_intervals = len(ri), len(ci), len(common)
    gold = [iv for iv in common if ri[iv] is not None or ci[iv] is not None]
    score.gold_compared = len(gold)
    score.gold_equal = sum(_gold_same(ri[iv], ci[iv]) for iv in gold)
    return score


def reference_pages(
    con: duckdb.DuckDBPyConnection, reference: str, limit: int, doc_ids: list[str] | None = None
) -> list[tuple[str, int, str, str, PageExtraction]]:
    """The earliest pages with a valid reference extraction and a rendered image."""
    where_doc = " and list_contains(?, e.doc_id)" if doc_ids else ""
    sql = f"""
        with ref as (
            select e.doc_id, e.page, e.payload, e.extracted_at,
                   row_number() over (partition by e.doc_id, e.page order by e.extracted_at desc) as rn
            from extractions e
            where e.backend = ? and e.status = 'ok'{where_doc}
        )
        select ref.doc_id, ref.page, p.png_path, coalesce(p.text, ''), ref.payload
        from ref join pages p on p.doc_id = ref.doc_id and p.page = ref.page
        where ref.rn = 1 and p.png_path is not null
        order by ref.extracted_at, ref.doc_id, ref.page
        limit ?
    """  # only a fixed fragment is interpolated; values are bound
    params: list[object] = [reference, *([doc_ids] if doc_ids else []), limit]
    return [
        (str(r[0]), int(r[1]), str(r[2]), str(r[3]), PageExtraction.model_validate_json(r[4]))
        for r in con.execute(sql, params).fetchall()
    ]


def run_bench(
    open_db: Callable[[], duckdb.DuckDBPyConnection],
    backend: Backend,
    model: str,
    reference: str = "claude_cli",
    limit: int = 10,
    doc_ids: list[str] | None = None,
) -> BenchReport:
    """`open_db` returns a new connection. The store is opened only to read the reference pages
    and to save each result, never while the model runs: a local model can take minutes per page,
    and DuckDB allows one writing process, so the app and other commands keep working meanwhile."""
    report = BenchReport(backend.name, model, reference)
    with open_db() as con:
        pages = reference_pages(con, reference, limit, doc_ids)
    for doc_id, page, png, text, ref in pages:
        score = PageScore(doc_id, page, "error")
        payload: str | None = None
        t0 = time.monotonic()
        try:
            resp = backend.extract_page(PageRequest(doc_id, page, Path(png), text, model))
            try:
                cand = PageExtraction.model_validate(resp.structured)
            except ValueError as exc:
                score.status, score.error = "invalid", str(exc)[:300]
                payload = json.dumps(resp.structured, ensure_ascii=False)
            else:
                score.status = "ok"
                payload = cand.model_dump_json()
                compare_pages(ref, cand, score)
        except BackendUnavailableError:
            raise
        except BackendError as exc:
            score.error = str(exc)[:300]
        score.seconds = round(time.monotonic() - t0, 1)  # failed pages cost time too
        with open_db() as con:
            con.execute(
                "insert or replace into bench_extractions values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [doc_id, page, backend.name, model, PROMPT_VERSION, score.status, payload, score.error,
                 score.seconds, datetime.now(UTC)],
            )  # fmt: skip
        log.info("bench.page", doc_id=doc_id, page=page, status=score.status, seconds=score.seconds)
        report.pages.append(score)
    return report


def write_report(report: BenchReport, path: Path) -> dict[str, Any]:
    out = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "backend": report.backend,
        "model": report.model,
        "reference": report.reference,
        "note": "Agreement with the reference backend, not accuracy: the reference is unverified "
        "until the gold set is checked by a person.",
        "summary": report.summary(),
        "pages": [asdict(p) for p in report.pages],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    return out
