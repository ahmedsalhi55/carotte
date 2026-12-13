"""Review edits survive re-runs; export applies them and honours the review filter."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import duckdb
import pytest

from carotte.review import ReviewError, current_rows, edit_value, set_status
from carotte.stages.export import export_all, export_id
from carotte.stages.normalize import normalize_document
from carotte.store import init_schema
from tests.test_normalize_stage import assay, header, lith, page


@pytest.fixture
def con() -> duckdb.DuckDBPyConnection:
    c = duckdb.connect()
    init_schema(c)
    payload = page(
        [header("S-2-9")],
        unit="ft",
        lithology=[lith("0.0", "45.0", desc="Casing."), lith("45.0", "46.3", desc="tuff")],
        assays=[assay("45.0", "46.3", "0.24", "Oz/ton"), assay("46.3", "47.0", "Trace", "Oz/ton")],
    )
    c.execute(
        "insert into extractions values ('GM 1', 13, 'claude_cli', 'haiku', 'v', 'k', 'ok', ?, "
        "null, false, current_timestamp)",
        [json.dumps(payload)],
    )
    normalize_document(c, "GM 1")
    return c


def _row_id(con: duckdb.DuckDBPyConnection, table: str, row_no: int) -> str:
    r = con.execute(f"select row_id from {table} where row_no = ?", [row_no]).fetchone()
    assert r is not None
    return str(r[0])


def test_edit_is_applied_logged_and_survives_rerun(con: duckdb.DuckDBPyConnection) -> None:
    rid = _row_id(con, "assays", 0)
    edit_value(con, "assays", rid, "au_gpt", "8.5", "ahmed", note="re-read the scan")
    normalize_document(con, "GM 1")  # pipeline re-run
    row = current_rows(con, "assays", "row_id = ?", [rid])[0]
    assert row["au_gpt"] == 8.5 and row["review_status"] == "edited"
    assert row["edited_fields"] == ["au_gpt"]
    log = con.execute("select old_value, new_value, editor, note from edit_log").fetchone()
    assert log is not None and log[1:] == ("8.5", "ahmed", "re-read the scan")
    assert float(log[0]) == pytest.approx(0.24 * 34.2857, rel=1e-4)  # original kept


def test_bad_edits_are_refused(con: duckdb.DuckDBPyConnection) -> None:
    rid = _row_id(con, "assays", 0)
    with pytest.raises(ReviewError):
        edit_value(con, "assays", rid, "au_gpt", "lots", "ahmed")
    with pytest.raises(ReviewError):
        edit_value(con, "assays", rid, "evidence_text", "x", "ahmed")  # not editable
    with pytest.raises(ReviewError):
        set_status(con, "assays", "nope", "approved", "ahmed")


def test_export_filter_and_values(con: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    set_status(con, "lithology", _row_id(con, "lithology", 0), "approved", "ahmed")
    set_status(con, "lithology", _row_id(con, "lithology", 1), "rejected", "ahmed")
    hole = con.execute("select hole_uid from holes").fetchone()
    assert hole is not None
    set_status(con, "holes", str(hole[0]), "approved", "ahmed")

    meta = export_all(con, tmp_path / "approved", include="approved")
    assert meta["rows"]["lithology"] == 1 and meta["rows"]["assay"] == 0
    meta_all = export_all(con, tmp_path / "all", include="all")
    assert meta_all["rows"] == {"collar": 1, "survey": 0, "lithology": 2, "assay": 2}

    with (tmp_path / "all" / "assay.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert rows[0]["hole_id"] == export_id("GM 1", "S-2-9") == "GM1_S-2-9"
    assert rows[0]["from_m"] == "13.716" and rows[0]["to_m"] == "14.1122"  # 46.3 ft x 0.3048
    assert rows[1]["au_value_raw"] == "Trace" and rows[1]["au_gpt"] == ""
    assert rows[1]["below_detection"] == "True"
    md = json.loads((tmp_path / "all" / "metadata.json").read_text(encoding="utf-8"))
    assert md["units"]["au"] == "g/t" and "CC-BY 4.0" in md["licence"]["sigeom"]
