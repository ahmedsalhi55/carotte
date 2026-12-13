"""Stage 6, validate: rules produce flags, never deletions (CLAUDE.md section 5).

from < to · overlapping intervals (nested sub-units are info, partial overlaps warnings) · to <= hole length
(tolerance max(1 m, 2%)) · dip within -90..90 · azimuth within 0..360 · Au over 100 g/t
flagged for review. Each run replaces only this stage's flags for the document.
"""

from __future__ import annotations

import duckdb

from carotte.log import get_logger

log = get_logger(__name__)
STAGE = "validate"
OVERLAP_TOLERANCE_M = 0.01
AU_REVIEW_GPT = 100.0

_RULES: list[tuple[str, str]] = [
    (
        "from_not_less_than_to",
        """select '{t}', row_id, 'error', 'from ' || from_m || ' m is not less than to ' || to_m || ' m'
           from {t} where doc_id = $doc and from_m is not null and to_m is not null
           and from_m >= to_m""",
    ),
    (
        "beyond_hole_length",
        """select '{t}', r.row_id, 'warning',
                  'to ' || round(r.to_m, 2) || ' m is beyond the hole length '
                  || round(h.length_m, 2) || ' m'
           from {t} r join holes h using (hole_uid)
           where r.doc_id = $doc and r.to_m is not null and h.length_m is not null
           and r.to_m > h.length_m + greatest(1.0, 0.02 * h.length_m)""",
    ),
]

# Overlaps: compare each interval with every earlier interval of the same hole and table.
# Fully inside an earlier unit = a nested sub-interval (normal logging practice: a vein
# logged inside its host rock) -> info. Partly overlapping -> warning.
_OVERLAP_RULE = """
with r as (
    select row_id, hole_uid, row_no, page, from_m, to_m from {t}
    where doc_id = $doc and from_m is not null and to_m is not null and from_m < to_m
), pairs as (
    select a.row_id,
           bool_or(a.to_m <= b.to_m + $tol) as nested,
           any_value(round(b.from_m, 2) || '–' || round(b.to_m, 2)) as other
    from r a join r b
      on a.hole_uid = b.hole_uid and a.row_id <> b.row_id
     and (b.from_m < a.from_m or (b.from_m = a.from_m and (b.page, b.row_no) < (a.page, a.row_no)))
     and a.from_m < b.to_m - $tol
    group by a.row_id
)
select '{t}', row_id,
       case when nested then 'nested_interval' else 'overlapping_interval' end,
       case when nested then 'info' else 'warning' end,
       case when nested then 'inside an earlier interval (' || other || ' m): a sub-unit'
            else 'overlaps an earlier interval (' || other || ' m)' end
from pairs
"""

_ASSAY_RULE = """select 'assays', row_id, 'warning',
       'Au ' || round(au_gpt, 2) || ' g/t is above ' || $au || ' g/t: check the value and unit'
       from assays where doc_id = $doc and au_gpt > $au"""

_ANGLE_RULES = """
select 'holes', hole_uid, 'dip_out_of_range', 'error', 'dip ' || dip || ' outside -90..90'
  from holes where doc_id = $doc and dip is not null and (dip < -90 or dip > 90)
union all
select 'holes', hole_uid, 'azimuth_out_of_range', 'error', 'azimuth ' || azimuth || ' outside 0..360'
  from holes where doc_id = $doc and azimuth is not null and (azimuth < 0 or azimuth > 360)
union all
select 'surveys', row_id, 'dip_out_of_range', 'error', 'dip ' || dip || ' outside -90..90'
  from surveys where doc_id = $doc and dip is not null and (dip < -90 or dip > 90)
union all
select 'surveys', row_id, 'azimuth_out_of_range', 'error', 'azimuth ' || azimuth || ' outside 0..360'
  from surveys where doc_id = $doc and azimuth is not null and (azimuth < 0 or azimuth > 360)
"""


def validate_document(con: duckdb.DuckDBPyConnection, doc_id: str) -> dict[str, int]:
    params = {"doc": doc_id, "tol": OVERLAP_TOLERANCE_M, "au": AU_REVIEW_GPT}
    found: list[tuple[str, str, str, str, str]] = []
    for code, sql in _RULES:
        for table in ("lithology", "assays"):
            q = sql.format(t=table)
            used = {k: v for k, v in params.items() if f"${k}" in q}
            for t, rid, sev, msg in con.execute(q, used).fetchall():
                found.append((str(t), str(rid), code, str(sev), str(msg)))
    for table in ("lithology", "assays"):
        q = _OVERLAP_RULE.format(t=table)
        for t, rid, code, sev, msg in con.execute(q, {"doc": doc_id, "tol": OVERLAP_TOLERANCE_M}).fetchall():
            found.append((str(t), str(rid), str(code), str(sev), str(msg)))
    for t, rid, sev, msg in con.execute(_ASSAY_RULE, {"doc": doc_id, "au": AU_REVIEW_GPT}).fetchall():
        found.append((str(t), str(rid), "au_over_100gpt", str(sev), str(msg)))
    for t, rid, code, sev, msg in con.execute(_ANGLE_RULES, {"doc": doc_id}).fetchall():
        found.append((str(t), str(rid), str(code), str(sev), str(msg)))

    con.execute("delete from flags where doc_id = ? and stage = ?", [doc_id, STAGE])
    if found:
        con.executemany(
            "insert into flags values (?, ?, ?, ?, ?, ?, ?)",
            [(doc_id, t, rid, STAGE, code, sev, msg) for t, rid, code, sev, msg in found],
        )
    counts: dict[str, int] = {}
    for _, _, code, _, _ in found:
        counts[code] = counts.get(code, 0) + 1
    log.info("validate.done", doc_id=doc_id, flags=len(found), **counts)
    return counts
