"""One test per normalisation gotcha in CLAUDE.md section 5. Real strings from the
Phase 0 sample are used where possible (see docs/RECON.md section 6)."""

from __future__ import annotations

from datetime import date

import pytest

from carotte.normalize.ids import normalize_hole_id, parse_date
from carotte.normalize.units import (
    DWT_PER_TON_TO_GPT,
    OZ_PER_TON_TO_GPT,
    azimuth_difference,
    depth_to_m,
    gold_unit_factor,
    is_dollar_unit,
    normalize_gold,
    parse_azimuth,
    parse_depth_unit,
    parse_dip,
    parse_number,
)

# --- feet to metres ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw_unit", "expected"),
    [
        ("Ft.", "ft"),
        ("(pi)", "ft"),
        ("pieds", "ft"),
        ("DEPTH FEET", "ft"),
        ("m", "m"),
        ("(m)", "m"),
        ("mètres", "m"),
        ("FOOTAGE", "ft"),
        ("Footage", "ft"),
        ("Métrage", "m"),
        ("metrage", "m"),
        ("'", "ft"),
        ("furlongs", None),
        (None, None),
    ],
)
def test_depth_unit_detection(raw_unit: str | None, expected: str | None) -> None:
    assert parse_depth_unit(raw_unit) == expected


def test_feet_to_metres() -> None:
    assert depth_to_m("459", "ft").value == pytest.approx(139.9032)
    assert depth_to_m("459'", "ft").value == pytest.approx(139.9032)
    assert depth_to_m("329.58", "ft").value == pytest.approx(100.4560, abs=1e-4)


def test_metres_unchanged() -> None:
    assert depth_to_m("388.25", "m").value == 388.25


def test_unknown_depth_unit_is_null_not_guessed() -> None:
    r = depth_to_m("45.0", None)
    assert r.value is None and "unit unknown" in r.reasons[0]


# --- gold units -------------------------------------------------------------------------


def test_gold_factors_from_definitions() -> None:
    assert pytest.approx(34.2857, abs=1e-4) == OZ_PER_TON_TO_GPT
    assert pytest.approx(1.7143, abs=1e-4) == DWT_PER_TON_TO_GPT


@pytest.mark.parametrize(
    ("value", "unit", "gpt"),
    [
        ("0.24", "Oz/ton", 0.24 * OZ_PER_TON_TO_GPT),
        ("0.005", "Oz. Au/T.", 0.005 * OZ_PER_TON_TO_GPT),
        ("3", "dwt", 3 * DWT_PER_TON_TO_GPT),
        ("9200", "ppb", 9.2),
        ("0.07", "g/t", 0.07),
        ("0.02", "(PPM)", 0.02),
    ],
)
def test_gold_conversion(value: str, unit: str, gpt: float) -> None:
    g = normalize_gold(value, unit)
    assert g.au_gpt == pytest.approx(gpt, rel=1e-6)
    assert not g.below_detection


@pytest.mark.parametrize("raw", ["Trace", "tr", "Tr.", "Nil", "nil", "N.D.", "nd", "Nil.", "Trace."])
def test_trace_and_nil_are_below_detection_never_zero(raw: str) -> None:
    g = normalize_gold(raw, "Oz/ton")
    assert g.below_detection is True
    assert g.au_gpt is None  # not 0.0


def test_less_than_keeps_detection_limit() -> None:
    g = normalize_gold("<0.01", "PPM")
    assert g.below_detection and g.au_gpt is None
    assert g.detection_limit_gpt == pytest.approx(0.01)
    g2 = normalize_gold("< 5", "ppb")
    assert g2.detection_limit_gpt == pytest.approx(0.005)


def test_unknown_gold_unit_gives_null() -> None:
    g = normalize_gold("1.5", "cubits")
    assert g.au_gpt is None and "unknown gold unit" in g.reasons[0]
    assert gold_unit_factor(None) is None


def test_ocr_garbage_is_not_repaired() -> None:
    # Strings seen in the existing text layer of GM 01130.
    for raw in ["ç).01", "1C0", "7.5.7."]:
        assert normalize_gold(raw, "Oz/ton").au_gpt is None


# --- French decimal comma ---------------------------------------------------------------


def test_french_decimal_comma() -> None:
    assert parse_number("1,25", "fr").value == 1.25
    assert parse_number("1,25").value == 1.25  # two decimals: unambiguous
    assert parse_number("53,4", "en").value == 53.4


def test_comma_with_three_digits_is_ambiguous_without_language() -> None:
    assert parse_number("1,250").value is None
    assert parse_number("1,250", "fr").value == 1.25
    assert parse_number("1,250", "en").value == 1250


def test_spaces_as_thousands() -> None:
    assert parse_number("1 250").value == 1250
    assert parse_number("1 250,5", "fr").value == 1250.5


def test_french_gold_value() -> None:
    assert normalize_gold("1,25", "g/t", "fr").au_gpt == 1.25


# --- French and English dates -----------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("15 mars 1981", date(1981, 3, 15)),
        ("1er mai 1962", date(1962, 5, 1)),
        ("Déc. 1962", None),
        ("March 15, 1981", date(1981, 3, 15)),
        ("July 20, 1939", date(1939, 7, 20)),
        ("1981-03-15", date(1981, 3, 15)),
        ("25/03/1981", date(1981, 3, 25)),
        ("05/03/1981", None),  # day/month order unknown
        ("05/03/81", None),
    ],
)
def test_dates(raw: str, expected: date | None) -> None:
    assert parse_date(raw)[0] == expected


# --- dip and azimuth --------------------------------------------------------------------


def test_dip_negative_kept() -> None:
    r = parse_dip("-60°")
    assert r.value == -60 and not r.reasons


def test_positive_dip_stored_downward_and_flagged() -> None:
    r = parse_dip("45")
    assert r.value == -45
    assert r.reasons and r.reasons[0].startswith("dip_sign_assumed")


@pytest.mark.parametrize(
    ("raw", "az"),
    [
        ("180", 180.0),
        ("360", 0.0),
        ("N45E", 45.0),
        ("S30W", 210.0),
        ("N 20° O", 340.0),
        ("S 10 E", 170.0),
        ("North", 0.0),
        ("Nord", 0.0),
        ("0", 0.0),
    ],
)
def test_azimuth_parsing(raw: str, az: float) -> None:
    assert parse_azimuth(raw).value == pytest.approx(az)


def test_azimuth_out_of_range_is_flagged() -> None:
    assert parse_azimuth("999").reasons


def test_azimuth_difference_wraps() -> None:
    assert azimuth_difference(359, 1) == 2
    assert azimuth_difference(0, 180) == 180


# --- hole ID variants -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "norm"),
    [
        ("S-12", "S-12"),
        ("S12", "S-12"),
        ("s 12", "S-12"),
        ("Trou no 12", "12"),
        ("DDH 12", "12"),
        ("D.D.H. No. 12", "12"),
        ("No. 12", "12"),
        ("W84-05", "W-84-5"),
        ("W84-5", "W-84-5"),
        ("L-81-4A", "L-81-4-A"),
        ("Sondage : II-B-1-90", "II-B-1-90"),
    ],
)
def test_hole_id_variants(raw: str, norm: str) -> None:
    assert normalize_hole_id(raw) == norm


@pytest.mark.parametrize(
    "unit",
    [
        "ASSAY, OUNCES GOLD PER TON",
        "OUNCES GOLD PER TON (ONCES D'OR PAR TONNE)",
        "Oz. per ton",
        "onces par tonne",
    ],
)
def test_long_ounce_headers_are_oz_per_short_ton(unit: str) -> None:
    assert gold_unit_factor(unit) == pytest.approx(OZ_PER_TON_TO_GPT)


@pytest.mark.parametrize("unit", ["Au g/t (oz/t)", "oz/t or grams"])
def test_header_with_two_units_is_ambiguous(unit: str) -> None:
    assert gold_unit_factor(unit) is None


@pytest.mark.parametrize(("value", "unit"), [("2.80", "$"), ("$1.40", None), ("0.70", "Value $")])
def test_dollar_values_are_never_converted(value: str, unit: str | None) -> None:
    assert is_dollar_unit(unit, value)
    g = normalize_gold(value, unit)
    assert g.au_gpt is None and not g.below_detection
    assert "dollar value" in g.reasons[0]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("S 9° 1/2 W", 189.5),
        ("South 42° West", 222.0),
        ("Nord 20° Ouest", 340.0),
        ("Astr. South", 180.0),
        ("Astr. North", 0.0),
    ],
)
def test_azimuth_forms_seen_in_old_logs(raw: str, expected: float) -> None:
    assert parse_azimuth(raw).value == pytest.approx(expected)


def test_magnetic_bearing_is_not_parsed() -> None:
    # needs the magnetic declination of the day: a reviewer decides
    assert parse_azimuth("Mag. North").value is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("45 degrees", -45.0), ("48½°", -48.5), ("45 degrés", -45.0), ("60° Corr", -60.0), ("-47", -47.0)],
)
def test_dip_forms_seen_in_old_logs(raw: str, expected: float) -> None:
    assert parse_dip(raw).value == pytest.approx(expected)


def test_corrected_dip_reading_is_noted() -> None:
    assert "printed as a corrected reading" in parse_dip("63° Corr").reasons


@pytest.mark.parametrize(("raw", "expected"), [("953 feet.", 290.4744), ("230 pieds", 70.104)])
def test_depth_suffix_words(raw: str, expected: float) -> None:
    assert depth_to_m(raw, "ft").value == pytest.approx(expected)


@pytest.mark.parametrize(
    ("raw", "feet"),
    [
        ("28½", 28.5),
        ("37½'", 37.5),
        ("28 1/2", 28.5),
        ("92'2\"", 92 + 2 / 12),
        ("8'6\"", 8.5),
        ("125'9\"", 125.75),
    ],
)
def test_half_feet_and_feet_inches(raw: str, feet: float) -> None:
    assert depth_to_m(raw, "ft").value == pytest.approx(round(feet * 0.3048, 4))


def test_feet_inches_on_a_metre_page_is_refused() -> None:
    r = depth_to_m("92'2\"", "m")
    assert r.value is None and "metres" in r.reasons[0]


def test_dollar_value_converts_only_with_a_price() -> None:
    assert normalize_gold("7.00", "$").au_gpt is None
    g = normalize_gold("$7.00", None, gold_price=35.0)
    assert g.au_gpt == pytest.approx(0.2 * OZ_PER_TON_TO_GPT)
    assert normalize_gold("2.80", "$", gold_price=20.67).au_gpt == pytest.approx(
        2.80 / 20.67 * OZ_PER_TON_TO_GPT
    )
    assert normalize_gold("Nil", "$", gold_price=35.0).below_detection
