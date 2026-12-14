// Shapes returned by the Carotte API (src/carotte/api/app.py).

export type Severity = "error" | "warning" | "info";
export type ReviewStatus = "unreviewed" | "approved" | "edited" | "rejected";
export type Check = "pass" | "fail" | "n/a" | "excluded" | null;

export interface Flag {
  stage: string;
  code: string;
  severity: Severity;
  message: string;
}

export interface HoleSummary {
  hole_uid: string;
  doc_id: string;
  hole_id: string;
  sigeom_hole_id: string | null;
  year: number | null;
  length_m: number | null;
  depth_unit: "ft" | "m" | null;
  depth_unit_source: string;
  lon: number | null;
  lat: number | null;
  status: "matched" | "unmatched" | "needs_review";
  length_check: Check;
  azimuth_check: Check;
  dip_check: Check;
  rows: number;
  reviewed: number;
  errors: number;
  warnings: number;
  pages: number[];
  model: string;
  method: string;
  review_status: ReviewStatus;
}

interface RowBase {
  row_id: string;
  hole_uid: string;
  doc_id: string;
  page: number;
  row_no: number;
  depth_unit: string | null;
  evidence_text: string | null;
  bbox: [number, number, number, number] | null;
  legible: boolean;
  confidence: "high" | "medium" | "low";
  method: string;
  model: string;
  review_status: ReviewStatus;
  edited_fields: string[];
  flags: Flag[];
}

export interface LithologyRow extends RowBase {
  from_m: number | null;
  to_m: number | null;
  from_raw: string | null;
  to_raw: string | null;
  rock_code_raw: string | null;
  description_raw: string | null;
  description_en: string | null;
  description_en_model: string | null;
}

export interface AssayRow extends RowBase {
  sample_id: string | null;
  from_m: number | null;
  to_m: number | null;
  from_raw: string | null;
  to_raw: string | null;
  au_value_raw: string | null;
  au_unit_raw: string | null;
  au_gpt: number | null;
  below_detection: boolean;
  detection_limit_gpt: number | null;
}

export interface SurveyRow extends RowBase {
  depth_m: number | null;
  depth_raw: string | null;
  azimuth: number | null;
  azimuth_raw: string | null;
  dip: number | null;
  dip_raw: string | null;
}

export type AnyRow = LithologyRow | AssayRow | SurveyRow;
export type RowTable = "lithology" | "assays" | "surveys";

export interface HoleDetail {
  hole: {
    hole_uid: string;
    doc_id: string;
    hole_key: string;
    hole_id_raw: string;
    hole_id_norm: string;
    company: string | null;
    year: number | null;
    easting: number | null;
    northing: number | null;
    easting_raw: string | null;
    northing_raw: string | null;
    crs_raw: string | null;
    grid_type: string;
    coords_source: "report" | "sigeom" | null;
    elevation: number | null;
    azimuth: number | null;
    dip: number | null;
    length_m: number | null;
    length_raw: string | null;
    depth_unit: "ft" | "m" | null;
    depth_unit_source: string;
    pages: number[];
    field_provenance: Record<string, { page: number; evidence_text: string | null; legible: boolean }>;
    method: string;
    model: string;
    review_status: ReviewStatus;
    edited_fields: string[];
    flags: Flag[];
  };
  match: {
    sigeom_id: number | null;
    sigeom_hole_id: string | null;
    method: string;
    length_sigeom_m: number | null;
    length_diff_pct: number | null;
    azimuth_sigeom: number | null;
    azimuth_diff: number | null;
    dip_sigeom: number | null;
    dip_diff: number | null;
    length_check: Check;
    azimuth_check: Check;
    dip_check: Check;
  } | null;
  sigeom: {
    hole_id: string;
    report: string;
    year: number | null;
    lon: number;
    lat: number;
    utm_e: number;
    utm_n: number;
    length_m: number | null;
    azimuth: number | null;
    dip: number | null;
    location_precision: string;
    township: string | null;
  } | null;
  unit_overrides: { unit: string; source: string; set_by: string; note: string | null }[];
  /** Gold price ($ per troy oz) a reviewer confirmed for the report, for assays printed in dollars. */
  gold_price?: { price_per_oz: number; evidence: string | null; set_by: string; set_at: string } | null;
  document: { doc_id: string; url: string; pages?: number };
  lithology: LithologyRow[];
  assays: AssayRow[];
  surveys: SurveyRow[];
}

export interface Summary {
  documents: Record<string, number>;
  pages_total: number;
  pages_triaged: number;
  pages_rendered: number;
  pages_extracted: number;
  extraction_failures: number;
  holes: number;
  holes_matched: number;
  rows: { lithology: number; assays: number; surveys: number };
  flags: Partial<Record<Severity, number>>;
  reviews: Partial<Record<string, number>>;
  length_checks: Partial<Record<string, number>>;
}

export interface Meta {
  version: string;
  licence: string;
  attribution: string;
  aoi: GeoJSON.FeatureCollection;
  editable: Record<string, Record<string, string>>;
}

export interface QueueItem {
  row_table: "holes" | RowTable;
  row_id: string;
  doc_id: string;
  code: string;
  severity: Severity;
  message: string;
  hole_uid: string;
  page: number | null;
  evidence_text: string | null;
}
