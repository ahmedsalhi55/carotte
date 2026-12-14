"use client";

import { useState } from "react";

import { PageHeader } from "@/components/Shell";
import { DEMO } from "@/lib/demo";
import { useI18n } from "@/lib/i18n";

const FILES: [string, string][] = [
  ["collar.csv", "One row per hole: easting, northing (EPSG:26918), elevation, azimuth, dip, length in metres, coordinate source, SIGÉOM id and length check."],
  ["survey.csv", "Downhole surveys: depth (m), azimuth, dip (negative = down)."],
  ["lithology.csv", "From/to in metres, rock code and the original description, untranslated."],
  ["assay.csv", "From/to in metres, Au in g/t. Below-detection values have an empty au_gpt and below_detection = true; never 0."],
  ["collars.gpkg", "GeoPackage point layer of the collars in EPSG:26918, for GIS."],
  ["metadata.json", "Units, sign conventions, CRS, licence and attribution, pipeline version and the review filter used."],
];

export default function ExportPage() {
  const { t, h } = useI18n();
  const [include, setInclude] = useState<"approved" | "all">("all");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const run = async () => {
    if (DEMO) {
      const a = document.createElement("a");
      a.href = "/demo/carotte_export.zip";
      a.download = "carotte_demo_export.zip";
      a.click();
      return;
    }
    setBusy(true);
    setErr(null);
    try {
      const res = await fetch(`/api/export?include=${include}`, { method: "POST" });
      if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
      const blob = await res.blob();
      const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? "carotte.zip";
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = name;
      a.click();
      URL.revokeObjectURL(a.href);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <PageHeader
        title={t("export.title")}
        sub={h("Plain CSV and GeoPackage that open in Leapfrog, Micromine, Datamine, QGIS or a spreadsheet.")}
      />
      <div className="grid max-w-5xl gap-6 px-6 py-5 lg:grid-cols-[320px_1fr]">
        <div className="space-y-3 rounded-[3px] border border-rule bg-panel p-4">
          <div className="text-[13px] font-medium">{h("Rows to include")}</div>
          {(
            [
              ["all", "All rows, with their review status and flags in a column"],
              ["approved", "Only rows a reviewer approved or corrected"],
            ] as const
          ).map(([v, label]) => (
            <label key={v} className="flex cursor-pointer gap-2 text-[13px]">
              <input type="radio" name="include" checked={include === v} onChange={() => setInclude(v)} />
              <span>{h(label)}</span>
            </label>
          ))}
          <button
            onClick={run}
            disabled={busy}
            className="mt-1 w-full rounded-[3px] bg-ink px-3 py-2 text-[13px] text-paper hover:bg-ink-2 disabled:opacity-50"
          >
            {busy ? h("Preparing…") : h("Download .zip")}
          </button>
          {err ? <div className="text-[12.5px] text-brick">{err}</div> : null}
        </div>
        <div className="overflow-hidden rounded-[3px] border border-rule bg-panel">
          <table className="data">
            <thead>
              <tr>
                <th>{h("File")}</th>
                <th>{h("Contents")}</th>
              </tr>
            </thead>
            <tbody>
              {FILES.map(([f, d]) => (
                <tr key={f}>
                  <td className="whitespace-nowrap font-mono text-[12px]">{f}</td>
                  <td className="text-[12.5px] text-ink-2">{h(d)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="border-t border-rule px-3 py-2 text-[12px] text-ink-3">
            {h(
              "Every interval row carries doc_id, page, evidence_text (the printed row), model, confidence, review status and flag codes. Hole ids look like GM08416B_S-2-9: unique across reports and traceable to the source.",
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
