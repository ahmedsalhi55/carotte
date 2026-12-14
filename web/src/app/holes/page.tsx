"use client";

import Link from "next/link";

import { ApiState, PageHeader } from "@/components/Shell";
import { CheckChip, StatusDot } from "@/components/ui";
import { useApi } from "@/lib/api";
import { metres } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { HoleSummary } from "@/lib/types";

export default function HolesPage() {
  const { t, h: tr } = useI18n();
  const { data, error, loading } = useApi<HoleSummary[]>("/api/holes");
  return (
    <div>
      <PageHeader
        title={t("nav.holes")}
        sub={tr("Every extracted hole, its link to SIGÉOM, the automatic checks and how much of it has been reviewed.")}
      />
      <ApiState error={error} loading={loading && !data} />
      {data ? (
        <div className="px-6 py-4">
          <div className="overflow-x-auto rounded-[3px] border border-rule bg-panel">
            <table className="data whitespace-nowrap">
              <thead>
                <tr>
                  <th />
                  <th>{t("col.hole")}</th>
                  <th>{t("col.report")}</th>
                  <th className="text-right">{t("col.year")}</th>
                  <th>SIGÉOM</th>
                  <th className="text-right">{t("col.length")}</th>
                  <th>{t("col.unit")}</th>
                  <th>{t("col.checks")}</th>
                  <th className="text-right">{t("col.rows")}</th>
                  <th className="text-right">{t("col.reviewed")}</th>
                  <th className="text-right">{t("col.errors")}</th>
                  <th className="text-right">{t("col.warnings")}</th>
                  <th>{t("col.model")}</th>
                </tr>
              </thead>
              <tbody>
                {data.map((h) => (
                  <tr key={h.hole_uid} className="selectable">
                    <td><StatusDot status={h.status} /></td>
                    <td className="font-medium">
                      <Link className="hover:text-oxide" href={`/holes/${h.hole_uid}`}>{h.hole_id}</Link>
                    </td>
                    <td className="whitespace-nowrap text-ink-2">{h.doc_id}</td>
                    <td className="num text-right">{h.year ?? "—"}</td>
                    <td className="num">{h.sigeom_hole_id ?? "—"}</td>
                    <td className="num text-right">{metres(h.length_m)}</td>
                    <td className="whitespace-nowrap">
                      {h.depth_unit ?? "—"}{" "}
                      <span className="text-[11.5px] text-ink-3">{h.depth_unit_source.replaceAll("_", " ")}</span>
                    </td>
                    <td className="whitespace-nowrap">
                      <span className="flex gap-1">
                        <CheckChip label="L" value={h.length_check} />
                        <CheckChip label="Az" value={h.azimuth_check} />
                        <CheckChip label="Dip" value={h.dip_check} />
                      </span>
                    </td>
                    <td className="num text-right">{h.rows}</td>
                    <td className="num text-right">
                      {h.reviewed}
                      <span className="text-ink-3"> / {h.rows}</span>
                    </td>
                    <td className={`num text-right ${h.errors ? "text-brick" : "text-ink-3"}`}>{h.errors}</td>
                    <td className={`num text-right ${h.warnings ? "text-amber" : "text-ink-3"}`}>{h.warnings}</td>
                    <td className="text-[12px] text-ink-3">{h.model}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-3 text-[12px] text-ink-3">
            Checks compare the report with SIGÉOM: length within 1 %, azimuth and dip within 2°. “○” means excluded:
            the depth unit was chosen from the SIGÉOM length, so the length comparison would be circular.
          </p>
        </div>
      ) : null}
    </div>
  );
}
