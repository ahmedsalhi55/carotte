"""Page selection for extraction (ADR-016), on a small generated PDF."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pymupdf

from carotte.stages.select import fill_queue, keys_on_page
from carotte.store import init_schema


def test_keys_on_page_matches_spelling_variants() -> None:
    wanted = {"L814A", "UB190", "81724"}
    assert keys_on_page("DIAMOND DRILL RECORD  HOLE NO. L-81-4A  sheet 1", wanted) == {"L814A"}
    assert keys_on_page("SONDAGE : U-B-1-90 PAGE 3", wanted) == {"UB190"}
    assert keys_on_page("Journal No. 817-24", wanted) == {"81724"}
    assert keys_on_page("depth 459 feet, 1981", wanted) == set()


def _db(tmp_path: Path, pages: list[str]) -> duckdb.DuckDBPyConnection:
    pdf = pymupdf.open()
    for text in pages:
        pdf.new_page().insert_text((72, 72), text)
    path = tmp_path / "r.pdf"
    pdf.save(str(path))
    con = duckdb.connect()
    init_schema(con)
    con.execute("insert into documents (doc_id, local_path, status) values ('GM 1', ?, 'ok')", [str(path)])
    for i, _ in enumerate(pages, start=1):
        con.execute("insert into page_triage values ('GM 1', ?, 'drill_log', true, 'h', null, '', 10)", [i])
    for sid, hid in ((1, "S-2-8"), (2, "S-2-9"), (3, "S-2-10")):
        con.execute(
            "insert into sigeom_holes (sigeom_id, hole_id, hole_key, report) values (?, ?, ?, 'GM 1')",
            [sid, hid, hid.replace("-", "")],
        )
    return con


def test_holes_and_continuation_pages_are_queued(tmp_path: Path) -> None:
    con = _db(tmp_path, [
        "DIAMOND DRILL HOLE S-2-8 LOG 0.0 -- 43.0 Casing",
        "43.0 -- 60.0 tuff (continued)",
        "DIAMOND DRILL HOLE S-2-9 LOG 0.0 -- 45.0 Casing",
        "155.0 -- 209.0 end of hole",
        "DIAMOND DRILL HOLE S-2-10 LOG",
    ])  # fmt: skip
    c = fill_queue(con, ["GM 1"], per_report=2, max_pages=4)
    assert c == {"reports": 1, "holes": 2, "pages": 4, "no_id_reports": 0}
    q = con.execute("select page, hole_key from extract_queue order by page").fetchall()
    assert q == [(1, "S28"), (2, "S28"), (3, "S29"), (4, "S29")]


def test_report_without_readable_numbers_gets_fallback_pages(tmp_path: Path) -> None:
    con = _db(tmp_path, ["illegible handwriting", "more handwriting", "even more"])
    c = fill_queue(con, ["GM 1"], per_report=2, max_pages=4)
    assert c["no_id_reports"] == 1 and c["pages"] == 2
    reasons = {r[0] for r in con.execute("select reason from extract_queue").fetchall()}
    assert reasons == {"no_id_found"}
