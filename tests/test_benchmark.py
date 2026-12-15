"""Backend benchmark: agreement scoring, and isolation from the production extractions."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from carotte.benchmark import PageScore, compare_pages, run_bench, write_report
from carotte.extract.base import PageRequest, PageResponse
from carotte.schemas.extraction import PageExtraction
from carotte.store import connect
from tests.test_normalize_stage import assay, header, lith, page


def ex(payload: dict[str, Any]) -> PageExtraction:
    return PageExtraction.model_validate(payload)


REF = page(
    [header("S-2-9")],
    unit="ft",
    lithology=[lith("0", "45"), lith("45", "60")],
    assays=[assay("45", "46.3", "0.24", "Oz/ton"), assay("46.3", "50", "Trace", "Oz/ton")],
)


def test_compare_counts_common_intervals_and_gold() -> None:
    cand = page(
        [header("S 2-9")],  # same key, different separators
        unit="Ft.",
        lithology=[lith("0", "45"), lith("60", "70")],  # one row differs
        assays=[assay("45", "46.3", "0.24", "oz"), assay("46.3", "50", "Trace.", "oz")],
    )
    s = compare_pages(ex(REF), ex(cand), PageScore("GM 1", 1, "ok"))
    assert s.kind_equal and s.unit_equal and s.holes_equal
    # reference intervals: 0-45, 45-60, 45-46.3, 46.3-50 ; candidate: 0-45, 60-70, 45-46.3, 46.3-50
    assert (s.ref_intervals, s.cand_intervals, s.common_intervals) == (4, 4, 3)
    assert (s.gold_compared, s.gold_equal) == (2, 2)  # "Trace." equals "Trace"


def test_compare_detects_a_misread_gold_value_and_hole() -> None:
    cand = page([header("S-2-8")], unit="ft", assays=[assay("45", "46.3", "0.42", "Oz/ton")])
    s = compare_pages(ex(REF), ex(cand), PageScore("GM 1", 1, "ok"))
    assert s.holes_equal is False
    assert (s.gold_compared, s.gold_equal) == (1, 0)


@dataclass
class FakeBackend:
    out: dict[str, Any]
    name: str = "ollama"

    def extract_page(self, req: PageRequest) -> PageResponse:
        return PageResponse(self.out, req.model, 12.5)


def test_run_bench_never_writes_production_extractions(tmp_path: Path) -> None:
    data = tmp_path / "data"
    png = tmp_path / "p1.png"
    png.write_bytes(b"png")
    with connect(data) as con:
        con.execute(
            "insert into documents (doc_id, url, local_path, pages, status) "
            "values ('GM 1', 'u', 'x', 1, 'ok')"
        )
        con.execute(
            "insert into pages (doc_id, page, png_path, text) values ('GM 1', 1, ?, 'ocr')", [str(png)]
        )
        con.execute(
            "insert into extractions values ('GM 1', 1, 'claude_cli', 'haiku', 'v', 'k', 'ok', ?, null, "
            "false, current_timestamp)",
            [json.dumps(REF)],
        )
        before = con.execute("select count(*) from extractions").fetchone()
    report = run_bench(lambda: connect(data), FakeBackend(REF), "qwen3-vl:4b")
    with connect(data) as con:
        after = con.execute("select count(*) from extractions").fetchone()
        bench = con.execute("select backend, model, status, seconds from bench_extractions").fetchall()
    assert before == after == (1,)
    assert [b[:3] for b in bench] == [("ollama", "qwen3-vl:4b", "ok")]
    assert bench[0][3] is not None and bench[0][3] >= 0  # wall time of the call
    summary = write_report(report, tmp_path / "out.json")["summary"]
    assert summary["valid_outputs"] == 1
    assert summary["interval_recall_vs_reference_pct"] == pytest.approx(100.0)
    assert summary["gold_value_agreement_pct"] == pytest.approx(100.0)


def test_invalid_output_is_counted_not_raised(tmp_path: Path) -> None:
    data = tmp_path / "data"
    png = tmp_path / "p1.png"
    png.write_bytes(b"png")
    with connect(data) as con:
        con.execute(
            "insert into documents (doc_id, url, local_path, pages, status) "
            "values ('GM 1', 'u', 'x', 1, 'ok')"
        )
        con.execute("insert into pages (doc_id, page, png_path, text) values ('GM 1', 1, ?, '')", [str(png)])
        con.execute(
            "insert into extractions values ('GM 1', 1, 'claude_cli', 'haiku', 'v', 'k', 'ok', ?, null, "
            "false, current_timestamp)",
            [json.dumps(REF)],
        )
    report = run_bench(lambda: connect(data), FakeBackend({"page_kind": "nonsense"}), "qwen3-vl:4b")
    assert report.pages[0].status == "invalid"
    assert report.summary()["invalid_or_error"] == 1
