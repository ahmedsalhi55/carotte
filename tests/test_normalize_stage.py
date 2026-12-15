"""normalize stage on hand-made extractions (no model calls)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import pytest

from carotte.stages.normalize import PageWords, classify_grid, hole_key, normalize_document
from carotte.store import SCHEMA

RF_NULL = {"value": None, "evidence_text": None, "legible": True}


def rf(value: str) -> dict[str, Any]:
    return {"value": value, "evidence_text": value, "legible": True}


def header(hole: str, **fields: str) -> dict[str, Any]:
    names = ["company", "easting_or_departure", "northing_or_latitude", "grid_note", "elevation",
             "azimuth", "dip", "length", "date_started", "date_completed"]  # fmt: skip
    h: dict[str, Any] = {"hole_id_raw": hole, "hole_id_evidence": hole}
    for n in names:
        h[n] = rf(fields[n]) if n in fields else dict(RF_NULL)
    return h


def lith(frm: str, to: str, hole: str | None = None, desc: str = "tuff") -> dict[str, Any]:
    return {"hole_id_raw": hole, "from_raw": frm, "to_raw": to, "rock_code_raw": None,
            "description_raw": desc, "evidence_text": f"{frm} -- {to} --- {desc}",
            "legible": True, "confidence": "high", "note": None}  # fmt: skip


def assay(frm: str, to: str, value: str, unit: str | None, hole: str | None = None) -> dict[str, Any]:
    return {"hole_id_raw": hole, "sample_id_raw": "1", "from_raw": frm, "to_raw": to,
            "au_value_raw": value, "au_unit_raw": unit, "evidence_text": f"{frm} {to} {value}",
            "legible": True, "confidence": "high", "note": None}  # fmt: skip


def page(
    holes: list[dict[str, Any]] | None = None,
    unit: str | None = None,
    lithology: list[dict[str, Any]] | None = None,
    assays: list[dict[str, Any]] | None = None,
    lang: str = "en",
) -> dict[str, Any]:
    return {
        "page_kind": "drill_log", "language": lang, "holes": holes or [],
        "depth_unit": {"unit_raw": unit, "evidence_text": unit, "inferred": False},
        "lithology": lithology or [], "assays": assays or [], "surveys": [], "page_notes": None,
    }  # fmt: skip


def db(tmp_path: Path, pages: dict[int, dict[str, Any]], doc: str = "GM 1") -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(str(tmp_path / "n.duckdb"))
    con.execute(SCHEMA)
    for p, payload in pages.items():
        con.execute(
            "insert into extractions values (?, ?, 'test', 'm', 'v', 'k', 'ok', ?, null, false, ?)",
            [doc, p, json.dumps(payload), datetime.now(UTC)],
        )
    return con


def rows(con: duckdb.DuckDBPyConnection, sql: str) -> list[tuple[Any, ...]]:
    return con.execute(sql).fetchall()


def test_unit_carried_from_header_page_to_continuation(tmp_path: Path) -> None:
    con = db(tmp_path, {
        1: page([header("L-81-4A", length="459'", dip="-60° at 0'; -54 at 459'", azimuth="North")],
                unit="DEPTH FEET", lithology=[lith("0", "71")]),
        2: page([header("L-81-4A")], lithology=[lith("71", "345.5")]),
    })  # fmt: skip
    normalize_document(con, "GM 1")
    h = rows(con, "select length_m, dip, azimuth, depth_unit, depth_unit_source from holes")[0]
    assert h[0] == pytest.approx(139.9032) and h[1] == -60 and h[2] == 0.0
    assert h[3:] == ("ft", "page")
    got = rows(con, "select page, from_m, to_m from lithology order by page")
    assert got == [
        (1, 0.0, pytest.approx(21.6408)),
        (2, pytest.approx(21.6408), pytest.approx(105.3084)),
    ]
    codes = rows(con, "select code from flags f join lithology l on f.row_id = l.row_id where l.page = 2")
    assert ("unit_from_other_page",) in codes


def test_no_unit_anywhere_leaves_depths_empty_and_flags(tmp_path: Path) -> None:
    con = db(tmp_path, {1: page([header("S-2-9")], lithology=[lith("0.0", "45.0")])})
    normalize_document(con, "GM 1")
    assert rows(con, "select from_m, to_m, from_raw from lithology") == [(None, None, "0.0")]
    assert rows(con, "select code, severity from flags where row_table = 'lithology'") == [
        ("depth_unit_unknown", "error")
    ]


def test_continuation_page_inherits_previous_hole(tmp_path: Path) -> None:
    con = db(tmp_path, {
        1: page([header("S-2-9")], unit="ft", lithology=[lith("0", "45")]),
        2: page([], lithology=[lith("45", "60")]),  # no header, no hole number
    })  # fmt: skip
    normalize_document(con, "GM 1")
    assert rows(con, "select count(distinct hole_uid) from lithology") == [(1,)]
    codes = {r[0] for r in rows(con, "select code from flags")}
    assert "hole_from_previous_page" in codes and "unit_from_other_page" in codes


def test_gold_units_and_missing_unit(tmp_path: Path) -> None:
    con = db(tmp_path, {1: page([header("W-2")], unit="ft", assays=[
        assay("70", "80", "Trace", "Oz. Au/T."),
        assay("80", "90", "0.24", "Oz. Au/T."),
        assay("90", "100", "1,25", None),
    ], lang="fr")})  # fmt: skip
    normalize_document(con, "GM 1")
    got = rows(con, "select au_value_raw, au_gpt, below_detection from assays order by row_no")
    assert got[0] == ("Trace", None, True)
    assert got[1][1] == pytest.approx(0.24 * 34.2857, rel=1e-4)
    # no unit on the row, but the page's only unit is oz/t: used, and flagged
    assert got[2][1] == pytest.approx(1.25 * 34.2857, rel=1e-4)
    assert ("au_unit_from_page",) in rows(con, "select code from flags")


def test_dollar_values_flagged_not_converted_and_nil_needs_no_unit(tmp_path: Path) -> None:
    con = db(tmp_path, {1: page([header("W-2")], unit="ft", assays=[
        assay("70", "80", "2.80", "$"),
        assay("80", "90", "Nil.", None),
    ])})  # fmt: skip
    normalize_document(con, "GM 1")
    got = rows(con, "select au_value_raw, au_gpt, below_detection from assays order by row_no")
    assert got == [("2.80", None, False), ("Nil.", None, True)]
    codes = sorted(r[0] for r in rows(con, "select code from flags where row_table = 'assays'"))
    assert codes == ["au_dollar_value"]


def test_row_without_unit_takes_the_pages_only_unit(tmp_path: Path) -> None:
    con = db(tmp_path, {1: page([header("SE-04-05")], unit="m", assays=[
        assay("1", "2", "15", "ppb/t."),
        assay("2", "3", "166", None),
    ])})  # fmt: skip
    normalize_document(con, "GM 1")
    got = rows(con, "select au_unit_raw, au_gpt from assays order by row_no")
    assert got[0][1] == pytest.approx(0.015) and got[1][0] is None
    assert got[1][1] == pytest.approx(0.166)  # raw unit stays empty; the value uses the page's unit
    codes = [r[0] for r in rows(con, "select code from flags where row_table = 'assays'")]
    assert codes == ["au_unit_from_page"]


def test_two_units_on_a_page_leave_unitless_rows_unconverted(tmp_path: Path) -> None:
    con = db(tmp_path, {1: page([header("W-2")], unit="m", assays=[
        assay("1", "2", "15", "ppb"), assay("2", "3", "0.2", "g/t"), assay("3", "4", "7", None),
    ])})  # fmt: skip
    normalize_document(con, "GM 1")
    assert rows(con, "select au_gpt from assays order by row_no")[2] == (None,)
    assert ("au_unit_missing",) in rows(con, "select code from flags")


def test_rerun_is_idempotent(tmp_path: Path) -> None:
    con = db(tmp_path, {1: page([header("S-2-9")], lithology=[lith("0.0", "45.0")])})
    first = normalize_document(con, "GM 1")
    ids = rows(con, "select row_id from lithology")
    second = normalize_document(con, "GM 1")
    assert first == second
    assert rows(con, "select row_id from lithology") == ids
    assert rows(con, "select count(*) from flags") == [(first["flags"],)]


def test_two_holes_on_one_page_keep_their_own_rows(tmp_path: Path) -> None:
    p = page([header("A-1"), header("A-2")], unit="m",
             lithology=[lith("0", "5", hole="A-1"), lith("0", "7", hole="A-2")])  # fmt: skip
    con = db(tmp_path, {1: p})
    normalize_document(con, "GM 1")
    assert rows(con, "select count(distinct hole_uid) from lithology") == [(2,)]


@pytest.mark.parametrize(
    ("raw", "key"),
    [("U-B-1-90", "UB190"), ("UB-1-90", "UB190"), ("S-2-9", "S29"), ("DDH 12", "12"), (None, None)],
)
def test_hole_key(raw: str | None, key: str | None) -> None:
    assert hole_key(raw) == key


@pytest.mark.parametrize(
    ("e", "n", "note", "grid"),
    [
        ("140 + 00 E", "19 + 15 N", None, "local_mine_grid"),
        ("303133", "5334710", None, "utm"),
        ("-77.75", "48.10", None, "latlon"),
        ("1200", "3400", "mine grid", "local_mine_grid"),
        ("250000", "5100000", "MTM zone 9", "mtm"),
        (None, None, None, "unknown"),
    ],
)
def test_classify_grid(e: str | None, n: str | None, note: str | None, grid: str) -> None:
    assert classify_grid(e, n, note) == grid


def test_locate_row_tolerates_ocr_punctuation() -> None:
    words = PageWords([
        (10, 100, 40, 110, "51;7", 0, 1), (50, 100, 80, 110, "--", 0, 1),
        (90, 100, 120, 110, "53,4", 0, 1), (130, 100, 300, 110, "Core lost", 0, 1),
        (10, 120, 40, 130, "53.4", 0, 2), (50, 120, 80, 130, "67.8", 0, 2),
    ])  # fmt: skip
    assert words.locate_row("51.7", "53.4") == [10, 100, 300, 110]
    assert words.locate_row("99.9", "100.0") is None


def test_locate_row_splits_printed_ranges() -> None:
    words = PageWords(
        [(149, 551, 210, 560, "230.7'-213.2'", 27, 0), (220, 551, 400, 560, "fault slip", 27, 0)]
    )
    assert words.locate_row("230.7'", "213.2'") == [149, 551, 400, 560]
