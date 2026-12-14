"""Choose which pages to extract (ADR-016): a few SIGÉOM-listed holes per report, not whole reports.

For each report, without any model:
1. the hole numbers SIGÉOM lists for that report (so every extracted hole gets the automatic
   length/azimuth/dip checks);
2. the extractable pages (triage) whose text prints one of those numbers, compared as
   separator-free keys, so "L-81-4A", "L 81-4A" and "L814A" all match;
3. the pages that follow a hole's first page and print no other hole number (continuation
   sheets), up to `max_pages` per hole.
The first `per_report` holes found, in page order, go into `extract_queue`. A report where no
hole number can be read (handwriting, poor OCR) gets its first extractable pages, marked
`no_id_found`, so it is still represented.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import duckdb

from carotte.log import get_logger
from carotte.pdf import open_pdf
from carotte.stages.normalize import hole_key
from carotte.stages.triage import EXTRACTABLE

log = get_logger(__name__)
_CANDIDATE = re.compile(r"(?:[A-Za-z]{1,4}[\s.-]?){0,2}\d{1,3}(?:[\s.-]\d{1,3}){0,3}[A-Za-z]?")
_SPLIT = re.compile(r"[\s.-]+")


@dataclass
class Selection:
    doc_id: str
    holes: dict[str, list[int]]  # hole key -> pages
    fallback_pages: list[int]


def keys_on_page(text: str, wanted: set[str]) -> set[str]:
    """Which of the wanted hole keys appear in the page text (exact key of a token run)."""
    found: set[str] = set()
    for m in _CANDIDATE.finditer(text):
        parts = [x for x in _SPLIT.split(m.group(0)) if x]
        # try the whole match, then without its leading words ("HOLE S-2-9" -> "S-2-9")
        for i in range(len(parts)):
            k = hole_key("-".join(parts[i:]))
            if k and k in wanted:
                found.add(k)
                break
    return found


def select_document(
    con: duckdb.DuckDBPyConnection, doc_id: str, per_report: int = 2, max_pages: int = 4, fallback: int = 2
) -> Selection:
    wanted = {
        str(k)
        for (k,) in con.execute(
            "select distinct hole_key from sigeom_holes where report = ? and hole_key is not null "
            "and length(hole_key) >= 2",
            [doc_id],
        ).fetchall()
    }
    pages = [
        int(p)
        for (p,) in con.execute(
            "select page from page_triage where doc_id = ? and list_contains(?, label) order by page",
            [doc_id, list(EXTRACTABLE)],
        ).fetchall()
    ]
    row = con.execute("select local_path from documents where doc_id = ?", [doc_id]).fetchone()
    if not row or not pages:
        return Selection(doc_id, {}, [])
    holes: dict[str, list[int]] = {}
    current: str | None = None
    with open_pdf(Path(row[0])) as pdf:
        for p in pages:
            found = keys_on_page(pdf[p - 1].get_text("text"), wanted)
            new = sorted(found - set(holes))
            if new:
                current = new[0]
                holes.setdefault(current, []).append(p)
            elif not found and current is not None and len(holes[current]) < max_pages:
                holes[current].append(p)  # continuation sheet of the current hole
            elif found:
                current = sorted(found)[0]
                if len(holes[current]) < max_pages and p not in holes[current]:
                    holes[current].append(p)
    chosen = dict(list(holes.items())[:per_report])
    fb = [] if chosen else pages[:fallback]
    return Selection(doc_id, chosen, fb)


def fill_queue(
    con: duckdb.DuckDBPyConnection, doc_ids: list[str], per_report: int = 2, max_pages: int = 4
) -> dict[str, int]:
    counts = {"reports": 0, "holes": 0, "pages": 0, "no_id_reports": 0}
    for doc_id in doc_ids:
        sel = select_document(con, doc_id, per_report, max_pages)
        con.execute("delete from extract_queue where doc_id = ?", [doc_id])
        rows: list[tuple[str, int, str | None, str]] = [
            (doc_id, p, k, "hole_pages") for k, ps in sel.holes.items() for p in ps
        ]
        rows += [(doc_id, p, None, "no_id_found") for p in sel.fallback_pages]
        if rows:
            con.executemany("insert or replace into extract_queue values (?, ?, ?, ?)", rows)
        counts["reports"] += 1
        counts["holes"] += len(sel.holes)
        counts["pages"] += len({r[1] for r in rows})
        counts["no_id_reports"] += int(not sel.holes and bool(sel.fallback_pages))
        log.info("select.doc", doc_id=doc_id, holes=list(sel.holes), pages=len(rows))
    return counts
