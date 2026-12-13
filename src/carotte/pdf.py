"""Thin typed wrapper around PyMuPDF (which ships only partial type hints)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf


def open_pdf(path: Path) -> Any:
    return pymupdf.open(path)


def page_count(path: Path) -> int:
    with open_pdf(path) as doc:
        return int(doc.page_count)


def png_for_model(path: Path, max_side: int) -> bytes:
    """PNG bytes with the long side at most `max_side` pixels (aspect ratio kept)."""
    pix = pymupdf.Pixmap(str(path))
    long_side = max(pix.width, pix.height)
    if long_side <= max_side:
        return path.read_bytes()
    factor = long_side / max_side
    shrink = 0
    while 2 ** (shrink + 1) <= factor:
        shrink += 1
    if shrink:
        pix.shrink(shrink)  # halves the size `shrink` times (fast, good quality on scans)
    if max(pix.width, pix.height) > max_side:
        doc = pymupdf.open()
        page = doc.new_page(width=pix.width, height=pix.height)
        page.insert_image(page.rect, pixmap=pix)
        zoom = max_side / max(pix.width, pix.height)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
    data: bytes = pix.tobytes("png")
    return data
