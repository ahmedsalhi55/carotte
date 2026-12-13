"""Normalised rows as stored in DuckDB and exported. Units: metres, degrees, g/t.

Every row keeps its raw values next to the normalised ones, its provenance, its
validation flags and its review status. Nothing is ever deleted: a bad value is
null plus a flag, and the raw string stays.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ReviewStatus = Literal["unreviewed", "approved", "edited", "rejected"]
GridType = Literal["utm", "mtm", "latlon", "local_mine_grid", "unknown"]
Method = Literal["claude_cli", "ollama", "anthropic_api", "manual", "sigeom"]


class Flag(BaseModel):
    code: str  # e.g. "from_ge_to", "au_over_100gpt", "unit_inferred"
    message: str
    severity: Literal["info", "warning", "error"] = "warning"


class Provenance(BaseModel):
    doc_id: str
    page: int  # 1-based
    bbox: tuple[float, float, float, float] | None = None  # PDF points: x0, y0, x1, y1
    evidence_text: str | None
    method: Method
    model: str | None
    confidence: Literal["high", "medium", "low"] | None
    extracted_at: datetime


class _Row(BaseModel):
    provenance: Provenance
    flags: list[Flag] = Field(default_factory=list)
    review_status: ReviewStatus = "unreviewed"


class Hole(_Row):
    hole_id_raw: str
    hole_id_norm: str
    doc_id: str
    company: str | None = None
    year: int | None = None
    easting: float | None = None
    northing: float | None = None
    crs_raw: str | None = None
    grid_type: GridType = "unknown"
    coords_source: Literal["report", "sigeom"] | None = None
    elevation: float | None = None
    azimuth: float | None = None
    dip: float | None = None
    length_m: float | None = None
    length_unit_raw: str | None = None


class Survey(_Row):
    hole_id_norm: str
    depth_m: float | None
    azimuth: float | None
    dip: float | None


class LithologyInterval(_Row):
    hole_id_norm: str
    from_m: float | None
    to_m: float | None
    depth_unit_raw: str | None
    rock_code_raw: str | None
    description_raw: str | None
    description_en: str | None = None  # machine translation, labelled as such in the UI
    description_en_model: str | None = None


class Assay(_Row):
    hole_id_norm: str
    sample_id: str | None
    from_m: float | None
    to_m: float | None
    depth_unit_raw: str | None
    au_value_raw: str | None
    au_unit_raw: str | None
    au_gpt: float | None
    below_detection: bool = False
    detection_limit_gpt: float | None = None


class EditLogEntry(BaseModel):
    table: Literal["hole", "survey", "lithology", "assay"]
    row_id: str
    field: str
    old_value: str | None
    new_value: str | None
    action: Literal["approve", "edit", "reject"]
    editor: str
    edited_at: datetime
