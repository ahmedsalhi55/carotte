"""Text helpers for retrieval: tokens, language guess, chunks, snippets. French and English.

Tokens are lowercased and stripped of accents ("Géologie" and "geologie" match), decimal commas
become dots ("1,25" -> "1.25"), very common words are dropped, and a light plural rule maps
"veins"/"veines" towards "vein"/"veine". Nothing clever: easy to explain and to debug.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_STOP = frozenset(
    """a an and are as at be by for from has have in is it its of on or that the this to was were with
    which what who where when how many much does did do there their they than then into per
    au aux avec ce ces dans de des du elle en est et il ils la le les leur mais ou par pas pour qu que
    qui sa se ses son sont sur un une à été quel quelle quels quelles combien comment est-ce""".split()
)
_FR_HINTS = frozenset(
    "le la les des du est et dans pour avec sondage trou forage carotte quel quelle combien".split()
)
_EN_HINTS = frozenset("the and of is in for with hole drill which what how many core".split())
_TOKEN = re.compile(r"\d+(?:\.\d+)?|[a-z]+")


def fold(text: str) -> str:
    """Lowercase, strip accents, decimal comma to dot."""
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"(\d),(\d)", r"\1.\2", t)


def _stem(tok: str) -> str:
    if tok.isdigit() or len(tok) <= 4:
        return tok
    for suffix in ("s", "x"):
        if tok.endswith(suffix) and len(tok) - len(suffix) >= 4:
            return tok[: -len(suffix)]
    return tok


# Identifiers such as hole numbers: "AN-1", "L-81-4A", "SK13-15", "817-24", "W-2".
_IDENT = re.compile(
    r"\b(?=[a-z0-9-]*\d)(?=[a-z0-9-]*[a-z-])[a-z0-9]+(?:-[a-z0-9]+)+\b|\b[a-z]{1,4}\d+[a-z]?\b"
)


def tokens(text: str) -> list[str]:
    """Word tokens, plus one joined token per identifier ("L-81-4A" -> "l814a"), so a hole
    number still matches when its parts are common words or digits."""
    folded = fold(text)
    out = [_stem(t) for t in _TOKEN.findall(folded) if t not in _STOP]
    out += [m.replace("-", "") for m in _IDENT.findall(folded)]
    return out


def guess_language(text: str) -> str:
    """'fr' or 'en' from common words; English when unsure."""
    words = re.findall(r"[a-zàâçéèêëîïôûùüÿœ]+", text.lower())
    fr = sum(1 for w in words if w in _FR_HINTS) + 2 * sum(1 for c in text if c in "éèàçêù")
    en = sum(1 for w in words if w in _EN_HINTS)
    return "fr" if fr > en else "en"


@dataclass(frozen=True)
class Chunk:
    doc_id: str
    page: int
    chunk_no: int
    text: str

    @property
    def chunk_id(self) -> str:
        return f"{self.doc_id}|{self.page}|{self.chunk_no}"


def chunk_page(doc_id: str, page: int, text: str, size: int = 1200, overlap: int = 200) -> list[Chunk]:
    """Split a page's text into overlapping windows on word boundaries."""
    clean = re.sub(r"[ \t]+", " ", text).strip()
    if not clean:
        return []
    out: list[Chunk] = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + size)
        if end < len(clean):
            space = clean.rfind(" ", start + size // 2, end)
            end = space if space > start else end
        out.append(Chunk(doc_id, page, len(out), clean[start:end].strip()))
        if end >= len(clean):
            break
        start = max(end - overlap, start + 1)
    return out


def snippet(text: str, query: str, width: int = 240) -> str:
    """The part of `text` with the most query terms, for showing next to a citation."""
    q = set(tokens(query))
    words = text.split()
    if not words:
        return ""
    best_i, best = 0, -1
    span = 40
    for i in range(0, max(1, len(words) - span + 1), 5):
        hits = sum(1 for w in words[i : i + span] if set(tokens(w)) & q)
        if hits > best:
            best_i, best = i, hits
    out = " ".join(words[best_i : best_i + span])
    return (out[:width] + "…") if len(out) > width else out
