"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useMemo, useState } from "react";

import { ApiState } from "@/components/Shell";
import { CheckChip, StatusDot } from "@/components/ui";
import { useApi } from "@/lib/api";
import { int, metres } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { HoleSummary, Meta, Summary } from "@/lib/types";

const HoleMap = dynamic(() => import("@/components/HoleMap").then((m) => m.HoleMap), { ssr: false });

export default function MapPage() {
  const { t, h: tr } = useI18n();
  const holes = useApi<HoleSummary[]>("/api/holes");
  const sigeom = useApi<GeoJSON.FeatureCollection>("/api/map/sigeom");
  const meta = useApi<Meta>("/api/meta");
  const summary = useApi<Summary>("/api/summary");
  const [selected, setSelected] = useState<string | null>(null);
  const [geology, setGeology] = useState(true);
  const hole = useMemo(() => holes.data?.find((h) => h.hole_uid === selected) ?? null, [holes.data, selected]);

  const counts = useMemo(() => {
    const c = { matched: 0, unmatched: 0, needs_review: 0 };
    for (const h of holes.data ?? []) c[h.status] += 1;
    return c;
  }, [holes.data]);

  if (holes.error) return <ApiState error={holes.error} loading={false} />;

  return (
    <div className="grid h-full grid-cols-[1fr_320px]">
      <div className="relative min-h-0">
        <HoleMap
          holes={holes.data ?? []}
          sigeom={sigeom.data}
          aoi={meta.data?.aoi ?? null}
          showGeology={geology}
          selected={selected}
          onSelect={setSelected}
        />
        <div className="absolute left-3 top-3 rounded-[3px] border border-rule bg-panel/95 px-3 py-2 text-[12px]">
          <div className="mb-1.5 font-medium">{t("map.title")}</div>
          <Legend color="#4a5058" small label={`${t("map.sigeom")} · ${int(sigeom.data?.features.length)}`} />
          <Legend color="#2e5e4e" label={`${t("map.matched")} · ${counts.matched}`} />
          <Legend color="#3d5a80" label={`${t("map.unmatched")} · ${counts.unmatched}`} />
          <Legend color="#a4471e" label={`${t("map.review")} · ${counts.needs_review}`} />
          <div className="mt-1.5 flex items-center gap-2 text-ink-2">
            <span className="inline-block h-0 w-4 border-t border-dashed border-oxide" /> {t("map.aoi")}
          </div>
          <label className="mt-2 flex cursor-pointer items-center gap-2 text-ink-2">
            <input type="checkbox" checked={geology} onChange={(e) => setGeology(e.target.checked)} />
            {t("map.geology")}
          </label>
        </div>
      </div>

      <aside className="flex min-h-0 flex-col border-l border-rule bg-panel">
        <div className="border-b border-rule px-4 py-3">
          <div className="text-[12px] uppercase tracking-wide text-ink-3">{t("map.extracted")}</div>
          {summary.data ? (
            <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-[12.5px]">
              <dt className="text-ink-2">{tr("Reports")}</dt>
              <dd className="num text-right">{int(summary.data.documents.ok)}</dd>
              <dt className="text-ink-2">{tr("Pages extracted")}</dt>
              <dd className="num text-right">{int(summary.data.pages_extracted)}</dd>
              <dt className="text-ink-2">{tr("Holes")}</dt>
              <dd className="num text-right">{int(summary.data.holes)}</dd>
              <dt className="text-ink-2">{tr("Interval rows")}</dt>
              <dd className="num text-right">
                {int(summary.data.rows.lithology + summary.data.rows.assays + summary.data.rows.surveys)}
              </dd>
            </dl>
          ) : null}
        </div>
        <div className="min-h-0 flex-1 overflow-auto">
          {hole ? (
            <div className="space-y-3 px-4 py-4">
              <div>
                <div className="flex items-center gap-2">
                  <StatusDot status={hole.status} />
                  <span className="text-[16px] font-semibold">{hole.hole_id}</span>
                </div>
                <div className="mt-0.5 text-[12.5px] text-ink-2">
                  {hole.doc_id}
                  {hole.year ? ` · ${hole.year}` : ""}
                  {hole.sigeom_hole_id ? ` · SIGÉOM ${hole.sigeom_hole_id}` : ""}
                </div>
              </div>
              <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[12.5px]">
                <dt className="text-ink-2">{tr("Length")}</dt>
                <dd className="num">{metres(hole.length_m)}</dd>
                <dt className="text-ink-2">{tr("Depth unit")}</dt>
                <dd>
                  {hole.depth_unit ?? "—"} <span className="text-ink-3">({hole.depth_unit_source})</span>
                </dd>
                <dt className="text-ink-2">{tr("Rows")}</dt>
                <dd className="num">
                  {hole.rows} · {tr("{n} reviewed", { n: hole.reviewed })}
                </dd>
                <dt className="text-ink-2">{tr("Flags")}</dt>
                <dd className="num">
                  <span className="text-brick">{tr("{n} errors", { n: hole.errors })}</span> ·{" "}
                  <span className="text-amber">{tr("{n} warnings", { n: hole.warnings })}</span>
                </dd>
              </dl>
              <div className="flex flex-wrap gap-1.5">
                <CheckChip label={tr("Length")} value={hole.length_check} />
                <CheckChip label={tr("Azimuth")} value={hole.azimuth_check} />
                <CheckChip label={tr("Dip")} value={hole.dip_check} />
              </div>
              <Link
                href={`/holes/${hole.hole_uid}`}
                className="inline-block rounded-[3px] bg-ink px-3 py-1.5 text-[13px] text-paper hover:bg-ink-2"
              >
                {t("map.open")}
              </Link>
            </div>
          ) : (
            <div className="px-4 py-4 text-[13px] text-ink-3">{t("map.pick")}</div>
          )}
          <ul className="border-t border-rule">
            {(holes.data ?? []).map((h) => (
              <li key={h.hole_uid}>
                <button
                  onClick={() => setSelected(h.hole_uid)}
                  className={`flex w-full items-center gap-2 px-4 py-1.5 text-left text-[12.5px] hover:bg-rule-2 ${
                    selected === h.hole_uid ? "bg-quartz" : ""
                  }`}
                >
                  <StatusDot status={h.status} />
                  <span className="font-medium">{h.hole_id}</span>
                  <span className="ml-auto text-ink-3">{h.doc_id}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      </aside>
    </div>
  );
}

function Legend({ color, label, small }: { color: string; label: string; small?: boolean }) {
  return (
    <div className="flex items-center gap-2 text-ink-2">
      <span
        className="inline-block rounded-full"
        style={{ background: color, width: small ? 5 : 9, height: small ? 5 : 9, opacity: small ? 0.7 : 1 }}
      />
      {label}
    </div>
  );
}
