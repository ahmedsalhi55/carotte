"""EXAMINE documents (GM statutory work reports) from gq.mines.gouv.qc.ca.

Access pattern verified 2026-12-13 (see docs/RECON.md):
    https://gq.mines.gouv.qc.ca/documents/EXAMINE/<FOLDER>/
is a plain Apache directory index. FOLDER is the report number without spaces or
hyphens: "GM 08416-B" -> "GM08416B". The folder holds the main report `<FOLDER>.pdf`
and, often, `<FOLDER>PLAN*.pdf` files (maps/sections, sometimes hundreds of MB).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from carotte.http import PoliteClient

BASE_URL = "https://gq.mines.gouv.qc.ca/documents/EXAMINE/"

_DOC_ID = re.compile(r"^\s*(GM)\s*0*(\d+)\s*-?\s*([A-Z]?)\s*$", re.IGNORECASE)
_INDEX_ROW = re.compile(
    r'<a href="(?P<name>[^"?/][^"]*)">[^<]*</a>\s*(?P<date>\d{4}-\d\d-\d\d \d\d:\d\d)\s+'
    r"(?P<size>[\d.]+[KMG]?)",
)
_UNIT = {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3}


@dataclass(frozen=True)
class RemoteFile:
    name: str
    url: str
    modified: str
    approx_bytes: int  # Apache index sizes are rounded ("3.2M")

    @property
    def is_plan(self) -> bool:
        return "PLAN" in self.name.upper()


def normalize_doc_id(raw: str) -> str:
    """'GM 8416-b' / 'GM08416B' / 'GM 08416-B' -> 'GM 08416-B' (SIGÉOM spelling)."""
    m = _DOC_ID.match(raw.replace("\u00a0", " ") if raw else "")
    if not m:
        raise ValueError(f"not a GM report number: {raw!r}")
    prefix, num, suffix = m.group(1).upper(), m.group(2), m.group(3).upper()
    out = f"{prefix} {int(num):05d}"
    return f"{out}-{suffix}" if suffix else out


def folder_name(doc_id: str) -> str:
    """'GM 08416-B' -> 'GM08416B' (the EXAMINE folder name)."""
    return normalize_doc_id(doc_id).replace(" ", "").replace("-", "")


def folder_url(doc_id: str) -> str:
    return f"{BASE_URL}{folder_name(doc_id)}/"


def parse_index(html: str, base: str) -> list[RemoteFile]:
    files = []
    for m in _INDEX_ROW.finditer(html):
        size = m.group("size")
        unit = size[-1] if size[-1] in "KMG" else ""
        number = float(size.rstrip("KMG"))
        files.append(
            RemoteFile(
                m.group("name"), base + m.group("name"), m.group("date"), int(number * _UNIT[unit])
            )
        )
    return files


def list_files(client: PoliteClient, doc_id: str) -> list[RemoteFile]:
    base = folder_url(doc_id)
    return parse_index(client.get_text(base), base)


def main_report(files: list[RemoteFile], doc_id: str) -> RemoteFile | None:
    """The main report PDF (not PLAN sheets, not the HTML link file)."""
    want = f"{folder_name(doc_id)}.pdf".upper()
    for f in files:
        if f.name.upper() == want:
            return f
    pdfs = [f for f in files if f.name.lower().endswith(".pdf") and not f.is_plan]
    return pdfs[0] if len(pdfs) == 1 else None
