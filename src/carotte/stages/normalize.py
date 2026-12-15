"""Stage 5, normalize: validated page transcriptions -> holes / lithology / assays / surveys.

Conversions use `carotte.normalize` (pure, tested functions). This module decides which
unit, language and hole each row belongs to, and records how it decided, as flags.

Depth unit, in order of trust:
  1. printed on the same page (column header, or written on a value such as 459');
  2. printed on another page of the same hole             -> info    unit_from_other_page
  3. printed elsewhere in the report, all pages agreeing   -> warning unit_from_report
  4. inferred by the model from context                    -> warning unit_inferred_by_model
  5. none                                                   -> depths null, error depth_unit_unknown
The match stage may later propose a unit from the SIGÉOM hole length (flagged; that hole
is then excluded from the length accuracy check, which would otherwise be circular).

Hole of a row: its own hole number, else the page header's single hole, else the last
hole of the previous page (a continuation sheet)  -> info hole_from_previous_page.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast

import duckdb

from carotte.log import get_logger
from carotte.normalize.ids import normalize_hole_id, parse_date
from carotte.normalize.units import (
    DepthUnit,
    Lang,
    depth_to_m,
    is_dollar_unit,
    normalize_gold,
    parse_azimuth,
    parse_depth_unit,
    parse_dip,
    parse_number,
)
from carotte.schemas.extraction import (
    AssayRow,
    HoleHeader,
    LithologyRow,
    PageExtraction,
    RawField,
    SurveyRow,
)

log = get_logger(__name__)
STAGE = "normalize"
Row = LithologyRow | AssayRow | SurveyRow
Word = tuple[float, float, float, float, str, int, int]


# --- small pure helpers (unit-tested) ---------------------------------------------------


def uid(*parts: object) -> str:
    """Deterministic id: the same document/page/row always gets the same id."""
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


def hole_key(raw: str | None) -> str | None:
    """Separator-free key for joining and matching: 'U-B-1-90' and 'UB-1-90' -> 'UB190'."""
    if not raw or not raw.strip():
        return None
    return re.sub(r"[^A-Z0-9]", "", normalize_hole_id(raw)) or None


def unit_from_value(raw: str | None) -> DepthUnit | None:
    """A unit written on the value itself: 459' -> ft, 12.5 m -> m."""
    if not raw:
        return None
    s = raw.strip()
    if re.search(r"\d\s*('|ft\.?|feet|pi\.?)$", s, re.I):
        return "ft"
    if re.search(r"\d\s*m\.?$", s, re.I):
        return "m"
    return None


_CHAINAGE = re.compile(r"\d+\s*\+\s*\d+")


def classify_grid(e_raw: str | None, n_raw: str | None, note: str | None) -> str:
    """utm | mtm | latlon | local_mine_grid | unknown. Never converts anything."""
    text = " ".join(x for x in (e_raw, n_raw, note) if x).lower()
    if not text:
        return "unknown"
    if "mtm" in text:
        return "mtm"
    local = _CHAINAGE.search(text) or re.search(r"mine grid|grille|local|departure|\bdep\b", text)
    if local and "utm" not in text:
        return "local_mine_grid"
    e = parse_number(e_raw).value if e_raw else None
    n = parse_number(n_raw).value if n_raw else None
    if e is not None and n is not None:
        if 150_000 <= e <= 850_000 and 5_000_000 <= n <= 6_500_000:
            return "utm"
        if 44 <= abs(n) <= 63 and 55 <= abs(e) <= 80:
            return "latlon"
    return "utm" if "utm" in text else "unknown"


def _lang(page_lang: str) -> Lang:
    if page_lang == "fr":
        return "fr"
    if page_lang == "en":
        return "en"
    return "mixed" if page_lang == "mixed" else "unknown"


# --- evidence boxes ---------------------------------------------------------------------

_DIGITS = re.compile(r"[^0-9]")
_RANGE_SPLIT = re.compile(r"[-–—]+")


@dataclass
class PageWords:
    words: list[Word]

    def locate_row(self, *values: str | None) -> list[float] | None:
        """Box (PDF points) of the text line holding the row's values. Digits are compared
        without punctuation, because the existing OCR turns '53.4' into '53,4' or '53;4'.
        Returns None rather than a doubtful box."""
        keys = [k for v in values if v and (k := _DIGITS.sub("", v))]
        if not keys:
            return None
        lines: dict[tuple[int, int], list[Word]] = defaultdict(list)
        for w in self.words:
            lines[(w[5], w[6])].append(w)
        best: list[Word] = []
        best_hits = 0
        for ws in lines.values():
            # a printed range such as "230.7'-213.2'" is often one OCR token: split it
            digits = {_DIGITS.sub("", part) for w in ws for part in [w[4], *_RANGE_SPLIT.split(w[4])]}
            hits = sum(1 for k in keys if k in digits)
            if hits > best_hits:
                best, best_hits = ws, hits
        if best_hits < min(2, len(keys)):
            return None
        return [min(w[0] for w in best), min(w[1] for w in best),
                max(w[2] for w in best), max(w[3] for w in best)]  # fmt: skip


def _page_words(con: duckdb.DuckDBPyConnection, doc_id: str, page: int) -> PageWords:
    rows = con.execute(
        "select x0, y0, x1, y1, word, block_no, line_no from page_words "
        "where doc_id = ? and page = ? order by word_no",
        [doc_id, page],
    ).fetchall()
    return PageWords([(r[0], r[1], r[2], r[3], r[4], r[5], r[6]) for r in rows])


# --- state for one document -------------------------------------------------------------


@dataclass
class PageData:
    page: int
    backend: str
    model: str
    extracted_at: datetime
    ex: PageExtraction


@dataclass
class HoleAcc:
    key: str
    raw_ids: list[str] = field(default_factory=list)
    pages: set[int] = field(default_factory=set)
    headers: list[tuple[int, HoleHeader]] = field(default_factory=list)


@dataclass
class DocState:
    doc_id: str
    pages: list[PageData]
    holes: dict[str, HoleAcc] = field(default_factory=dict)
    page_unit: dict[int, DepthUnit] = field(default_factory=dict)
    page_unit_inferred: set[int] = field(default_factory=set)
    row_hole: dict[tuple[int, str, int], tuple[str | None, bool]] = field(default_factory=dict)
    flags: list[tuple[str, str, str, str, str, str, str]] = field(default_factory=list)
    # hole_key -> (unit, source) set by a reviewer or proposed by the match stage
    overrides: dict[str, tuple[DepthUnit, str]] = field(default_factory=dict)
    # gold price ($ per troy oz) the report used, confirmed by a reviewer: (price, set_by)
    gold_price: tuple[float, str] | None = None

    def flag(self, table: str, row_id: str, code: str, severity: str, message: str) -> None:
        self.flags.append((self.doc_id, table, row_id, STAGE, code, severity, message))

    def resolve_unit(self, page: int, key: str | None) -> tuple[DepthUnit | None, str]:
        ov = self.overrides.get(key) if key else None
        if ov and ov[1] == "reviewer":
            return ov[0], "reviewer"
        if page in self.page_unit and page not in self.page_unit_inferred:
            return self.page_unit[page], "page"
        if key in self.holes:
            printed = {
                self.page_unit[p]
                for p in self.holes[key].pages
                if p in self.page_unit and p not in self.page_unit_inferred
            }
            if len(printed) == 1:
                return next(iter(printed)), "hole"
        report = {u for p, u in self.page_unit.items() if p not in self.page_unit_inferred}
        if len(report) == 1:
            return next(iter(report)), "report"
        if ov:
            return ov[0], ov[1]
        if page in self.page_unit:
            return self.page_unit[page], "model_inferred"
        return None, "none"


def _load_pages(con: duckdb.DuckDBPyConnection, doc_id: str) -> list[PageData]:
    """Latest valid extraction per page."""
    rows = con.execute(
        """select page, backend, model, extracted_at, payload from extractions
           where doc_id = ? and status = 'ok'
           qualify row_number() over (partition by page order by extracted_at desc) = 1
           order by page""",
        [doc_id],
    ).fetchall()
    return [
        PageData(int(r[0]), str(r[1]), str(r[2]), r[3], PageExtraction.model_validate_json(r[4]))
        for r in rows
    ]


def _page_rows(ex: PageExtraction) -> list[tuple[str, int, Row]]:
    out: list[tuple[str, int, Row]] = []
    out += [("lithology", i, r) for i, r in enumerate(ex.lithology)]
    out += [("assays", i, r) for i, r in enumerate(ex.assays)]
    out += [("surveys", i, r) for i, r in enumerate(ex.surveys)]
    return out


def _scan(st: DocState) -> None:
    """Pass 1: units printed per page, holes per page, hole of every row."""
    prev_last: str | None = None
    for pd in st.pages:
        ex = pd.ex
        u = parse_depth_unit(ex.depth_unit.unit_raw)
        if u is None:
            vals = [v for r in ex.lithology + ex.assays for v in (r.from_raw, r.to_raw)]
            vals += [h.length.value for h in ex.holes]
            u = next((x for v in vals if (x := unit_from_value(v))), None)
        if u:
            st.page_unit[pd.page] = u
            if ex.depth_unit.inferred and parse_depth_unit(ex.depth_unit.unit_raw):
                st.page_unit_inferred.add(pd.page)

        header_keys: list[str] = []
        for h in ex.holes:
            k = hole_key(h.hole_id_raw)
            if k and h.hole_id_raw:
                acc = st.holes.setdefault(k, HoleAcc(k))
                acc.headers.append((pd.page, h))
                acc.raw_ids.append(h.hole_id_raw)
                acc.pages.add(pd.page)
                header_keys.append(k)
        page_default = header_keys[0] if len(set(header_keys)) == 1 else None

        last = None
        for kind, i, r in _page_rows(ex):
            k, inherited = hole_key(r.hole_id_raw), False
            if k is None:
                k = page_default
            if k is None and prev_last is not None:
                k, inherited = prev_last, True
            st.row_hole[(pd.page, kind, i)] = (k, inherited)
            if k:
                acc = st.holes.setdefault(k, HoleAcc(k))
                acc.pages.add(pd.page)
                if r.hole_id_raw:
                    acc.raw_ids.append(r.hole_id_raw)
                last = k
        prev_last = last or (header_keys[-1] if header_keys else prev_last)


_UNIT_FLAGS = {
    "hole": (
        "unit_from_other_page",
        "info",
        "Depth unit {u} printed on another page of this hole.",
    ),
    "report": (
        "unit_from_report",
        "warning",
        "Depth unit {u} taken from other pages of the report.",
    ),
    "sigeom_length": (
        "unit_from_sigeom_length",
        "warning",
        "Depth unit {u} chosen because it makes the depths agree with the SIGÉOM hole length;"
        " not printed in the report. Confirm in review.",
    ),
    "reviewer": ("unit_set_by_reviewer", "info", "Depth unit {u} set by a reviewer."),
    "model_inferred": (
        "unit_inferred_by_model",
        "warning",
        "Depth unit {u} inferred, not printed.",
    ),
    "none": (
        "depth_unit_unknown",
        "error",
        "No depth unit printed for this hole; depths left empty.",
    ),
}


def _interval_row(
    st: DocState, pd: PageData, words: PageWords, kind: str, i: int, r: Row,
    hole_uid_of: dict[str, str],
) -> dict[str, Any]:  # fmt: skip
    k, inherited = st.row_hole[(pd.page, kind, i)]
    rid = uid(st.doc_id, pd.page, kind, i)
    if k is None:
        k = f"UNKNOWN-P{pd.page}"
        st.holes.setdefault(k, HoleAcc(k, pages={pd.page}))
    if k not in hole_uid_of:
        hole_uid_of[k] = uid(st.doc_id, k)
    if k.startswith("UNKNOWN"):
        st.flag(kind, rid, "hole_id_missing", "error", "No hole number on the page or the one before.")
    if inherited:
        st.flag(kind, rid, "hole_from_previous_page", "info",
                "No hole number on this page; taken from the previous page.")  # fmt: skip
    unit, source = st.resolve_unit(pd.page, k)
    if source in _UNIT_FLAGS:
        code, sev, msg = _UNIT_FLAGS[source]
        st.flag(kind, rid, code, sev, msg.format(u=unit))
    if not r.legible:
        st.flag(kind, rid, "illegible", "warning", getattr(r, "note", None) or "Marked illegible.")
    if r.confidence == "low":
        st.flag(kind, rid, "low_confidence", "warning", getattr(r, "note", None) or "Low confidence.")
    lang = _lang(pd.ex.language)
    row: dict[str, Any] = {
        "row_id": rid, "hole_uid": hole_uid_of[k], "doc_id": st.doc_id, "page": pd.page,
        "row_no": i, "depth_unit": unit, "evidence_text": r.evidence_text,
        "legible": r.legible, "confidence": r.confidence, "method": pd.backend,
        "model": pd.model, "extracted_at": pd.extracted_at,
    }  # fmt: skip

    def depth(name: str, raw: str | None) -> float | None:
        p = depth_to_m(raw, unit, lang)
        if raw and raw.strip() and p.value is None and unit is not None:
            st.flag(kind, rid, f"{name}_unparsed", "warning", f"{name} {raw!r}: {'; '.join(p.reasons)}")
        return p.value

    if isinstance(r, SurveyRow):
        az, dp = parse_azimuth(r.azimuth_raw, lang), parse_dip(r.dip_raw, lang)
        if any(x.startswith("dip_sign_assumed") for x in dp.reasons):
            st.flag(kind, rid, "dip_sign_assumed", "info", dp.reasons[0])
        row |= {
            "depth_m": depth("depth", r.depth_raw), "depth_raw": r.depth_raw,
            "azimuth": az.value, "azimuth_raw": r.azimuth_raw,
            "dip": dp.value, "dip_raw": r.dip_raw,
            "bbox": words.locate_row(r.depth_raw, r.dip_raw),
        }  # fmt: skip
        return row
    row |= {
        "from_m": depth("from", r.from_raw), "to_m": depth("to", r.to_raw),
        "from_raw": r.from_raw, "to_raw": r.to_raw,
        "bbox": words.locate_row(r.from_raw, r.to_raw),
    }  # fmt: skip
    if isinstance(r, LithologyRow):
        return row | {"rock_code_raw": r.rock_code_raw, "description_raw": r.description_raw}
    price = st.gold_price
    unit_raw = r.au_unit_raw
    if not unit_raw and r.au_value_raw and not normalize_gold(r.au_value_raw, None, lang).below_detection:
        # The model sometimes leaves the column header's unit off a row: use the page's only unit.
        printed = {a.au_unit_raw.strip() for a in pd.ex.assays if a.au_unit_raw and a.au_unit_raw.strip()}
        if len(printed) == 1:
            unit_raw = next(iter(printed))
            st.flag(kind, rid, "au_unit_from_page", "info",
                    f"No unit on this row; the page's assay unit {unit_raw!r} was used.")  # fmt: skip
    g = normalize_gold(r.au_value_raw, unit_raw, lang, gold_price=price[0] if price else None)
    dollars = bool(r.au_value_raw) and is_dollar_unit(unit_raw, r.au_value_raw) and not g.below_detection
    if dollars and price and g.au_gpt is not None:
        st.flag(kind, rid, "au_from_dollar_value", "info",
                f"Converted from a dollar value per ton at {price[0]:g} $ per troy ounce, "
                f"the report's gold price as confirmed by {price[1]}.")  # fmt: skip
    elif dollars:
        st.flag(kind, rid, "au_dollar_value", "warning",
                "Gold is given as a dollar value per ton. Converting it needs the gold price the report "
                "used, which changed over time: a reviewer can enter it for the report.")  # fmt: skip
    elif r.au_value_raw and g.au_gpt is None and not g.below_detection:
        st.flag(kind, rid, "au_not_converted", "warning", "; ".join(g.reasons))
    if r.au_value_raw and not unit_raw and not dollars and not g.below_detection:
        st.flag(kind, rid, "au_unit_missing", "error", "No gold unit printed for this value.")
    return row | {
        "sample_id": r.sample_id_raw, "au_value_raw": r.au_value_raw,
        "au_unit_raw": r.au_unit_raw, "au_gpt": g.au_gpt,
        "below_detection": g.below_detection, "detection_limit_gpt": g.detection_limit_gpt,
    }  # fmt: skip


def _hole_row(st: DocState, acc: HoleAcc, h_uid: str, now: datetime) -> dict[str, Any]:
    prov: dict[str, dict[str, Any]] = {}

    def first(attr: str) -> RawField | None:
        found = [(pg, getattr(h, attr)) for pg, h in acc.headers if getattr(h, attr).value]
        values = {rf.value.strip() for _, rf in found}
        if len(values) > 1:
            st.flag("holes", h_uid, f"conflicting_{attr}", "warning",
                    f"Different values on different pages: {sorted(values)}")  # fmt: skip
        if not found:
            return None
        pg, rf = found[0][0], cast(RawField, found[0][1])
        prov[attr] = {"page": pg, "evidence_text": rf.evidence_text, "legible": rf.legible}
        return rf

    first_page = min(acc.pages) if acc.pages else 0
    unit, unit_source = st.resolve_unit(first_page, acc.key)
    lang: Lang = next((_lang(p.ex.language) for p in st.pages if p.page == first_page), "unknown")

    length_rf = first("length")
    length_m = None
    if length_rf and length_rf.value:
        lu = unit_from_value(length_rf.value) or parse_depth_unit(length_rf.value) or unit
        number = re.sub(r"[^\d.,\s-]", " ", length_rf.value).strip()
        length_m = depth_to_m(number.split()[0] if number else None, lu, lang).value

    az_rf, dip_rf = first("azimuth"), first("dip")
    e_rf, n_rf, grid_rf = (
        first("easting_or_departure"),
        first("northing_or_latitude"),
        first("grid_note"),
    )
    el_rf, co_rf = first("elevation"), first("company")
    dates = [first("date_started"), first("date_completed")]

    az = parse_azimuth(az_rf.value, lang) if az_rf else None
    # "-60° at 0'; -54 at 459'": the collar dip is the first one.
    dp = parse_dip(re.split(r"\s+(?:at|à|@)\s+|;", dip_rf.value or "")[0], lang) if dip_rf else None
    if dp and any(x.startswith("dip_sign_assumed") for x in dp.reasons):
        st.flag("holes", h_uid, "dip_sign_assumed", "info", dp.reasons[0])
    e_raw, n_raw = (e_rf.value if e_rf else None), (n_rf.value if n_rf else None)
    grid = classify_grid(e_raw, n_raw, grid_rf.value if grid_rf else None)
    metric = grid in ("utm", "mtm", "latlon")
    easting = parse_number(e_raw, lang).value if metric else None
    northing = parse_number(n_raw, lang).value if metric else None
    year = None
    for rf in dates:
        if rf and rf.value:
            d, _ = parse_date(rf.value)
            m = re.search(r"\b(19\d{2}|20[0-4]\d)\b", rf.value)
            year = d.year if d else (int(m.group(1)) if m else None)
            if year:
                break
    models = {(p.backend, p.model) for p in st.pages if p.page in acc.pages}
    # Pages of one hole can be read by different models (Haiku for typed pages, Sonnet for poor ones).
    backend = " + ".join(sorted({b for b, _ in models})) or "unknown"
    model = " + ".join(sorted({m for _, m in models})) or "unknown"
    raw_id = max(set(acc.raw_ids), key=acc.raw_ids.count) if acc.raw_ids else acc.key
    if acc.key.startswith("UNKNOWN"):
        st.flag("holes", h_uid, "hole_id_missing", "error", "Rows without a readable hole number.")
    return {
        "hole_uid": h_uid, "doc_id": st.doc_id, "hole_key": acc.key, "hole_id_raw": raw_id,
        "hole_id_norm": normalize_hole_id(raw_id), "company": co_rf.value if co_rf else None,
        "year": year, "easting": easting, "northing": northing,
        "easting_raw": e_raw, "northing_raw": n_raw,
        "crs_raw": grid_rf.value if grid_rf else None, "grid_type": grid,
        "coords_source": "report" if easting is not None else None,
        "elevation": parse_number(el_rf.value, lang).value if el_rf else None,
        "azimuth": az.value if az else None, "dip": dp.value if dp else None,
        "length_m": length_m, "length_raw": length_rf.value if length_rf else None,
        "depth_unit": unit, "depth_unit_source": unit_source, "pages": sorted(acc.pages),
        "field_provenance": json.dumps(prov, ensure_ascii=False),
        "method": backend, "model": model, "normalized_at": now,
    }  # fmt: skip


def normalize_document(con: duckdb.DuckDBPyConnection, doc_id: str) -> dict[str, int]:
    st = DocState(doc_id, _load_pages(con, doc_id))
    for key, unit, source in con.execute(
        "select hole_key, unit, source from unit_overrides where doc_id = ? "
        "order by case source when 'reviewer' then 0 else 1 end desc",
        [doc_id],
    ).fetchall():
        st.overrides[str(key)] = (unit, str(source))
    gp = con.execute("select price_per_oz, set_by from gold_prices where doc_id = ?", [doc_id]).fetchone()
    st.gold_price = (float(gp[0]), str(gp[1])) if gp else None
    _scan(st)
    now = datetime.now(UTC)
    hole_uid_of = {k: uid(doc_id, k) for k in st.holes}
    tables: dict[str, list[dict[str, Any]]] = {"lithology": [], "assays": [], "surveys": []}
    for pd in st.pages:
        words = _page_words(con, doc_id, pd.page)
        for kind, i, r in _page_rows(pd.ex):
            tables[kind].append(_interval_row(st, pd, words, kind, i, r, hole_uid_of))
    holes = [_hole_row(st, acc, hole_uid_of[k], now) for k, acc in st.holes.items()]

    for table, rows in [("holes", holes), *tables.items()]:
        _replace(con, table, doc_id, rows)
    con.execute("delete from flags where doc_id = ? and stage = ?", [doc_id, STAGE])
    if st.flags:
        con.executemany("insert into flags values (?, ?, ?, ?, ?, ?, ?)", st.flags)
    counts = {"pages": len(st.pages), "holes": len(holes), "flags": len(st.flags)}
    counts |= {k: len(v) for k, v in tables.items()}
    log.info("normalize.done", doc_id=doc_id, **counts)
    return counts


def _replace(con: duckdb.DuckDBPyConnection, table: str, doc_id: str, rows: list[dict[str, Any]]) -> None:
    con.execute(f"delete from {table} where doc_id = ?", [doc_id])
    if rows:
        cols = list(rows[0])
        con.executemany(
            f"insert into {table} ({', '.join(cols)}) values ({', '.join(['?'] * len(cols))})",
            [[r[c] for c in cols] for r in rows],
        )
