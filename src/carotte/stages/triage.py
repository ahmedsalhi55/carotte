"""Stage 2, triage: classify each page with cheap keyword heuristics (no Claude).

Labels: drill_log | assay_table | collar_table | survey_table | map | text | other.
`confident=False` means the heuristics disagree or see too little; those pages go
to the local Ollama model later (never to Claude).

The input is the PDF's existing text layer, which is noisy on old scans, so the
rules look for robust signals (headers, units, runs of numbers), not exact layouts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

LABELS = ("drill_log", "assay_table", "collar_table", "survey_table", "map", "text", "other")
EXTRACTABLE = frozenset({"drill_log", "assay_table", "collar_table", "survey_table"})

_LOG_HEADERS = re.compile(
    r"diamond\s+drill\s+(record|log|hole)|drill\s+log|journal\s+(de|des)\s+sondages?|"
    r"log\s+of\s+(diamond\s+)?drill|description\s+du\s+sondage|lithology\s+report|"
    r"\bDDH\b|\bsondage\s*:|\bhole\s+no\b|\btrou\s+no\b",
    re.I,
)
_LOG_WORDS = re.compile(
    r"\b(from|to|de|à|depth|profondeur|formation|description|core|carotte|casing|"
    r"core\s+lost|tubage|mort[s]?[- ]terrains?|overburden|fin\s+du\s+trou|end\s+of\s+hole|"
    r"schist|andesite|tuff|diorite|basalte?|granodiorite|quartz|pyrite|veine?s?|sheared)\b",
    re.I,
)
_ASSAY_WORDS = re.compile(
    r"\b(assays?|analyses?|certificate|certificat|sample|échantillon|oz\.?\s*/\s*t(on)?|"
    r"dwt|g/t|ppb|ppm|gold|\bor\b|trace|nil)\b|\bAu\b",
    re.I,
)
_COLLAR_WORDS = re.compile(
    r"\b(collar|orifice|elevation|élévation|latitude|departure|northing|easting|"
    r"azimut|azimuth|bearing|dip|plong[ée]e|pendage|utm|coordonn[ée]es)\b",
    re.I,
)
_SURVEY_WORDS = re.compile(
    r"\b(acid\s+test|tropari|survey|déviation|deviation|test\s+de\s+pendage)\b", re.I
)
_MAP_WORDS = re.compile(r"\b(scale|échelle|legend|légende|plan|section|km|miles?|claims?)\b", re.I)
_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?(?![\w])")
_INTERVAL = re.compile(r"\d+(?:[.,]\d+)?\s*(?:-{1,3}|–|à|to)\s*\d+(?:[.,]\d+)?")


@dataclass
class TriageResult:
    label: str
    confident: bool
    scores: dict[str, float] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)


def classify_text(text: str) -> TriageResult:
    words = re.findall(r"\S+", text)
    n_words = len(words)
    if n_words < 15:
        return TriageResult("map" if n_words else "other", False, {}, [f"only {n_words} words"])

    numbers = len(_NUMBER.findall(text))
    num_ratio = numbers / n_words
    intervals = len(_INTERVAL.findall(text))
    headers = len(_LOG_HEADERS.findall(text))
    log_w = len(_LOG_WORDS.findall(text))
    assay_w = len(_ASSAY_WORDS.findall(text))
    collar_w = len(_COLLAR_WORDS.findall(text))
    survey_w = len(_SURVEY_WORDS.findall(text))
    map_w = len(_MAP_WORDS.findall(text))

    scores = {
        "drill_log": 3.0 * headers + 0.6 * log_w + 0.5 * intervals,
        "assay_table": 1.2 * assay_w + 8.0 * num_ratio * (assay_w > 1),
        "collar_table": 1.0 * collar_w * (num_ratio > 0.15),
        "survey_table": 3.0 * survey_w * (num_ratio > 0.2),
        "map": 1.0 * map_w * (n_words < 150),
        # prose: many words, few numbers
        "text": max(0.0, (n_words / 25.0) * (1.0 - 3.0 * num_ratio)),
    }
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    (best, s1), (_, s2) = ranked[0], ranked[1]
    reasons = [
        f"words={n_words}",
        f"num_ratio={num_ratio:.2f}",
        f"intervals={intervals}",
        f"headers={headers}",
        f"assay_words={assay_w}",
    ]
    if s1 < 3.0:
        return TriageResult("other", False, scores, [*reasons, "weak signal"])
    confident = s1 >= 1.5 * s2
    return TriageResult(best, confident, scores, reasons)
