"""`carotte eval`: every accuracy and operational number, reproducible from the store.

Ground truth comes from human review (hard stop (d): only the operator verifies):
- the gold set is a list of holes (`gold_holes`), stratified by era and scan quality;
- a gold hole is *verified* when every one of its rows has a review status;
- approved row = the machine was right; edited field = the machine was wrong (the edit
  log keeps both values); rejected row = the machine invented or misread a whole row.
Until every gold hole is verified, all field metrics are labelled "provisional".

Recall counts rows a reviewer added with "Add missing row" as missed rows. Nothing here is
estimated or rounded up.
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from carotte import PIPELINE_VERSION
from carotte.manual import missed_count

INTERVAL_TOL_M = 0.05
SAMPLE_LIST = Path("sample_data/recon_sample.csv")


@dataclass
class Metric:
    name: str
    value: float | None
    n: int
    unit: str = "%"
    note: str = ""


def era_of(year: int | None) -> str:
    if year is None:
        return "unknown"
    return "pre-1960" if year < 1960 else "1960-1989" if year < 1990 else "1990+"


def _pct(ok: int, n: int) -> float | None:
    return round(100.0 * ok / n, 1) if n else None


def _doc_info() -> dict[str, dict[str, str]]:
    if not SAMPLE_LIST.exists():
        return {}
    with SAMPLE_LIST.open(encoding="utf-8") as f:
        return {r["doc_id"]: r for r in csv.DictReader(f)}


def ensure_tables(con: duckdb.DuckDBPyConnection) -> None:
    """Kept for callers; the tables are created by carotte.store.init_schema."""
    from carotte.store import init_schema

    init_schema(con)


def select_gold(
    con: duckdb.DuckDBPyConnection, per_stratum: int | None = None, target: int = 30
) -> list[str]:
    """Pick gold holes among extracted ones that have table rows: round-robin over (era, scan
    quality) strata until `target`, deterministic order (hole_uid). Already-selected holes are kept;
    ones that no longer have rows (nothing to verify) are dropped."""
    ensure_tables(con)
    has_rows = """exists (select 1 from lithology l where l.hole_uid = {h})
                  or exists (select 1 from assays a where a.hole_uid = {h})
                  or exists (select 1 from surveys v where v.hole_uid = {h})"""
    con.execute(f"delete from gold_holes g where not ({has_rows.format(h='g.hole_uid')})")
    info = _doc_info()
    rows = con.execute(
        """select h.hole_uid, h.doc_id, coalesce(h.year, s.year) as year
           from holes h left join hole_matches m using (hole_uid)
           left join sigeom_holes s on s.sigeom_id = m.sigeom_id
           where coalesce(m.canonical_uid, h.hole_uid) = h.hole_uid
             and not h.hole_key like 'UNKNOWN%'
             and ("""
        + has_rows.format(h="h.hole_uid")
        + """)
           order by h.hole_uid"""
    ).fetchall()
    strata: dict[tuple[str, str], list[tuple[str, str, str]]] = defaultdict(list)
    for uid, doc, year in rows:
        d = info.get(str(doc), {})
        key = (era_of(year), d.get("scan_quality", "?"))
        strata[key].append((str(uid), key[0], d.get("language_examine", "?")))
    chosen: list[tuple[str, str, str, str]] = []
    rounds = per_stratum if per_stratum is not None else max((len(v) for v in strata.values()), default=0)
    for i in range(rounds):
        for (era, quality), items in sorted(strata.items()):
            if i < len(items) and len(chosen) < target:
                uid, _, lang = items[i]
                chosen.append((uid, era, quality, lang))
    now = datetime.now(UTC)
    for uid, era, quality, lang in chosen:
        con.execute(
            "insert or ignore into gold_holes values (?, ?, ?, ?, ?, null)", [uid, era, quality, lang, now]
        )
    return [c[0] for c in chosen]


def _gold_rows(con: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    cur = con.execute(
        """select g.hole_uid, g.era, g.scan_quality, t.tbl, t.row_id, r.status
           from gold_holes g
           join (select 'lithology' tbl, row_id, hole_uid from lithology union all
                 select 'assays', row_id, hole_uid from assays union all
                 select 'surveys', row_id, hole_uid from surveys) t on t.hole_uid = g.hole_uid
           left join reviews r on r.row_table = t.tbl and r.row_id = t.row_id"""
    )
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


def _edits(con: duckdb.DuckDBPyConnection) -> dict[tuple[str, str], tuple[str | None, str | None]]:
    """(row_id, field) -> (first original value, latest corrected value)."""
    out: dict[tuple[str, str], tuple[str | None, str | None]] = {}
    for rid, field, old, new in con.execute(
        """select row_id, field, first(old_value order by edited_at), last(new_value order by edited_at)
           from edit_log where action = 'edit' group by 1, 2"""
    ).fetchall():
        out[(str(rid), str(field))] = (old, new)
    return out


def field_metrics(
    rows: list[dict[str, Any]],
    edits: dict[tuple[str, str], tuple[str | None, str | None]],
    missed: int | None = None,
) -> list[Metric]:
    reviewed = [r for r in rows if r["status"] is not None]
    kept = [r for r in reviewed if r["status"] != "rejected"]
    out = [
        Metric(
            "Row precision (rows a reviewer kept)",
            _pct(len(kept), len(reviewed)),
            len(reviewed),
            note="kept = approved or corrected; rejected = misread or invented row",
        ),
        Metric(
            "Row recall (rows found / rows on the page)",
            _pct(len(kept), len(kept) + missed) if missed is not None else None,
            len(kept) + (missed or 0),
            note="missed rows = rows a reviewer added with 'Add missing row'",
        ),
    ]

    def boundary_ok(r: dict[str, Any], field: str) -> bool:
        e = edits.get((r["row_id"], field))
        if not e:
            return True
        try:
            return abs(float(e[0] or "nan") - float(e[1] or "nan")) <= INTERVAL_TOL_M
        except ValueError:
            return False

    intervals = [r for r in kept if r["tbl"] in ("lithology", "assays")]
    ok = sum(1 for r in intervals if boundary_ok(r, "from_m") and boundary_ok(r, "to_m"))
    out.append(
        Metric(f"Interval boundaries within ±{INTERVAL_TOL_M} m", _pct(ok, len(intervals)), len(intervals))
    )
    assays = [r for r in kept if r["tbl"] == "assays"]
    ok = sum(
        1
        for r in assays
        if (r["row_id"], "au_gpt") not in edits and (r["row_id"], "below_detection") not in edits
    )
    out.append(Metric("Assay values exact after normalisation", _pct(ok, len(assays)), len(assays)))
    return out


def evaluate(
    con: duckdb.DuckDBPyConnection, ledger: Path, out: Path = Path("eval/results.json")
) -> dict[str, Any]:
    ensure_tables(con)
    gold = _gold_rows(con)
    edits = _edits(con)
    holes_total = len({r["hole_uid"] for r in gold})
    by_hole: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in gold:
        by_hole[r["hole_uid"]].append(r)
    verified = [h for h, rs in by_hole.items() if all(r["status"] is not None for r in rs)]

    # SIGÉOM automatic checks (independent of human review).
    checks = []
    for name, col, _tol in (
        ("Length within 1 %", "length_check", "1 %"),
        ("Azimuth within 2°", "azimuth_check", "2°"),
        ("Dip within 2°", "dip_check", "2°"),
    ):
        counts = dict(
            con.execute(
                f"select {col}, count(*) from hole_matches where sigeom_id is not null group by 1"
            ).fetchall()
        )
        n = counts.get("pass", 0) + counts.get("fail", 0)
        excluded, na = counts.get("excluded", 0), counts.get("n/a", 0)
        note = f"{excluded} excluded (unit chosen from SIGÉOM), {na} not comparable"
        checks.append(
            Metric(
                name,
                _pct(counts.get("pass", 0), n),
                n,
                note=note
                if name.startswith("Length")
                else f"{counts.get('n/a', 0)} not comparable (value missing on one side)",
            )
        )
    matched, total = con.execute(
        "select count(*) filter (where sigeom_id is not null), count(*) from hole_matches"
    ).fetchone() or (0, 0)
    checks.insert(0, Metric("Extracted holes matched to a SIGÉOM record", _pct(matched, total), total))

    unit_rows = con.execute(
        """select h.depth_unit, u.unit from holes h join unit_overrides u
             on u.doc_id = h.doc_id and u.hole_key = h.hole_key and u.source = 'reviewer'"""
    ).fetchall()
    fields = field_metrics([r for h in verified for r in by_hole[h]], edits, missed_count(con, verified))
    fields.append(
        Metric(
            "Depth-unit detection (holes a reviewer checked)",
            _pct(sum(1 for a, b in unit_rows if a == b), len(unit_rows)),
            len(unit_rows),
            note="a reviewer-set unit that differs from the detected one counts as an error",
        )
    )
    by_era = {
        era: field_metrics(
            [r for h in verified if by_hole[h][0]["era"] == era for r in by_hole[h]],
            edits,
            missed_count(con, [h for h in verified if by_hole[h][0]["era"] == era]),
        )
        for era in sorted({by_hole[h][0]["era"] for h in verified})
    }
    by_quality = {
        f"scan quality {q}": field_metrics(
            [r for h in verified if by_hole[h][0]["scan_quality"] == q for r in by_hole[h]],
            edits,
            missed_count(con, [h for h in verified if by_hole[h][0]["scan_quality"] == q]),
        )
        for q in sorted({by_hole[h][0]["scan_quality"] for h in verified})
    }
    result = {
        "status": "verified" if holes_total and len(verified) == holes_total else "provisional",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "pipeline_version": PIPELINE_VERSION,
        "gold_holes": holes_total,
        "gold_verified": len(verified),
        "sigeom_checks": [asdict(m) for m in checks],
        "field_metrics": [asdict(m) for m in fields],
        "by_era": {k: [asdict(m) for m in v] for k, v in {**by_era, **by_quality}.items()},
        "operational": [asdict(m) for m in operational(con, ledger)],
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def operational(con: duckdb.DuckDBPyConnection, ledger: Path) -> list[Metric]:
    if not ledger.exists():
        return [Metric("Model calls", None, 0, "", "no ledger yet")]
    rows = con.execute(
        f"""select backend, model, count(*) filter (where ok), sum(duration_s) filter (where ok),
                   count(*), sum(duration_s),
                   sum(coalesce(input_tokens, 0) + coalesce(cache_read_tokens, 0)
                       + coalesce(cache_creation_tokens, 0)) filter (where ok),
                   sum(coalesce(output_tokens, 0)) filter (where ok),
                   sum(coalesce(total_cost_usd_reported, 0)) filter (where ok)
            from read_csv('{ledger}', header = true, auto_detect = true)
            where purpose = 'extract_page' group by 1, 2 order by 1, 2"""
    ).fetchall()
    out = []
    for backend, model, calls, _ok_secs, all_calls, all_secs, tin, tout, usd in rows:
        label = f"{backend}/{model}"
        out.append(
            Metric(
                f"{label}: valid pages per minute",
                round(60 * calls / all_secs, 2) if all_secs else None,
                calls,
                "",
                f"model time of all {all_calls} calls, failed ones included; {calls} of {all_calls} valid",
            )
        )
        if not calls:
            continue
        out.append(
            Metric(
                f"{label}: tokens per page (in / out)",
                round(tin / calls),
                calls,
                "",
                f"output {round(tout / calls)} per page",
            )
        )
        if backend == "claude_cli":
            out.append(
                Metric(
                    f"{label}: API-equivalent cost per page",
                    round(usd / calls, 4),
                    calls,
                    " USD",
                    "estimate reported by claude -p at list prices; not billed on Pro",
                )
            )
    return out
