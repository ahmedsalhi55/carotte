"""validate rules and SIGÉOM matching."""

from __future__ import annotations

import duckdb
import pytest

from carotte.stages.match import Candidate, pick, propose_unit
from carotte.stages.validate import validate_document
from carotte.store import init_schema


def _con() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    init_schema(con)
    con.execute(
        "insert into holes (hole_uid, doc_id, hole_key, length_m, dip, azimuth) "
        "values ('h1', 'GM 1', 'A1', 100.0, -95, 10)"
    )
    return con


def _lith(con: duckdb.DuckDBPyConnection, rid: str, frm: float, to: float, row_no: int) -> None:
    con.execute(
        "insert into lithology (row_id, hole_uid, doc_id, page, row_no, from_m, to_m) "
        "values (?, 'h1', 'GM 1', 1, ?, ?, ?)",
        [rid, row_no, frm, to],
    )


def _codes(con: duckdb.DuckDBPyConnection) -> dict[str, str]:
    return {
        str(r[0]): str(r[1])
        for r in con.execute("select row_id, code from flags where stage='validate'").fetchall()
    }


def test_from_ge_to_and_beyond_length() -> None:
    con = _con()
    _lith(con, "r1", 10, 5, 0)
    _lith(con, "r3", 100, 101.5, 1)  # within the 2 m tolerance of a 100 m hole
    _lith(con, "r2", 102.5, 103, 2)  # beyond 100 + max(1 m, 2 %) -> flagged
    validate_document(con, "GM 1")
    codes = _codes(con)
    assert codes["r1"] == "from_not_less_than_to"
    assert codes["r2"] == "beyond_hole_length"
    assert "r3" not in codes


def test_nested_is_info_partial_overlap_is_warning() -> None:
    con = _con()
    _lith(con, "host", 20, 80, 0)
    _lith(con, "vein", 25, 26, 1)  # inside the host rock: a logged sub-unit
    _lith(con, "next", 75, 90, 2)  # starts before the host ends: a real overlap
    validate_document(con, "GM 1")
    rows = con.execute("select row_id, code, severity from flags where stage='validate'").fetchall()
    got = {r[0]: (r[1], r[2]) for r in rows}
    assert got["vein"] == ("nested_interval", "info")
    assert got["next"] == ("overlapping_interval", "warning")
    assert "host" not in got


def test_angles_and_high_gold() -> None:
    con = _con()
    con.execute(
        "insert into assays (row_id, hole_uid, doc_id, page, row_no, au_gpt) "
        "values ('a1', 'h1', 'GM 1', 1, 0, 154.3), ('a2', 'h1', 'GM 1', 1, 1, 12.0)"
    )
    validate_document(con, "GM 1")
    codes = _codes(con)
    assert codes["h1"] == "dip_out_of_range"
    assert codes["a1"] == "au_over_100gpt" and "a2" not in codes


def test_validate_replaces_its_own_flags_only() -> None:
    con = _con()
    con.execute("insert into flags values ('GM 1', 'holes', 'h1', 'normalize', 'x', 'info', 'kept')")
    validate_document(con, "GM 1")
    validate_document(con, "GM 1")
    n = con.execute("select count(*) from flags where stage='validate'").fetchone()
    kept = con.execute("select count(*) from flags where stage='normalize'").fetchone()
    assert n == (1,) and kept == (1,)


def _c(key: str, hole_id: str = "") -> Candidate:
    return Candidate(1.0, hole_id or key, key, 100.0, 180.0, -50.0)


def test_pick_exact_suffix_and_ambiguous() -> None:
    cands = [_c("UB190"), _c("81724"), _c("S29"), _c("S28")]
    assert pick("UB190", cands)[1] == "exact_key"
    c, method = pick("1081724", cands)  # report prefixed the project number
    assert method == "suffix_key" and c is not None and c.hole_key == "81724"
    assert pick("ZZ99", cands) == (None, "none")
    assert pick("12", [_c("A12"), _c("B12")])[1] == "none"  # too short for suffix matching
    assert pick("X12", [_c("AX12"), _c("BX12")])[1] == "ambiguous"


def test_pick_strips_core_size_only_without_an_exact_match() -> None:
    c, method = pick("E170AX", [_c("E170"), _c("E171")])  # printed "E-170 AX": AX is the core size
    assert method == "core_size" and c is not None and c.hole_key == "E170"
    assert pick("E170AX", [_c("E170AX"), _c("E170")])[1] == "exact_key"
    assert pick("BQ", [_c("B")])[1] == "none"  # no digit before the size: not a hole number
    assert pick("S29NQ", [_c("S28")])[1] == "none"


@pytest.mark.parametrize(
    ("max_raw", "sigeom_m", "unit"),
    [
        (209.0, 64.0, "ft"),  # S-2-9: 209 ft = 63.7 m
        (189.9, 191.0, "m"),
        (700.0, 217.0, "ft"),  # 213.4 m, within 2 %
        (530.0, 483.0, None),  # neither unit fits: only part of the hole was extracted
    ],
)
def test_propose_unit(max_raw: float, sigeom_m: float, unit: str | None) -> None:
    assert propose_unit(max_raw, sigeom_m) == unit
