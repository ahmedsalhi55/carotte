"use client";

import { useEffect, useState } from "react";

import { getJson } from "@/lib/api";
import { examineUrl } from "@/lib/format";
import { DEMO } from "@/lib/demo";
import { useI18n } from "@/lib/i18n";

interface Props {
  docId: string;
  page: number;
  pages: number[];
  bbox: [number, number, number, number] | null;
  evidence: string | null;
  label?: string;
  onPage: (p: number) => void;
  /** Show the "row not located" note when there is no box (row evidence only). */
  locateNote?: boolean;
}

/** The source page with the evidence row outlined. Page images are rendered locally from
 *  the downloaded PDF by the API; they are never published (ADR-006). */
export function EvidenceViewer({ docId, page, pages, bbox, evidence, label, onPage, locateNote = true }: Props) {
  const { t, h } = useI18n();
  const [zoom, setZoom] = useState(false);
  const src = `/api/documents/${encodeURIComponent(docId)}/pages/${page}.png?dpi=${zoom ? 170 : 110}`;
  const pageKey = `${docId}/${page}`;
  // Both are remembered with the page they belong to, so a page change needs no reset.
  const [loadedSrc, setLoadedSrc] = useState<string | null>(null);
  const [sized, setSized] = useState<{ key: string; width_pt: number; height_pt: number } | null>(null);
  const loaded = loadedSrc === src;
  const size = sized?.key === pageKey ? sized : null;

  useEffect(() => {
    if (DEMO) return;
    let alive = true;
    getJson<{ width_pt: number; height_pt: number }>(
      `/api/documents/${encodeURIComponent(docId)}/pages/${page}/size`,
    )
      .then((s) => alive && setSized({ key: `${docId}/${page}`, ...s }))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [docId, page]);

  useEffect(() => {
    if (!bbox || !loaded) return;
    document.getElementById("evidence-box")?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [bbox, loaded, zoom]);

  const idx = pages.indexOf(page);
  const box =
    bbox && size
      ? {
          left: `${(bbox[0] / size.width_pt) * 100}%`,
          top: `${(bbox[1] / size.height_pt) * 100}%`,
          width: `${((bbox[2] - bbox[0]) / size.width_pt) * 100}%`,
          height: `${((bbox[3] - bbox[1]) / size.height_pt) * 100}%`,
        }
      : null;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center gap-2 border-b border-rule px-3 py-2 text-[12.5px]">
        <span className="font-medium">{t("hole.evidence")}</span>
        <span className="text-ink-3">
          {docId} · p. <span className="num">{page}</span>
        </span>
        <div className="ml-auto flex items-center gap-1">
          <button
            className="rounded-[3px] border border-rule px-1.5 py-0.5 disabled:opacity-40"
            disabled={idx <= 0}
            onClick={() => onPage(pages[idx - 1])}
            aria-label={h("Previous page")}
          >
            ‹
          </button>
          <button
            className="rounded-[3px] border border-rule px-1.5 py-0.5 disabled:opacity-40"
            disabled={idx < 0 || idx >= pages.length - 1}
            onClick={() => onPage(pages[idx + 1])}
            aria-label={h("Next page")}
          >
            ›
          </button>
          <button
            className={`rounded-[3px] border px-1.5 py-0.5 ${zoom ? "border-ink bg-ink text-paper" : "border-rule"}`}
            onClick={() => setZoom((z) => !z)}
          >
            {zoom ? "1:1" : h("Zoom")}
          </button>
          <a
            href={examineUrl(docId)}
            target="_blank"
            rel="noreferrer"
            className="rounded-[3px] border border-rule px-1.5 py-0.5 text-ink-2 hover:text-ink"
            title={h("Official document on gq.mines.gouv.qc.ca")}
          >
            EXAMINE ↗
          </a>
        </div>
      </div>
      {DEMO ? (
        <div className="flex min-h-0 flex-1 flex-col items-start gap-3 overflow-auto bg-[#e9e6df] p-5 text-[13px] text-ink-2">
          <p>
            {h(
              "The public demo does not include the scans (they are not open-licensed). The value below is the row exactly as printed on page {page}. Open the official copy to see it on the scan.",
              { page },
            )}
          </p>
          <a
            href={examineUrl(docId)}
            target="_blank"
            rel="noreferrer"
            className="rounded-[3px] border border-rule bg-panel px-2.5 py-1 text-ink hover:border-ink-3"
          >
            {h("{doc}, page {page} on EXAMINE ↗", { doc: docId, page })}
          </a>
        </div>
      ) : (
      <div className="min-h-0 flex-1 overflow-auto bg-[#e9e6df] p-3">
        <div className={`relative mx-auto bg-white shadow-[0_0_0_1px_#dedad1] ${zoom ? "w-[160%]" : "w-full"}`}>
          {/* eslint-disable-next-line @next/next/no-img-element -- dynamic local page image */}
          <img src={src} alt={`${docId} page ${page}`} className="block w-full" onLoad={() => setLoadedSrc(src)} />
          {box ? (
            <div
              id="evidence-box"
              className="pointer-events-none absolute border-2 border-oxide bg-oxide/10"
              style={{ ...box, margin: "-3px", padding: "3px", boxSizing: "content-box" }}
            />
          ) : null}
        </div>
      </div>
      )}
      <div className="border-t border-rule bg-panel px-3 py-2 text-[12.5px]">
        {label ? <div className="mb-1 text-ink-3">{label}</div> : null}
        {locateNote && !bbox && evidence ? <div className="mb-1 text-[12px] text-amber">{t("hole.noBox")}</div> : null}
        <div className="num whitespace-pre-wrap rounded-[3px] bg-quartz px-2 py-1.5 text-[12.5px]">
          {evidence ?? "—"}
        </div>
      </div>
    </div>
  );
}
