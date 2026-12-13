"""Thin typed wrapper around PyMuPDF (which ships only partial type hints)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf


def open_pdf(path: Path) -> Any:
    return pymupdf.open(path)  # type: ignore[no-untyped-call]


def page_count(path: Path) -> int:
    with open_pdf(path) as doc:
        return int(doc.page_count)
