"""Hole IDs and dates."""

from __future__ import annotations

import re
from datetime import date

_PREFIXES = re.compile(
    r"^(?:d\.?d\.?h\.?|ddh|diamond\s+drill\s+hole|drill\s+hole|hole|trou|sondage|forage)"
    r"\s*(?:n[o°º]\.?|num[ée]ro|#)?\s*[:.]?\s*"
    r"|^(?:n[o°º]\.?|#)\s*",
    re.I,
)


def normalize_hole_id(raw: str) -> str:
    """Canonical hole ID used for matching. Keeps letters and number groups, drops
    generic prefixes and leading zeros, joins groups with '-'.

    'S-12', 'S12', 's 12' -> 'S-12'; 'Trou no 12', 'DDH 12', 'No. 12' -> '12';
    'W84-05' -> 'W-84-5'; 'L-81-4A' -> 'L-81-4-A'.
    """
    s = raw.strip()
    prev = None
    while prev != s:
        prev = s
        s = _PREFIXES.sub("", s).strip()
    groups = re.findall(r"[A-Za-z]+|\d+", s)
    if not groups:
        return raw.strip().upper()
    return "-".join(g.upper() if g.isalpha() else str(int(g)) for g in groups)


_MONTHS = {
    # French
    "janvier": 1,
    "janv": 1,
    "février": 2,
    "fevrier": 2,
    "févr": 2,
    "fevr": 2,
    "mars": 3,
    "avril": 4,
    "avr": 4,
    "mai": 5,
    "juin": 6,
    "juillet": 7,
    "juil": 7,
    "août": 8,
    "aout": 8,
    "septembre": 9,
    "sept": 9,
    "octobre": 10,
    "oct": 10,
    "novembre": 11,
    "nov": 11,
    "décembre": 12,
    "decembre": 12,
    "déc": 12,
    "dec": 12,
    # English
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}


def parse_date(raw: str | None) -> tuple[date | None, str | None]:
    """French and English dates. Returns (date, reason-if-None).

    '15 mars 1981', '1er mai 1962', 'March 15, 1981', '1981-03-15' are accepted.
    '05/03/81' is ambiguous (day/month order) unless one part is over 12.
    """
    if raw is None or not raw.strip():
        return None, "missing"
    s = raw.strip().lower().replace(",", " ")
    s = re.sub(r"\b(\d{1,2})(?:er|st|nd|rd|th)\b", r"\1", s)
    if m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s):
        return _safe(int(m[1]), int(m[2]), int(m[3]))
    if m := re.fullmatch(r"(\d{1,2})\s+([a-zéèûô]+)\.?\s+(\d{4})", s):
        return _named(m[2], int(m[1]), int(m[3]))
    if m := re.fullmatch(r"([a-zéèûô]+)\.?\s+(\d{1,2})\s+(\d{4})", s):
        return _named(m[1], int(m[2]), int(m[3]))
    if m := re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})", s):
        a, b, y = int(m[1]), int(m[2]), int(m[3])
        if y < 100:
            return None, f"two-digit year in {raw!r}"
        if a > 12 >= b:
            return _safe(y, b, a)
        if b > 12 >= a:
            return _safe(y, a, b)
        return None, f"ambiguous day/month order in {raw!r}"
    return None, f"unrecognised date {raw!r}"


def _named(month: str, day: int, year: int) -> tuple[date | None, str | None]:
    mo = _MONTHS.get(month.rstrip("."))
    if mo is None:
        return None, f"unknown month {month!r}"
    return _safe(year, mo, day)


def _safe(y: int, m: int, d: int) -> tuple[date | None, str | None]:
    try:
        return date(y, m, d), None
    except ValueError as exc:
        return None, str(exc)
