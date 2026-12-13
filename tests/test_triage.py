from __future__ import annotations

from carotte.stages.triage import EXTRACTABLE, classify_text

# Short excerpts in the style of the real text layers seen in Phase 0 (noisy OCR kept).
TYPED_LOG_1937 = """DIAMOND DRILL HOLE S-2-9 LOG
0.0 -- 45.0 --- Casing.
45.0 -- 46.3 --- Sheared & altered tuff.
46.3 -- 47.0 --- Core lost.
47.0 -- 48.2 Sheared & altered tuff.
48.2 -- 50.0 -- Core lost.
50.0 -- 51.7 --- Very sheared fine grained andesite.
51.7 -- 53,4 --- Core lost
53.4 -- 67.8 --- Very sheared fine grained andesite or tuff."""

ASSAY_1950 = """WILDOR GOLD MINES LTD. ASSAY REPORT: (cont'd). Sludge:
From To Oz. Au/T. From To Oz. Au/T.
70 80 Trace 580 590 Nil 80 90 0.005 590 600 Nil 90 100 Nil 600 610 Trace
100 110 Trace 610 620 0.01 110 120 Nil 620 630 0.005 120 130 0.01 630 640 Nil
140 150 0.005 150 160 0.01 160 170 0.01 170 180 0.005 180 190 0.005"""

FRENCH_LOG_1991 = """PROJET : BOURLAMAQUE SONDAGE : II-B-1-90 PAGE : 3
DE (pi) A (pi) DESCRIPTION ÉCHANTILLON DE (pi) A (pi) LONG. (pi) Au (ppb) Au (g/t)
329.58 345.41 BASALTE: 293251 339.00 341.21 2.21 0.07
Vert foncé, massif, cisaillement à 25-30° par rapport à l'axe de la carotte,
injecté de veinule de quartz-albite. Présence locale de sulfures (pyrite, pyrrhotite)."""

PROSE_1999 = """generally weakly strained. Another band of schist was also present further down
the hole. Ishikawa Indices are fairly low for most of the hole except in the zone where
ratios are higher. Sericite indices are variable but they are generally high in the shear
zone and at the bottom of the hole. Higher sericite indices are associated with the zone.
The zones were intersected in several holes and the program recommended follow up work
along strike to the east of the property where the favourable horizon is not tested."""


def test_typed_log_is_drill_log() -> None:
    r = classify_text(TYPED_LOG_1937)
    assert r.label == "drill_log", r


def test_assay_sheet_is_assay_table() -> None:
    r = classify_text(ASSAY_1950)
    assert r.label == "assay_table", r


def test_french_log_is_extractable() -> None:
    r = classify_text(FRENCH_LOG_1991)
    assert r.label in EXTRACTABLE, r


def test_prose_is_text() -> None:
    r = classify_text(PROSE_1999)
    assert r.label == "text", r


def test_empty_page_is_not_confident() -> None:
    r = classify_text("  ")
    assert not r.confident
