"""Deterministic conversions: numbers, depths, gold grades, angles.

Rules that every function follows:
- never guess: an ambiguous or unreadable input gives `None` plus a reason;
- never turn "trace" / "nil" / "<0.01" into 0;
- conversion factors are derived from unit definitions, not typed in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

# --- unit definitions -------------------------------------------------------------------
FOOT_M = 0.3048  # international foot (exact)
TROY_OZ_G = 31.1034768  # exact
SHORT_TON_T = 0.90718474  # 2000 lb, exact
DWT_G = TROY_OZ_G / 20  # pennyweight

OZ_PER_TON_TO_GPT = TROY_OZ_G / SHORT_TON_T  # 34.2857...
DWT_PER_TON_TO_GPT = DWT_G / SHORT_TON_T  # 1.71429...

Lang = Literal["fr", "en", "mixed", "unknown"]


@dataclass
class Parsed:
    value: float | None
    reasons: list[str] = field(default_factory=list)


# --- numbers ----------------------------------------------------------------------------
_NUM = re.compile(r"^[+-]?(\d{1,3}(?:[   ]\d{3})+|\d+)(?:([.,])(\d+))?$")


def parse_number(raw: str | None, lang: Lang = "unknown") -> Parsed:
    """'1,25' (fr) -> 1.25; '1 250' -> 1250; '1,250' is ambiguous unless the language says.

    In French documents a comma is a decimal mark. In English ones a comma followed by
    exactly three digits is a thousands separator. With no language, that case is ambiguous.
    """
    if raw is None:
        return Parsed(None, ["missing"])
    s = raw.strip().replace("−", "-").replace("–", "-")
    s = re.sub(r"\s*(°|º)$", "", s)
    m = _NUM.match(s)
    if not m:
        return Parsed(None, [f"not a number: {raw!r}"])
    int_part, sep, frac = m.group(1), m.group(2), m.group(3)
    sign = -1.0 if s.startswith("-") else 1.0
    int_digits = re.sub(r"[   ]", "", int_part)
    if sep is None:
        return Parsed(sign * float(int_digits))
    if sep == "," and len(frac) == 3 and lang != "fr":
        if lang == "en":
            return Parsed(sign * float(int_digits + frac))
        return Parsed(None, [f"ambiguous comma in {raw!r} (decimal or thousands?)"])
    return Parsed(sign * float(f"{int_digits}.{frac}"))


# --- depths -----------------------------------------------------------------------------
_FEET = {"ft", "ft.", "feet", "foot", "'", "pi", "pi.", "pieds", "pied", "(pi)", "(ft)", "(ft.)"}
_METRES = {"m", "m.", "metres", "meters", "mètres", "metre", "meter", "mètre", "(m)"}

DepthUnit = Literal["ft", "m"]


def parse_depth_unit(raw: str | None) -> DepthUnit | None:
    if raw is None:
        return None
    s = raw.strip().lower()
    # "Footage" (old English logs) and "métrage" (French) name the depth column by its unit.
    if s in _FEET or re.search(r"\b(feet|ft|pieds?|footage)\b|\(pi\)", s):
        return "ft"
    if s in _METRES or re.search(r"\b(m[eè]tres?|meters?|m[ée]trage)\b|\(m\)", s):
        return "m"
    return None


_FEET_INCHES = re.compile(r"""^(\d+(?:\.\d+)?)\s*['’]\s*(\d+(?:\.\d+)?)\s*(?:"|”|''|in\.?)$""")
_VULGAR = {"½": 0.5, "¼": 0.25, "¾": 0.75}


def depth_number(raw: str | None, lang: Lang) -> Parsed:
    """The printed number, reading '28½', '28 1/2' and feet-and-inches (92'2" -> 92.1667 ft)."""
    if raw is None:
        return Parsed(None, ["missing"])
    s = raw.strip()
    fi = _FEET_INCHES.match(s)
    if fi:
        return Parsed(float(fi[1]) + float(fi[2]) / 12, ["feet_inches"])
    s = _strip_depth_suffix(s) or ""
    m = re.fullmatch(r"(\d+)\s*([½¼¾])", s) or re.fullmatch(r"(\d+)\s+([1-3])/([24])", s)
    if m:
        frac = _VULGAR[m[2]] if m.lastindex == 2 else int(m[2]) / int(m[3])
        return Parsed(int(m[1]) + frac)
    return parse_number(s, lang)


def depth_to_m(raw: str | None, unit: DepthUnit | None, lang: Lang = "unknown") -> Parsed:
    num = depth_number(raw, lang)
    if num.value is None:
        return num
    if "feet_inches" in num.reasons and unit == "m":
        return Parsed(None, [f"feet-and-inches value {raw!r} on a page in metres"])
    if unit is None:
        return Parsed(None, ["depth unit unknown"])
    factor = FOOT_M if unit == "ft" else 1.0
    return Parsed(round(num.value * factor, 4))


_DEPTH_SUFFIX = re.compile(r"\s*(ft\.?|feet\.?|foot\.?|pieds?\.?|pi\.?|m[eè]tres?\.?|m\.?|')\s*$", re.I)


def _strip_depth_suffix(raw: str | None) -> str | None:
    if raw is None:
        return None
    return _DEPTH_SUFFIX.sub("", raw.strip())


# --- gold -------------------------------------------------------------------------------
@dataclass
class GoldValue:
    au_gpt: float | None
    below_detection: bool
    detection_limit_gpt: float | None
    reasons: list[str] = field(default_factory=list)


_BELOW_WORDS = re.compile(r"^(tr\.?|trace|traces|nil|n\.?d\.?|nd|bdl|<\s*d\.?l\.?|n/d)$", re.I)


_OZ_WORDS = re.compile(r"\b(oz|ozs|ounces?|onces?)\b")
_DWT_WORDS = re.compile(r"\b(dwts?|pennyweights?)\b")
_TON_WORDS = re.compile(r"\b(t|ton|tons|tonne|tonnes|st)\b")


def is_dollar_unit(raw_unit: str | None, raw_value: str | None = None) -> bool:
    """Old assay sheets give gold as a dollar value per ton ('$', 'Value', '$ per ton')."""
    u = (raw_unit or "").strip().lower()
    v = (raw_value or "").strip()
    return "$" in u or bool(re.search(r"\b(dollars?|value|valeur)\b", u)) or v.startswith("$")


def gold_unit_factor(raw_unit: str | None) -> float | None:
    """Multiplier from the printed unit to g/t, or None if the unit is not recognised.

    Ounces per ton are troy ounces per short ton, the North American convention of the period;
    long headers such as "ASSAY, OUNCES GOLD PER TON (ONCES D'OR PAR TONNE)" are read by their words.
    """
    if raw_unit is None or is_dollar_unit(raw_unit):
        return None
    words = re.sub(r"[^a-zà-ÿ/]+", " ", raw_unit.lower())
    u = re.sub(r"[\s.()]", "", raw_unit.lower())
    u = u.replace("au", "")
    if re.fullmatch(r"oz/?(t|ton|st|shortton)|ozpert(on)?|oz", u):
        return OZ_PER_TON_TO_GPT
    if re.fullmatch(r"dwts?(/?(t|ton))?", u):
        return DWT_PER_TON_TO_GPT
    if u in {"ppb", "ppb/t", "ppb/ton", "µg/kg", "ug/kg", "mg/t"}:
        return 1 / 1000
    if u in {"g/t", "g/mt", "gpt", "g/tm", "ppm", "ppm/t", "gm/t", "grams/t", "g/tonne"}:
        return 1.0
    if re.search(r"g/t|\bgrams?\b|\bgrammes?\b|\bppm\b|\bppb\b", words):
        return None  # a header naming two units (e.g. "g/t (oz/t)") is ambiguous: leave it to a reviewer
    has_ton = bool(_TON_WORDS.search(words.replace("/", " ")))
    if _OZ_WORDS.search(words.replace("/", " ")) and has_ton:
        return OZ_PER_TON_TO_GPT
    if _DWT_WORDS.search(words.replace("/", " ")) and has_ton:
        return DWT_PER_TON_TO_GPT
    return None


def dollars_to_gpt(raw_value: str, price_per_oz: float, lang: Lang = "unknown") -> Parsed:
    """A gold value in dollars per (short) ton, at a gold price in dollars per troy ounce, to g/t.

    $/ton divided by $/oz gives troy oz per short ton; times 34.2857 gives g/t. The price must be
    the one the report used, in the same currency as the printed values (a reviewer confirms it).
    """
    if price_per_oz <= 0:
        return Parsed(None, [f"gold price must be positive, got {price_per_oz}"])
    num = parse_number(raw_value.strip().lstrip("$").strip(), lang)
    if num.value is None:
        return num
    return Parsed(num.value / price_per_oz * OZ_PER_TON_TO_GPT)


def normalize_gold(
    raw_value: str | None, raw_unit: str | None, lang: Lang = "unknown", gold_price: float | None = None
) -> GoldValue:
    """Printed gold value to g/t. `gold_price` ($/oz, confirmed by a reviewer for the report) is used
    only for values printed as dollars per ton; without it they stay unconverted."""
    if raw_value is None or not raw_value.strip():
        return GoldValue(None, False, None, ["missing"])
    v = raw_value.strip()
    if _BELOW_WORDS.match(v.rstrip(".")) or _BELOW_WORDS.match(v):
        return GoldValue(None, True, None, [f"below detection as printed: {v!r}"])
    factor = gold_unit_factor(raw_unit)
    if v.startswith("<"):
        limit = parse_number(v[1:], lang)
        if limit.value is None or factor is None:
            return GoldValue(None, True, None, ["below detection; limit not convertible", *limit.reasons])
        return GoldValue(None, True, limit.value * factor)
    if is_dollar_unit(raw_unit, v):
        if gold_price is None:
            return GoldValue(None, False, None, ["gold given as a dollar value per ton; not converted"])
        conv = dollars_to_gpt(v, gold_price, lang)
        return GoldValue(
            conv.value, False, None, conv.reasons or [f"converted from dollars at {gold_price:g} $/oz"]
        )
    num = parse_number(v, lang)
    if num.value is None:
        return GoldValue(None, False, None, num.reasons)
    if factor is None:
        return GoldValue(None, False, None, [f"unknown gold unit {raw_unit!r}"])
    return GoldValue(num.value * factor, False, None)


# --- angles -----------------------------------------------------------------------------
_QUADRANT = re.compile(r"^(?P<a>[NS])\s*(?P<deg>\d+(?:[.,]\d+)?)?\s*°?\s*(?P<b>[EWO])?$", re.I)
_CARDINAL = {
    "N": 0.0,
    "NORTH": 0.0,
    "NORD": 0.0,
    "E": 90.0,
    "EAST": 90.0,
    "EST": 90.0,
    "S": 180.0,
    "SOUTH": 180.0,
    "SUD": 180.0,
    "W": 270.0,
    "WEST": 270.0,
    "O": 270.0,
    "OUEST": 270.0,
}


_FRACTION = {"½": ".5", "¼": ".25", "¾": ".75"}
_WORD_BEARING = re.compile(r"^(NORTH|SOUTH|NORD|SUD)\s*(\d+(?:[.,]\d+)?)\s*°?\s*(EAST|WEST|EST|OUEST)$")
_CORRECTED = re.compile(r"\s*\b(CORR\.?|CORRECTED|CORRIG[ÉE]E?)\s*$", re.I)


def _clean_angle(raw: str) -> tuple[str, list[str]]:
    """Normalise how old logs print angles, without changing their value.

    '48½°' -> '48.5°'; '9° 1/2' -> '9.5°'; '45 degrees' -> '45°'; 'South 42° West' -> 'S42°W';
    'Astr. North' (astronomic, i.e. true) -> 'NORTH'; '60° Corr' (a corrected reading) -> '60°'.
    Magnetic bearings ('Mag.') are left alone: they need a declination, so they stay unparsed.
    """
    notes: list[str] = []
    s = raw.strip()
    for k, v in _FRACTION.items():
        s = re.sub(rf"(\d)\s*{k}", rf"\g<1>{v}", s)
    s = re.sub(
        r"(\d+)\s*([°º])?\s*([1-3])/([24])\b",
        lambda m: f"{int(m[1]) + int(m[3]) / int(m[4]):g}{m[2] or ''}",
        s,
    )
    s = re.sub(r"\s*\b(degrees?|deg\.?|degr[ée]s?)\b\.?", "°", s, flags=re.I)
    if _CORRECTED.search(s):
        s = _CORRECTED.sub("", s)
        notes.append("printed as a corrected reading")
    s = re.sub(r"^\s*(astr\.?|astronomic(al)?|true)\s+", "", s, flags=re.I)
    m = _WORD_BEARING.match(s.upper())
    if m:
        s = f"{m[1][0]}{m[2]}°{'W' if m[3] in ('WEST', 'OUEST') else 'E'}"
    return s, notes


def parse_azimuth(raw: str | None, lang: Lang = "unknown") -> Parsed:
    """'180', '360' (north, returned as 0), 'N45E', 'S30W', 'N 20° O', 'North', 'South 42° West'."""
    if raw is None:
        return Parsed(None, ["missing"])
    raw, _ = _clean_angle(raw)
    s = raw.strip().upper().replace("°", "° ").strip()
    if s.rstrip("° ") in _CARDINAL:
        return Parsed(_CARDINAL[s.rstrip("° ")])
    m = _QUADRANT.match(s.replace(" ", ""))
    if m and m.group("deg") and m.group("b"):
        deg = float(m.group("deg").replace(",", "."))
        if deg > 90:
            return Parsed(None, [f"quadrant bearing over 90°: {raw!r}"])
        a, b = m.group("a"), m.group("b").replace("O", "W")
        az = {("N", "E"): deg, ("S", "E"): 180 - deg, ("S", "W"): 180 + deg, ("N", "W"): 360 - deg}[(a, b)]
        return Parsed(az % 360)
    num = parse_number(raw, lang)
    if num.value is None:
        return num
    if not 0 <= num.value <= 360:
        return Parsed(num.value, [f"azimuth out of 0-360: {num.value}"])
    return Parsed(num.value % 360)


def parse_dip(raw: str | None, lang: Lang = "unknown") -> Parsed:
    """Return dip with downward = negative. A positive printed dip is assumed downward
    (surface holes) and flagged, because underground holes can point up."""
    notes: list[str] = []
    if raw is not None:
        raw, notes = _clean_angle(raw)
    num = parse_number(raw, lang)
    if num.value is None:
        return num
    if num.value > 0:
        return Parsed(-num.value, ["dip_sign_assumed: printed positive, stored as downward", *notes])
    return Parsed(num.value, notes)


def azimuth_difference(a: float, b: float) -> float:
    """Smallest angle between two azimuths (359 vs 1 -> 2)."""
    d = abs(a - b) % 360
    return min(d, 360 - d)
