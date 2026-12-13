"""What the model returns for one page: a faithful transcription, not an interpretation.

Every value is the raw string as printed (units, commas, "Trace", "<0.01" kept).
Unit conversion happens later in deterministic code (`carotte.normalize`), so the
model never computes a number and every conversion is unit-tested.

Evidence: each table row carries `evidence_text`, the row exactly as printed, so
every value in the row has its evidence. Header fields (collar, units) carry their
own `evidence_text`. Anything unreadable is `null` with `legible=false` and a note.
The JSON Schema passed to `claude -p --json-schema` is generated from these models.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

PROMPT_SCHEMA_VERSION = "page-extraction-v1"

Confidence = Literal["high", "medium", "low"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RawField(_Strict):
    value: str | None = Field(description="Value exactly as printed, or null if absent/unreadable.")
    evidence_text: str | None = Field(
        description="The printed text the value was read from, copied verbatim (label + value)."
    )
    legible: bool = Field(
        description="False if the value is present but cannot be read with certainty."
    )


class HoleHeader(_Strict):
    hole_id_raw: str | None = Field(description="Hole number as printed, e.g. 'S-2-9', 'L-81-4A'.")
    hole_id_evidence: str | None
    company: RawField
    easting_or_departure: RawField
    northing_or_latitude: RawField
    grid_note: RawField = Field(
        description="Any text saying which grid/datum the coordinates use (e.g. 'UTM', 'mine grid')."
    )
    elevation: RawField
    azimuth: RawField = Field(
        description="Azimuth or bearing as printed, e.g. '180', 'N45E', 'North'."
    )
    dip: RawField = Field(description="Dip at the collar as printed, e.g. '-60°', '45'.")
    length: RawField = Field(
        description="Total or ultimate depth as printed, with its unit if shown."
    )
    date_started: RawField
    date_completed: RawField


class UnitDeclaration(_Strict):
    unit_raw: str | None = Field(
        description="Depth/length unit exactly as printed in a header (e.g. 'Ft.', '(pi)', 'm')."
    )
    evidence_text: str | None
    inferred: bool = Field(
        description="True if no unit is printed on this page and the unit is a guess from context."
    )


class LithologyRow(_Strict):
    hole_id_raw: str | None
    from_raw: str | None
    to_raw: str | None
    rock_code_raw: str | None = Field(description="Short rock name or code column, if any.")
    description_raw: str | None = Field(
        description="Full description, original language, verbatim."
    )
    evidence_text: str = Field(
        description="The row exactly as printed (may be abbreviated with '…')."
    )
    legible: bool
    confidence: Confidence
    note: str | None = None


class AssayRow(_Strict):
    hole_id_raw: str | None
    sample_id_raw: str | None
    from_raw: str | None
    to_raw: str | None
    au_value_raw: str | None = Field(
        description="Gold value exactly as printed: '0.24', 'Trace', 'Nil', '<0.01', '1,25'."
    )
    au_unit_raw: str | None = Field(
        description="Gold unit from the column header, e.g. 'Oz/ton', 'g/t', 'ppb', 'dwt'."
    )
    evidence_text: str
    legible: bool
    confidence: Confidence
    note: str | None = None


class SurveyRow(_Strict):
    hole_id_raw: str | None
    depth_raw: str | None
    azimuth_raw: str | None
    dip_raw: str | None
    evidence_text: str
    legible: bool
    confidence: Confidence


class PageExtraction(_Strict):
    page_kind: Literal["drill_log", "assay_table", "collar_table", "survey_table", "other"]
    language: Literal["fr", "en", "mixed", "unknown"]
    holes: list[HoleHeader]
    depth_unit: UnitDeclaration
    lithology: list[LithologyRow]
    assays: list[AssayRow]
    surveys: list[SurveyRow]
    page_notes: str | None = Field(
        description="Anything ambiguous: illegible zones, continued tables, units that change."
    )


def _inline_refs(node: Any, defs: dict[str, Any]) -> Any:
    if isinstance(node, dict):
        if "$ref" in node:
            target = defs[node["$ref"].rsplit("/", 1)[-1]]
            return _inline_refs(target, defs)
        # drop $defs (inlined) and auto-generated titles (they repeat the field names)
        return {
            k: _inline_refs(v, defs)
            for k, v in node.items()
            if k != "$defs" and not (k == "title" and isinstance(v, str))
        }
    if isinstance(node, list):
        return [_inline_refs(v, defs) for v in node]
    return node


def page_extraction_json_schema() -> dict[str, Any]:
    """JSON Schema for `--json-schema`, with $refs inlined (one self-contained object)."""
    schema = PageExtraction.model_json_schema()
    inlined: dict[str, Any] = _inline_refs(schema, schema.get("$defs", {}))
    return inlined
