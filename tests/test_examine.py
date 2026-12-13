from __future__ import annotations

from pathlib import Path

import pytest

from carotte.sources.examine import folder_name, main_report, normalize_doc_id, parse_index

FIXTURE = Path(__file__).parent / "fixtures" / "examine_index_GM08416B.html"  # real, 2026-12-13


@pytest.mark.parametrize(
    ("raw", "norm", "folder"),
    [
        ("GM 08416-B", "GM 08416-B", "GM08416B"),
        ("GM08416B", "GM 08416-B", "GM08416B"),
        ("gm 8416-b", "GM 08416-B", "GM08416B"),
        ("GM 69375", "GM 69375", "GM69375"),
        ("GM 00883-B", "GM 00883-B", "GM00883B"),
    ],
)
def test_doc_id_normalization(raw: str, norm: str, folder: str) -> None:
    assert normalize_doc_id(raw) == norm
    assert folder_name(raw) == folder


def test_rejects_non_gm() -> None:
    with pytest.raises(ValueError):
        normalize_doc_id("CG 032C/04")


def test_parse_index_and_pick_main_report() -> None:
    base = "https://gq.mines.gouv.qc.ca/documents/EXAMINE/GM08416B/"
    files = parse_index(FIXTURE.read_text(encoding="utf-8"), base)
    names = [f.name for f in files]
    assert names == ["GM08416B.pdf", "GM08416BPLAN_1-20.pdf"]
    assert files[1].is_plan and files[1].approx_bytes > 300 * 1024**2
    main = main_report(files, "GM 08416-B")
    assert main is not None and main.url == base + "GM08416B.pdf"
