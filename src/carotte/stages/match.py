"""Stage 7, match: link extracted holes to SIGÉOM records and check them automatically.

Matching (within the same report number only, so hole names never collide across reports):
  exact_key   separator-free keys equal ('U-B-1-90' vs 'UB-1-90')
  core_size   the report appended the core size to the number ('E-170 AX' vs 'E-170');
              AX, BX, EX, NX (and -T), AQ, BQ, NQ, HQ, PQ after a digit, unique candidate
  suffix_key  one key ends with the other, at least 3 characters, unique candidate
              ('10-817-24' vs '817-24': the report prefixed the project number)

Checks on matched holes (CLAUDE.md section 6): length within 1 %, azimuth and dip within 2°.
A check is 'excluded' when the value used is not independent of SIGÉOM (the depth unit was
chosen from the SIGÉOM length), and 'n/a' when either side is missing.

Unit proposal: a matched hole with no printed depth unit gets the unit (ft or m) that makes
its deepest printed depth agree with the SIGÉOM length within 2 %, if exactly one does.
It is written to `unit_overrides` (source 'sigeom_length'), flagged, and normalize is re-run.
SIGÉOM collar coordinates are preferred for matched holes (coords_source='sigeom').
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime

import duckdb

from carotte.log import get_logger
from carotte.normalize.units import FOOT_M, azimuth_difference, parse_number
from carotte.stages.normalize import normalize_document

log = get_logger(__name__)
STAGE = "match"
LENGTH_TOL_PCT = 1.0
ANGLE_TOL_DEG = 2.0
UNIT_PROPOSAL_TOL_PCT = 2.0
_CORE_SIZE = re.compile(r"^(?P<base>.*\d)(?:[ABEN]XT?|[ABNHP]Q)$")


@dataclass
class Candidate:
    sigeom_id: float
    hole_id: str
    hole_key: str
    length_m: float | None
    azimuth: float | None
    dip: float | None


def pick(key: str, candidates: list[Candidate]) -> tuple[Candidate | None, str]:
    exact = [c for c in candidates if c.hole_key == key]
    if len(exact) == 1:
        return exact[0], "exact_key"
    if len(exact) > 1:
        return None, "ambiguous"
    core = _CORE_SIZE.match(key)
    if core:
        base = [c for c in candidates if c.hole_key == core["base"]]
        if len(base) == 1:
            return base[0], "core_size"
    if len(key) >= 3:
        suffix = [
            c for c in candidates
            if len(c.hole_key) >= 3 and (key.endswith(c.hole_key) or c.hole_key.endswith(key))
        ]  # fmt: skip
        if len(suffix) == 1:
            return suffix[0], "suffix_key"
        if len(suffix) > 1:
            return None, "ambiguous"
    return None, "none"


def propose_unit(max_depth_raw: float, sigeom_length_m: float) -> str | None:
    """'ft' or 'm' if exactly one makes the deepest depth match SIGÉOM within 2 %."""
    fits = [
        unit
        for unit, factor in (("ft", FOOT_M), ("m", 1.0))
        if abs(max_depth_raw * factor - sigeom_length_m) / sigeom_length_m * 100 <= UNIT_PROPOSAL_TOL_PCT
    ]
    return fits[0] if len(fits) == 1 else None


def _check(diff: float | None, tol: float) -> str:
    return "n/a" if diff is None else ("pass" if diff <= tol else "fail")


def _max_depth_raw(con: duckdb.DuckDBPyConnection, hole_uid: str, length_raw: str | None) -> float | None:
    vals: list[float] = []
    for (raw,) in con.execute(
        """select to_raw from lithology where hole_uid = ? union all
           select to_raw from assays where hole_uid = ? union all
           select depth_raw from surveys where hole_uid = ?""",
        [hole_uid, hole_uid, hole_uid],
    ).fetchall():
        v = parse_number(str(raw).strip().rstrip("'")).value if raw else None
        if v is not None:
            vals.append(v)
    if length_raw:
        v = parse_number(length_raw.strip().rstrip("'").split()[0]).value
        if v is not None:
            vals.append(v)
    return max(vals) if vals else None


def match_document(con: duckdb.DuckDBPyConnection, doc_id: str) -> dict[str, int]:
    cands = [
        Candidate(float(r[0]), str(r[1]), str(r[2]), r[3], r[4], r[5])
        for r in con.execute(
            "select sigeom_id, hole_id, hole_key, length_m, azimuth, dip from sigeom_holes "
            "where report = ? and hole_key is not null",
            [doc_id],
        ).fetchall()
    ]
    holes = con.execute(
        "select hole_uid, hole_key, length_raw, depth_unit_source from holes "
        "where doc_id = ? order by pages[1], hole_key",
        [doc_id],
    ).fetchall()

    # 1. Unit proposals for matched holes without any printed unit, then re-normalize.
    proposed = 0
    con.execute("delete from unit_overrides where doc_id = ? and source = 'sigeom_length'", [doc_id])
    for h_uid, key, length_raw, unit_source in holes:
        c, _ = pick(str(key), cands)
        if c is None or c.length_m is None or unit_source not in ("none", "sigeom_length"):
            continue
        max_raw = _max_depth_raw(con, str(h_uid), length_raw)
        unit = propose_unit(max_raw, c.length_m) if max_raw else None
        if unit:
            con.execute(
                "insert into unit_overrides values (?, ?, ?, 'sigeom_length', 'carotte match', ?, ?)",
                [doc_id, key, unit, datetime.now(UTC),
                 f"deepest printed depth {max_raw:g} {unit} vs SIGÉOM {c.length_m:g} m"],
            )  # fmt: skip
            proposed += 1
    if proposed:
        normalize_document(con, doc_id)

    # 2. Links and checks.
    rows = con.execute(
        "select hole_uid, hole_key, length_m, azimuth, dip, depth_unit_source from holes "
        "where doc_id = ? order by pages[1], hole_key",
        [doc_id],
    ).fetchall()
    con.execute(
        "delete from hole_matches where hole_uid in (select hole_uid from holes where doc_id = ?)",
        [doc_id],
    )
    con.execute("delete from flags where doc_id = ? and stage = ?", [doc_id, STAGE])
    canonical: dict[float, str] = {}
    counts = {"matched": 0, "unmatched": 0, "length_pass": 0, "length_fail": 0}
    now = datetime.now(UTC)
    for h_uid, key, length_m, az, dip, unit_source in rows:
        c, method = pick(str(key), cands)
        if c is None:
            counts["unmatched"] += 1
            con.execute(
                "insert into hole_matches (hole_uid, canonical_uid, method, matched_at) values (?, ?, ?, ?)",
                [h_uid, h_uid, method, now],
            )
            sev = "warning" if method == "ambiguous" else "info"
            con.execute(
                "insert into flags values (?, 'holes', ?, ?, ?, ?, ?)",
                [doc_id, h_uid, STAGE, f"sigeom_{method}" if method != "none" else "sigeom_no_match",
                 sev, f"No unique SIGÉOM hole in {doc_id} for this hole number ({method})."],
            )  # fmt: skip
            continue
        counts["matched"] += 1
        can = canonical.setdefault(c.sigeom_id, str(h_uid))
        if can != h_uid:
            con.execute(
                "insert into flags values (?, 'holes', ?, ?, 'same_sigeom_hole', 'info', ?)",
                [doc_id, h_uid, STAGE, f"Same SIGÉOM hole {c.hole_id} as another extracted hole "
                 "(different spelling of the number); shown as one hole."],
            )  # fmt: skip
        circular = unit_source == "sigeom_length"
        len_diff = (
            abs(length_m - c.length_m) / c.length_m * 100 if length_m is not None and c.length_m else None
        )
        az_diff = azimuth_difference(az, c.azimuth) if az is not None and c.azimuth is not None else None
        dip_diff = abs(dip - c.dip) if dip is not None and c.dip is not None else None
        length_check = "excluded" if circular and len_diff is not None else _check(len_diff, LENGTH_TOL_PCT)
        if length_check == "pass":
            counts["length_pass"] += 1
        if length_check == "fail":
            counts["length_fail"] += 1
        con.execute(
            "insert into hole_matches (hole_uid, canonical_uid, sigeom_id, sigeom_hole_id, method, "
            "length_sigeom_m, length_diff_pct, azimuth_sigeom, azimuth_diff, dip_sigeom, dip_diff, "
            "length_check, azimuth_check, dip_check, matched_at) "
            "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [h_uid, can, c.sigeom_id, c.hole_id, method, c.length_m, len_diff, c.azimuth, az_diff,
             c.dip, dip_diff, length_check, _check(az_diff, ANGLE_TOL_DEG),
             _check(dip_diff, ANGLE_TOL_DEG), now],
        )  # fmt: skip
        for name, chk, diff, unit in (
            ("length", length_check, len_diff, "%"),
            ("azimuth", _check(az_diff, ANGLE_TOL_DEG), az_diff, "°"),
            ("dip", _check(dip_diff, ANGLE_TOL_DEG), dip_diff, "°"),
        ):
            if chk == "fail":
                con.execute(
                    "insert into flags values (?, 'holes', ?, ?, ?, 'warning', ?)",
                    [doc_id, h_uid, STAGE, f"sigeom_{name}_mismatch",
                     f"{name} differs from SIGÉOM by {diff:.2f}{unit}"],
                )  # fmt: skip
        # Prefer SIGÉOM collar coordinates (CLAUDE.md section 5), and record that we did.
        con.execute(
            """update holes set easting = s.utm_e, northing = s.utm_n, coords_source = 'sigeom'
               from sigeom_holes s
               where holes.hole_uid = ? and s.sigeom_id = ? and s.utm_e is not null""",
            [h_uid, c.sigeom_id],
        )
    # Collar location is known only now (report coordinates or SIGÉOM's): flag holes without.
    for h_uid, grid, source in con.execute(
        "select hole_uid, grid_type, coords_source from holes where doc_id = ?", [doc_id]
    ).fetchall():
        if source == "sigeom":
            msg = "Collar coordinates taken from SIGÉOM (EPSG:26918), not from the report"
            if grid == "local_mine_grid":
                msg += "; the report gives local mine-grid values, kept as raw text"
            con.execute(
                "insert into flags values (?, 'holes', ?, ?, 'collar_from_sigeom', 'info', ?)",
                [doc_id, h_uid, STAGE, msg + "."],
            )
        elif source is None:
            why = " (local mine grid, not converted)" if grid == "local_mine_grid" else ""
            con.execute(
                "insert into flags values (?, 'holes', ?, ?, 'no_collar_location', 'warning', ?)",
                [doc_id, h_uid, STAGE, f"No usable collar location{why} and no SIGÉOM match."],
            )
    log.info("match.done", doc_id=doc_id, proposed_units=proposed, **counts)
    return {**counts, "proposed_units": proposed}
