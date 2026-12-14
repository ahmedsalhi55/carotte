"""Metric logic of `carotte eval` (ground truth comes from human review)."""

from __future__ import annotations

from typing import Any

from carotte.evaluation import era_of, field_metrics


def _row(rid: str, tbl: str, status: str | None) -> dict[str, Any]:
    return {
        "hole_uid": "h",
        "era": "pre-1960",
        "scan_quality": "A",
        "tbl": tbl,
        "row_id": rid,
        "status": status,
    }


def test_field_metrics_from_reviews() -> None:
    rows = [
        _row("l1", "lithology", "approved"),
        _row("l2", "lithology", "edited"),  # boundary moved by 0.03 m: still within tolerance
        _row("l3", "lithology", "edited"),  # boundary moved by 0.5 m: an error
        _row("a1", "assays", "edited"),  # gold value corrected: an error
        _row("a2", "assays", "approved"),
        _row("x1", "lithology", "rejected"),  # invented or misread row
    ]
    edits = {
        ("l2", "to_m"): ("10.00", "10.03"),
        ("l3", "from_m"): ("20.0", "20.5"),
        ("a1", "au_gpt"): ("8.2", "0.82"),
    }
    m = {x.name: x for x in field_metrics(rows, edits)}
    assert m["Row precision (rows a reviewer kept)"].value == round(100 * 5 / 6, 1)
    assert m["Row recall (rows found / rows on the page)"].value is None  # missed count not given
    interval = m["Interval boundaries within ±0.05 m"]
    assert (interval.value, interval.n) == (80.0, 5)
    assay = m["Assay values exact after normalisation"]
    assert (assay.value, assay.n) == (50.0, 2)


def test_unreviewed_rows_are_not_counted() -> None:
    m = {x.name: x for x in field_metrics([_row("l1", "lithology", None)], {})}
    assert m["Row precision (rows a reviewer kept)"].value is None


def test_era_bins() -> None:
    assert [era_of(y) for y in (1937, 1960, 1989, 1990, None)] == [
        "pre-1960", "1960-1989", "1960-1989", "1990+", "unknown",
    ]  # fmt: skip


def test_recall_counts_rows_added_by_reviewers() -> None:
    rows = [
        _row("l1", "lithology", "approved"),
        _row("l2", "lithology", "approved"),
        _row("l3", "lithology", "edited"),
    ]
    m = {x.name: x for x in field_metrics(rows, {}, missed=1)}
    recall = m["Row recall (rows found / rows on the page)"]
    assert (recall.value, recall.n) == (75.0, 4)
