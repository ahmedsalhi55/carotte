import type { Page } from "@playwright/test";

const PNG_1PX = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg==",
  "base64",
);

export const HOLE_UID = "0a3786b1253207ee";

const holeSummary = {
  hole_uid: HOLE_UID, doc_id: "GM 37630", hole_id: "L-81-4A", sigeom_hole_id: "L-81-4A", year: 1981,
  length_m: 139.9032, depth_unit: "ft", depth_unit_source: "page", lon: -77.79, lat: 48.14,
  status: "matched", length_check: "pass", azimuth_check: "pass", dip_check: "pass", rows: 2,
  reviewed: 0, errors: 0, warnings: 0, pages: [11], model: "sonnet", method: "claude_cli",
  review_status: "unreviewed",
};

const row = {
  hole_uid: HOLE_UID, doc_id: "GM 37630", page: 11, depth_unit: "ft", bbox: null, legible: true,
  confidence: "high", method: "claude_cli", model: "sonnet", review_status: "unreviewed",
  edited_fields: [], flags: [],
};

const holeDetail = {
  hole: {
    hole_uid: HOLE_UID, doc_id: "GM 37630", hole_key: "L814A", hole_id_raw: "L-81-4A", hole_id_norm: "L-81-4-A",
    company: "Belmoral Mines' ltd.", year: 1981, easting: 304569, northing: 5334272, easting_raw: "140 + 00 E",
    northing_raw: "19 + 15 N", crs_raw: null, grid_type: "local_mine_grid", coords_source: "sigeom",
    elevation: null, azimuth: 0, dip: -60, length_m: 139.9032, length_raw: "459'", depth_unit: "ft",
    depth_unit_source: "page", pages: [11],
    field_provenance: { length: { page: 11, evidence_text: "ULTIMATE DEPTH 459'", legible: true } },
    method: "claude_cli", model: "sonnet", review_status: "unreviewed", edited_fields: [], flags: [],
  },
  match: {
    sigeom_id: 114469, sigeom_hole_id: "L-81-4A", method: "exact_key", length_sigeom_m: 140, length_diff_pct: 0.07,
    azimuth_sigeom: 0, azimuth_diff: 0, dip_sigeom: -60, dip_diff: 0, length_check: "pass",
    azimuth_check: "pass", dip_check: "pass",
  },
  sigeom: null,
  unit_overrides: [],
  document: { doc_id: "GM 37630", url: "https://gq.mines.gouv.qc.ca/documents/EXAMINE/GM37630/", pages: 48 },
  lithology: [
    { ...row, row_id: "r1", row_no: 0, from_m: 0, to_m: 21.64, from_raw: "0", to_raw: "71'", rock_code_raw: null,
      description_raw: "BW CASING (removed)", description_en: null, description_en_model: null,
      evidence_text: "0 - 71' BW CASING (removed)" },
    { ...row, row_id: "r2", row_no: 1, from_m: 21.64, to_m: 105.31, from_raw: "71'", to_raw: "345.5'",
      rock_code_raw: "GRANODIORITE", description_raw: "massive, f. to m. gr.", description_en: null,
      description_en_model: null, evidence_text: "71'-345.5' GRANODIORITE" },
  ],
  assays: [],
  surveys: [],
};

/** The same hole with one assay printed as a dollar value per ton (gold price not yet entered). */
export const DOLLAR_UID = "d011a5d011a5d011";
const dollarDetail = {
  ...holeDetail,
  hole: { ...holeDetail.hole, hole_uid: DOLLAR_UID },
  gold_price: null,
  assays: [
    { ...row, row_id: "a1", row_no: 0, from_m: 21.64, to_m: 22.86, from_raw: "71'", to_raw: "75'", sample_id: "101",
      au_value_raw: "2.80", au_unit_raw: "$", au_gpt: null, below_detection: false, detection_limit_gpt: null,
      evidence_text: "101 71-75 $2.80",
      flags: [{ stage: "normalize", code: "au_dollar_value", severity: "warning", message: "dollar value" }] },
  ],
};

/** Every POST body the page sent, for assertions. */
export const posted: { path: string; body: unknown }[] = [];

/** Answer every /api/* request from fixtures. */
export async function mockApi(page: Page) {
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    const p = url.pathname;
    const json = (body: unknown) => route.fulfill({ json: body });
    if (p.startsWith("/api/tiles/") || p.endsWith(".png")) return route.fulfill({ body: PNG_1PX, contentType: "image/png" });
    if (p === "/api/holes") return json([holeSummary]);
    if (p === `/api/holes/${HOLE_UID}`) return json(holeDetail);
    if (p === `/api/holes/${DOLLAR_UID}`) return json(dollarDetail);
    if (p === "/api/map/sigeom") return json({ type: "FeatureCollection", features: [] });
    if (p === "/api/meta")
      return json({ version: "0.1.0", licence: "CC-BY 4.0", attribution: "", editable: { lithology: { from_m: "double" } },
        aoi: { type: "FeatureCollection", features: [] } });
    if (p === "/api/summary")
      return json({ documents: { ok: 10 }, pages_total: 576, pages_triaged: 576, pages_rendered: 172, pages_extracted: 10,
        extraction_failures: 0, holes: 7, holes_matched: 7, rows: { lithology: 131, assays: 148, surveys: 6 },
        flags: {}, reviews: {}, length_checks: {} });
    if (p.endsWith("/size")) return json({ width_pt: 786, height_pt: 622 });
    if (p === "/api/ask/examples") return json([{ lang: "en", question: "What was the ultimate depth of hole AN-1?" }]);
    if (p === "/api/ask")
      return json({ question: "What was the ultimate depth of hole AN-1?", language: "en", mode: "documents",
        answer: "The ultimate depth of hole AN-1 was 415'.",
        citations: [{ doc_id: "GM 37630", page: 2, snippet: "ULTIMATE DEPTH 415'" }], sql: null, columns: [], rows: [],
        retrieval: "bm25", backend: "ollama/qwen3:4b", note: "" });
    if (route.request().method() === "POST") {
      posted.push({ path: p, body: route.request().postDataJSON() });
      return json({ ok: true });
    }
    return route.fulfill({ status: 404, json: { detail: `not mocked: ${p}` } });
  });
}
