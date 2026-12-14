"""Stages 2 and 3: page triage, then page images + words for the pages worth extracting.

Triage reads the PDF's own text layer (ADR-005). OCR renders a 200 dpi PNG only for
pages triage marked as tables or logs (the viewer renders other pages from the PDF
itself), and stores the text-layer words with their boxes for evidence highlighting.
Pages without a text layer are recorded with text_source='none' for a later
Tesseract pass.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import duckdb

from carotte.log import get_logger
from carotte.pdf import open_pdf
from carotte.sources.examine import folder_name
from carotte.stages.triage import EXTRACTABLE, classify_text

log = get_logger(__name__)

TRIAGE_METHOD = "heuristic-v1"
RENDER_DPI = 200
_CLEAN = re.compile(r"^(?:[A-Za-zÀ-ÿ]{2,}[.,:;]?|\d+(?:[.,]\d+)?[.,:;]?|[-–()/%°'\"]+)$")


def text_quality(words: list[str]) -> float:
    """Share of tokens that look like clean words or numbers. Cheap OCR-noise signal:
    typed logs score about 0.8+, garbled table pages lower."""
    if not words:
        return 0.0
    return sum(1 for w in words if _CLEAN.match(w)) / len(words)


def triage_document(con: duckdb.DuckDBPyConnection, doc_id: str, pdf_path: Path) -> int:
    with open_pdf(pdf_path) as pdf:
        rows = []
        for i, page in enumerate(pdf, start=1):
            text = page.get_text("text")
            r = classify_text(text)
            rows.append(
                (
                    doc_id,
                    i,
                    r.label,
                    r.confident,
                    TRIAGE_METHOD,
                    json.dumps(r.scores),
                    "; ".join(r.reasons),
                    len(text.strip()),
                )
            )
    con.execute("delete from page_triage where doc_id = ? and method = ?", [doc_id, TRIAGE_METHOD])
    con.executemany("insert into page_triage values (?, ?, ?, ?, ?, ?, ?, ?)", rows)
    return len(rows)


def _extractable_pages(con: duckdb.DuckDBPyConnection, doc_id: str) -> list[int]:
    labels = list(EXTRACTABLE)
    rows = con.execute(
        "select page from page_triage where doc_id = ? and list_contains(?, label) order by page",
        [doc_id, labels],
    ).fetchall()
    return [int(r[0]) for r in rows]


def ocr_document(
    con: duckdb.DuckDBPyConnection, doc_id: str, pdf_path: Path, data_dir: Path, queued_only: bool = False
) -> int:
    """Render and store the extractable pages of one document (or only its pages in
    `extract_queue`). Idempotent per page."""
    out_dir = data_dir / "ocr" / folder_name(doc_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    done = {int(r[0]) for r in con.execute("select page from pages where doc_id = ?", [doc_id]).fetchall()}
    wanted = _extractable_pages(con, doc_id)
    if queued_only:
        queued = {
            int(r[0])
            for r in con.execute("select page from extract_queue where doc_id = ?", [doc_id]).fetchall()
        }
        wanted = [p for p in wanted if p in queued]
    todo = [p for p in wanted if p not in done]
    with open_pdf(pdf_path) as pdf:
        for pno in todo:
            _ocr_page(con, doc_id, pdf[pno - 1], pno, out_dir)
    log.info("ocr.done", doc_id=doc_id, pages=len(todo), skipped_existing=len(done))
    return len(todo)


def _ocr_page(con: duckdb.DuckDBPyConnection, doc_id: str, page: Any, pno: int, out_dir: Path) -> None:
    png = out_dir / f"p{pno:04d}.png"
    pix = page.get_pixmap(dpi=RENDER_DPI)
    pix.save(png)
    sha = hashlib.sha256(png.read_bytes()).hexdigest()
    words = page.get_text("words")  # (x0, y0, x1, y1, word, block, line, word_no)
    text = page.get_text("text")
    tokens = [w[4] for w in words]
    con.execute(
        "insert or replace into pages values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            doc_id,
            pno,
            float(page.rect.width),
            float(page.rect.height),
            RENDER_DPI,
            str(png),
            sha,
            text,
            "pdf_text_layer" if tokens else "none",
            len(tokens),
            text_quality(tokens),
        ],
    )
    con.execute("delete from page_words where doc_id = ? and page = ?", [doc_id, pno])
    if words:
        con.executemany(
            "insert into page_words values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(doc_id, pno, i, w[0], w[1], w[2], w[3], w[4], w[5], w[6]) for i, w in enumerate(words)],
        )
