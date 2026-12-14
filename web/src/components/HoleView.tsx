"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import { EvidenceViewer } from "@/components/EvidenceViewer";
import { ApiState } from "@/components/Shell";
import { StripLog } from "@/components/StripLog";
import { CheckChip, FlagBadge, ReviewMark, SeverityMark } from "@/components/ui";
import { postJson, useApi } from "@/lib/api";
import { deg, gpt, metres, num, pct } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { AnyRow, AssayRow, HoleDetail, LithologyRow, Meta, RowTable, SurveyRow } from "@/lib/types";
import { useReviewer } from "@/lib/useReviewer";

type Selection = { table: RowTable | "holes"; rowId: string; field?: string } | null;

export function HoleView({ uid }: { uid: string }) {
  const { t, h: tr } = useI18n();
  const { data, error, loading, reload } = useApi<HoleDetail>(`/api/holes/${uid}`);
  const meta = useApi<Meta>("/api/meta");
  const [tab, setTab] = useState<RowTable>("lithology");
  const [sel, setSel] = useState<Selection>(null);
  const [page, setPage] = useState<number | null>(null);
  const [editing, setEditing] = useState(false);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const { reviewer, setReviewer } = useReviewer();

  const rows: AnyRow[] = useMemo(() => (data ? data[tab] : []), [data, tab]);
  const current = useMemo<AnyRow | null>(() => {
    if (!data || !sel || sel.table === "holes") return null;
    return data[sel.table].find((r) => r.row_id === sel.rowId) ?? null;
  }, [data, sel]);

  // First selection once the data arrives: the row from ?row= (review-queue links), else
  // the first row. Done while rendering, guarded by `initialised` (React's pattern for
  // adjusting state when data changes), so no effect is needed.
  const [initialised, setInitialised] = useState(false);
  if (data && !initialised) {
    setInitialised(true);
    const want = typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("row");
    const tables = ["lithology", "assays", "surveys"] as const;
    const hitTable = tables.find((tb) => data[tb].some((r) => r.row_id === want));
    const startTable = hitTable ?? tables.find((tb) => data[tb].length > 0) ?? "lithology";
    const row = hitTable ? data[hitTable].find((r) => r.row_id === want) : data[startTable][0];
    setTab(startTable);
    if (row) {
      setSel({ table: startTable, rowId: row.row_id });
      setPage(row.page);
    } else setPage(data.hole.pages[0] ?? 1);
  }

  const select = useCallback(
    (table: RowTable, rowId: string) => {
      setTab(table);
      setSel({ table, rowId });
      const r = data?.[table].find((x) => x.row_id === rowId);
      if (r) setPage(r.page);
      setEditing(false);
    },
    [data],
  );

  const act = useCallback(
    async (status: "approved" | "rejected" | "unreviewed") => {
      if (!current || !reviewer) {
        setMsg(reviewer ? tr("Select a row first.") : tr("Enter your name as reviewer first."));
        return;
      }
      setBusy(true);
      try {
        await postJson("/api/review/status", { table: tab, row_id: current.row_id, status, reviewer });
        reload();
        setMsg(null);
      } catch (e) {
        setMsg(tr((e as Error).message));
      } finally {
        setBusy(false);
      }
    },
    [current, reviewer, tab, reload, tr],
  );

  // Keyboard: j/k move, a approve, x reject, u clear, e edit, 1/2/3 tables.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT") return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const i = rows.findIndex((r) => r.row_id === sel?.rowId);
      if (e.key === "j" || e.key === "ArrowDown") {
        const n = rows[Math.min(i + 1, rows.length - 1)];
        if (n) select(tab, n.row_id);
        e.preventDefault();
      } else if (e.key === "k" || e.key === "ArrowUp") {
        const n = rows[Math.max(i - 1, 0)];
        if (n) select(tab, n.row_id);
        e.preventDefault();
      } else if (e.key === "a") void act("approved");
      else if (e.key === "x") void act("rejected");
      else if (e.key === "u") void act("unreviewed");
      else if (e.key === "e") setEditing(true);
      else if (e.key === "n" && tab !== "surveys") setAdding(true);
      else if (e.key === "1") setTab("lithology");
      else if (e.key === "2") setTab("assays");
      else if (e.key === "3") setTab("surveys");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [rows, sel, tab, select, act]);

  useEffect(() => {
    document.querySelector("tr.selected")?.scrollIntoView({ block: "nearest" });
  }, [sel]);

  if (error || (loading && !data)) return <ApiState error={error} loading={loading} />;
  if (!data) return null;
  const h = data.hole;
  const m = data.match;
  const evidence = current ? current.evidence_text : sel?.field ? h.field_provenance[sel.field]?.evidence_text : null;
  const bbox = current ? current.bbox : null;

  return (
    <div className="grid h-full min-h-0 grid-cols-[minmax(0,1fr)_minmax(380px,42%)]">
      <div className="flex min-h-0 flex-col overflow-hidden">
        {/* Header */}
        <header className="border-b border-rule bg-panel px-5 pb-3 pt-4">
          <div className="flex items-baseline gap-3">
            <Link href="/holes" className="text-[12.5px] text-ink-3 hover:text-ink">
              {t("hole.back")}
            </Link>
            <h1 className="text-[20px] font-semibold tracking-tight">{h.hole_id_raw}</h1>
            <span className="text-[13px] text-ink-2">
              {h.doc_id}
              {h.year ? ` · ${h.year}` : ""}
              {h.company ? ` · ${h.company}` : ""}
            </span>
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {m?.sigeom_id ? (
              <span className="mr-1 text-[12px] text-ink-2">
                SIGÉOM <span className="num">{m.sigeom_hole_id}</span> ({m.method.replace("_", " ")})
              </span>
            ) : (
              <span className="mr-1 text-[12px] text-ink-3">{t("map.unmatched")}</span>
            )}
            <CheckChip label={tr("Length")} value={m?.length_check ?? null} detail={m?.length_diff_pct != null ? pct(m.length_diff_pct) : undefined} />
            <CheckChip label={tr("Azimuth")} value={m?.azimuth_check ?? null} detail={m?.azimuth_diff != null ? deg(m.azimuth_diff) : undefined} />
            <CheckChip label={tr("Dip")} value={m?.dip_check ?? null} detail={m?.dip_diff != null ? deg(m.dip_diff) : undefined} />
            <span className="ml-2 text-[12px] text-ink-3">
              {tr("extracted by")} {h.method} · {h.model}
            </span>
          </div>
          <UnitBanner detail={data} reviewer={reviewer} onDone={reload} />
          <GoldPriceBanner detail={data} reviewer={reviewer} onDone={reload} />
        </header>

        <div className="grid min-h-0 flex-1 grid-cols-[150px_minmax(0,1fr)] overflow-hidden">
          <div className="overflow-auto border-r border-rule bg-panel px-1 py-3">
            <StripLog
              lithology={data.lithology}
              assays={data.assays}
              lengthM={h.length_m}
              selected={sel?.rowId ?? null}
              onSelect={select}
            />
          </div>

          <div className="flex min-h-0 flex-col">
            <Collar detail={data} onField={(field, p) => { setSel({ table: "holes", rowId: h.hole_uid, field }); setPage(p); }} />

            {/* Review toolbar */}
            <div className="flex flex-wrap items-center gap-2 border-y border-rule bg-panel px-4 py-2 text-[12.5px]">
              <div className="flex gap-px rounded-[3px] border border-rule p-px">
                {(["lithology", "assays", "surveys"] as const).map((tb, i) => (
                  <button
                    key={tb}
                    onClick={() => setTab(tb)}
                    className={`rounded-[2px] px-2.5 py-1 ${tab === tb ? "bg-ink text-paper" : "text-ink-2 hover:bg-rule-2"}`}
                  >
                    {t(tb === "lithology" ? "hole.lithology" : tb === "assays" ? "hole.assays" : "hole.surveys")}{" "}
                    <span className="num opacity-70">{data[tb].length}</span>
                    <kbd className="ml-1.5 hidden xl:inline">{i + 1}</kbd>
                  </button>
                ))}
              </div>
              <div className="ml-auto flex items-center gap-1.5">
                {reviewer ? (
                  <button className="text-ink-3 hover:text-ink" onClick={() => setReviewer("")} title={tr("Change reviewer")}>
                    {reviewer}
                  </button>
                ) : (
                  <input
                    placeholder={t("review.who")}
                    className="w-32 rounded-[3px] border border-rule px-2 py-1"
                    onKeyDown={(e) => {
                      if (e.key === "Enter") setReviewer((e.target as HTMLInputElement).value.trim());
                    }}
                  />
                )}
                <ToolButton onClick={() => act("approved")} disabled={busy} k="a" tone="pine">
                  {t("review.approve")}
                </ToolButton>
                <ToolButton onClick={() => act("rejected")} disabled={busy} k="x" tone="brick">
                  {t("review.reject")}
                </ToolButton>
                <ToolButton onClick={() => setEditing(true)} disabled={busy || !current} k="e">
                  {t("review.edit")}
                </ToolButton>
                <ToolButton onClick={() => act("unreviewed")} disabled={busy} k="u">
                  {t("review.undo")}
                </ToolButton>
                <ToolButton onClick={() => setAdding(true)} disabled={busy || tab === "surveys"} k="n">
                  {t("review.add")}
                </ToolButton>
              </div>
            </div>
            {msg ? <div className="bg-amber-soft px-4 py-1.5 text-[12.5px] text-amber">{msg}</div> : null}
            {editing && current ? (
              <EditPanel
                key={`${tab}-${current.row_id}`}
                table={tab}
                row={current}
                editable={meta.data?.editable[tab] ?? {}}
                reviewer={reviewer}
                onClose={() => setEditing(false)}
                onSaved={() => {
                  setEditing(false);
                  reload();
                }}
              />
            ) : null}

            {adding && tab !== "surveys" ? (
              <AddRowPanel
                table={tab}
                holeUid={h.hole_uid}
                page={page ?? h.pages[0] ?? 1}
                unit={h.depth_unit}
                reviewer={reviewer}
                onClose={() => setAdding(false)}
                onSaved={() => {
                  setAdding(false);
                  reload();
                }}
              />
            ) : null}
            <div className="min-h-0 flex-1 overflow-auto">
              {tab === "lithology" ? (
                <LithologyTable rows={data.lithology} sel={sel?.rowId} onSelect={(id) => select("lithology", id)} />
              ) : tab === "assays" ? (
                <AssayTable rows={data.assays} sel={sel?.rowId} onSelect={(id) => select("assays", id)} />
              ) : (
                <SurveyTable rows={data.surveys} sel={sel?.rowId} onSelect={(id) => select("surveys", id)} />
              )}
            </div>
            {current?.flags.length ? (
              <div className="border-t border-rule bg-panel px-4 py-2 text-[12px]">
                {current.flags.map((f, i) => (
                  <div key={i} className="flex gap-2 py-0.5">
                    <FlagBadge flag={f} />
                    <span className="text-ink-2">{f.message}</span>
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        </div>
      </div>

      <div className="min-h-0 border-l border-rule bg-panel">
        {page ? (
          <EvidenceViewer
            docId={current?.doc_id ?? h.doc_id}
            page={page}
            pages={h.pages}
            bbox={bbox}
            evidence={evidence ?? null}
            label={
              current
                ? `${tab} row ${current.row_no + 1} · ${current.confidence} confidence · ${current.model}`
                : sel?.field
                  ? `collar field: ${sel.field}`
                  : undefined
            }
            onPage={setPage}
          />
        ) : null}
      </div>
    </div>
  );
}

function ToolButton({
  children, onClick, disabled, k, tone,
}: { children: React.ReactNode; onClick: () => void; disabled?: boolean; k: string; tone?: "pine" | "brick" }) {
  const toneCls =
    tone === "pine" ? "hover:border-pine hover:text-pine" : tone === "brick" ? "hover:border-brick hover:text-brick" : "hover:border-ink-3";
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      className={`flex items-center gap-1.5 rounded-[3px] border border-rule px-2 py-1 text-ink-2 disabled:opacity-40 ${toneCls}`}
    >
      {children}
      <kbd>{k}</kbd>
    </button>
  );
}

function UnitBanner({ detail, reviewer, onDone }: { detail: HoleDetail; reviewer: string; onDone: () => void }) {
  const { t, h: tr } = useI18n();
  const src = detail.hole.depth_unit_source;
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  if (src !== "none" && src !== "sigeom_length") return null;
  const set = async (unit: "ft" | "m") => {
    if (!reviewer) return;
    setBusy(true);
    setErr(null);
    try {
      await postJson("/api/review/unit", {
        doc_id: detail.hole.doc_id, hole_key: detail.hole.hole_key, unit, reviewer,
        note: src === "sigeom_length" ? "confirmed SIGÉOM-length proposal" : "set by reviewer",
      });
      onDone();
    } catch (e) {
      setErr(tr((e as Error).message));
    } finally {
      setBusy(false);
    }
  };
  const proposal = detail.unit_overrides.find((o) => o.source === "sigeom_length");
  return (
    <div className="mt-2.5 flex flex-wrap items-center gap-2 rounded-[3px] border border-amber/30 bg-amber-soft px-3 py-1.5 text-[12.5px] text-amber">
      <span>{src === "none" ? t("hole.unitMissing") : t("hole.unitProposed")}</span>
      {proposal?.note ? <span className="num text-[11.5px] opacity-80">({proposal.note})</span> : null}
      <span className="ml-auto flex items-center gap-1">
        {t("hole.setUnit")}:
        {(["ft", "m"] as const).map((u) => (
          <button
            key={u}
            disabled={busy || !reviewer}
            onClick={() => set(u)}
            title={reviewer ? undefined : tr("Enter your reviewer name first.")}
            className="rounded-[3px] border border-amber/40 bg-panel px-2 py-0.5 text-ink hover:border-amber disabled:opacity-50"
          >
            {u}
          </button>
        ))}
      </span>
      {err ? <span className="basis-full text-brick">{err}</span> : null}
    </div>
  );
}

/** Assays printed as dollars per ton convert only once a reviewer enters the report's gold price. */
function GoldPriceBanner({ detail, reviewer, onDone }: { detail: HoleDetail; reviewer: string; onDone: () => void }) {
  const { h: tr } = useI18n();
  const price = detail.gold_price ?? null;
  const [value, setValue] = useState("");
  const [evidence, setEvidence] = useState("");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const dollarRows = detail.assays.filter((a) =>
    a.flags.some((f) => f.code === "au_dollar_value" || f.code === "au_from_dollar_value"),
  ).length;
  if (!dollarRows) return null;
  const save = async (p: number | null) => {
    if (!reviewer) return setErr(tr("Enter your reviewer name first."));
    if (p !== null && !(p > 0)) return setErr(tr("Enter a price above zero."));
    setBusy(true);
    setErr(null);
    try {
      await postJson("/api/review/gold-price", {
        doc_id: detail.hole.doc_id, price_per_oz: p, evidence: evidence.trim() || null, reviewer,
      });
      setOpen(false);
      onDone();
    } catch (e) {
      setErr(tr((e as Error).message));
    } finally {
      setBusy(false);
    }
  };
  const cls = price
    ? "border-rule bg-panel text-ink-2"
    : "border-amber/30 bg-amber-soft text-amber";
  return (
    <div className={`mt-2 flex flex-wrap items-center gap-2 rounded-[3px] border px-3 py-1.5 text-[12.5px] ${cls}`}>
      {price ? (
        <span>
          {tr("Dollar values ({n} of this hole's assays) converted at {p} $ per troy ounce, the report's price as confirmed by {who}.", {
            n: dollarRows, p: num(price.price_per_oz, 2), who: price.set_by,
          })}
          {price.evidence ? <span className="ml-1 text-ink-3">({price.evidence})</span> : null}
        </span>
      ) : (
        <span>
          {tr("Gold is given as a dollar value per ton ({n} of this hole's assays). It converts to g/t once you enter the gold price the report used.", { n: dollarRows })}
        </span>
      )}
      <span className="ml-auto flex items-center gap-1.5">
        {open ? (
          <>
            <input
              autoFocus value={value} onChange={(e) => setValue(e.target.value)} placeholder="35.00"
              className="num w-20 rounded-[3px] border border-rule bg-panel px-1.5 py-0.5 text-ink"
              aria-label={tr("Gold price, $ per troy ounce")}
            />
            <input
              value={evidence} onChange={(e) => setEvidence(e.target.value)}
              placeholder={tr("Where it is printed, e.g. p. 2: gold at $35.00")}
              className="w-72 rounded-[3px] border border-rule bg-panel px-1.5 py-0.5 text-ink"
            />
            <button disabled={busy} onClick={() => save(Number(value.replace(",", ".")))}
              className="rounded-[3px] bg-ink px-2 py-0.5 text-paper disabled:opacity-50">{tr("Save")}</button>
            <button onClick={() => setOpen(false)} className="rounded-[3px] border border-rule bg-panel px-2 py-0.5 text-ink">
              {tr("Cancel")}
            </button>
          </>
        ) : (
          <>
            <button disabled={!reviewer} title={reviewer ? undefined : tr("Enter your reviewer name first.")}
              onClick={() => { setValue(price ? String(price.price_per_oz) : ""); setOpen(true); }}
              className="rounded-[3px] border border-amber/40 bg-panel px-2 py-0.5 text-ink hover:border-amber disabled:opacity-50">
              {price ? tr("Change price") : tr("Enter gold price")}
            </button>
            {price ? (
              <button disabled={busy || !reviewer} onClick={() => save(null)}
                className="text-ink-3 hover:text-ink disabled:opacity-50">{tr("Clear")}</button>
            ) : null}
          </>
        )}
      </span>
      {err ? <span className="basis-full text-brick">{err}</span> : null}
    </div>
  );
}

function Collar({ detail, onField }: { detail: HoleDetail; onField: (field: string, page: number) => void }) {
  const { t, h: tr } = useI18n();
  const h = detail.hole;
  const s = detail.sigeom;
  const prov = h.field_provenance;
  const cell = (label: string, value: string, field?: string, sub?: string) => {
    const p = field ? prov[field] : undefined;
    return (
      <div className="min-w-0">
        <div className="text-[11px] uppercase tracking-wide text-ink-3">{label}</div>
        {p ? (
          <button
            onClick={() => onField(field as string, p.page)}
            className="num text-left text-[13px] underline decoration-rule decoration-dotted underline-offset-2 hover:decoration-oxide"
            title={`${t("hole.source")}: p. ${p.page} — ${p.evidence_text ?? ""}`}
          >
            {value}
          </button>
        ) : (
          <div className="num text-[13px]">{value}</div>
        )}
        {sub ? <div className="num text-[11px] text-ink-3">{sub}</div> : null}
      </div>
    );
  };
  return (
    <div className="grid grid-cols-[repeat(auto-fill,minmax(130px,1fr))] gap-x-4 gap-y-2.5 bg-panel px-4 py-3">
      {cell(
        t("collar.en"),
        h.easting != null ? `${num(h.easting, 0)} / ${num(h.northing, 0)}` : (h.easting_raw ?? "—"),
        h.coords_source === "report" ? "easting_or_departure" : undefined,
        h.coords_source === "sigeom" ? tr("from SIGÉOM (EPSG:26918)") : undefined,
      )}
      {cell(t("collar.grid"), h.grid_type.replaceAll("_", " "), prov.easting_or_departure ? "easting_or_departure" : undefined,
        h.easting_raw ? `${tr("report")}: ${h.easting_raw} / ${h.northing_raw ?? "—"}` : undefined)}
      {cell(t("col.azimuth"), deg(h.azimuth), "azimuth", s?.azimuth != null ? `SIGÉOM ${deg(s.azimuth)}` : undefined)}
      {cell(t("col.dip"), deg(h.dip), "dip", s?.dip != null ? `SIGÉOM ${deg(s.dip)}` : undefined)}
      {cell(t("col.length"), metres(h.length_m), "length", s?.length_m != null ? `SIGÉOM ${metres(s.length_m)}` : undefined)}
      {cell(t("col.unit"), `${h.depth_unit ?? "—"} (${h.depth_unit_source.replaceAll("_", " ")})`)}
    </div>
  );
}

function Depth({ m, raw, unit }: { m: number | null; raw: string | null; unit: string | null }) {
  return (
    <span title={raw ? `printed: ${raw}${unit ? ` ${unit}` : ""}` : undefined}>
      {m === null ? <span className="text-ink-3">{raw ?? "—"}</span> : num(m, 2)}
    </span>
  );
}

function rowCls(id: string, sel?: string, status?: string) {
  return `selectable ${id === sel ? "selected" : ""} ${status === "rejected" ? "opacity-50" : ""}`;
}

function LithologyTable({ rows, sel, onSelect }: { rows: LithologyRow[]; sel?: string; onSelect: (id: string) => void }) {
  const { t, h: tr } = useI18n();
  return (
    <table className="data">
      <thead>
        <tr>
          <th className="w-4" />
          <th className="w-4" />
          <th className="text-right">{t("col.from")}</th>
          <th className="text-right">{t("col.to")}</th>
          <th>{t("col.description")}</th>
          <th>{t("col.page")}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.row_id} className={rowCls(r.row_id, sel, r.review_status)} onClick={() => onSelect(r.row_id)}>
            <td><SeverityMark flags={r.flags} /></td>
            <td><ReviewMark status={r.review_status} /></td>
            <td className="num text-right"><Depth m={r.from_m} raw={r.from_raw} unit={r.depth_unit} /></td>
            <td className="num text-right"><Depth m={r.to_m} raw={r.to_raw} unit={r.depth_unit} /></td>
            <td className="max-w-[520px]">
              {r.rock_code_raw ? <span className="mr-1.5 font-mono text-[12px] text-ink-2">{r.rock_code_raw}</span> : null}
              {r.description_raw}
              {r.edited_fields.length ? <span className="ml-1 text-[11px] text-slate">({tr("edited")})</span> : null}
              {r.description_en && r.description_en.trim() !== (r.description_raw ?? "").trim() ? (
                <div className="mt-0.5 text-[12px] text-ink-3" title={tr("Machine translation by {m}", { m: r.description_en_model ?? "" })}>
                  <span className="mr-1 rounded-[2px] border border-rule px-1 font-mono text-[10px]">EN · machine</span>
                  {r.description_en}
                </div>
              ) : null}
            </td>
            <td className="num text-ink-3">{r.page}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function AssayTable({ rows, sel, onSelect }: { rows: AssayRow[]; sel?: string; onSelect: (id: string) => void }) {
  const { t, h: tr } = useI18n();
  return (
    <table className="data">
      <thead>
        <tr>
          <th className="w-4" />
          <th className="w-4" />
          <th>{t("col.sample")}</th>
          <th className="text-right">{t("col.from")}</th>
          <th className="text-right">{t("col.to")}</th>
          <th className="text-right">{t("col.au")}</th>
          <th>{t("col.printed")}</th>
          <th>{t("col.page")}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.row_id} className={rowCls(r.row_id, sel, r.review_status)} onClick={() => onSelect(r.row_id)}>
            <td><SeverityMark flags={r.flags} /></td>
            <td><ReviewMark status={r.review_status} /></td>
            <td className="num">{r.sample_id ?? "—"}</td>
            <td className="num text-right"><Depth m={r.from_m} raw={r.from_raw} unit={r.depth_unit} /></td>
            <td className="num text-right"><Depth m={r.to_m} raw={r.to_raw} unit={r.depth_unit} /></td>
            <td className="num text-right">
              {r.below_detection ? (
                <span className="text-ink-3" title={tr("below detection: not converted to zero")}>
                  &lt;DL{r.detection_limit_gpt != null ? ` (${gpt(r.detection_limit_gpt)})` : ""}
                </span>
              ) : (
                gpt(r.au_gpt)
              )}
            </td>
            <td className="num text-ink-2">
              {r.au_value_raw ?? "—"} <span className="text-ink-3">{r.au_unit_raw ?? ""}</span>
            </td>
            <td className="num text-ink-3">{r.page}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function SurveyTable({ rows, sel, onSelect }: { rows: SurveyRow[]; sel?: string; onSelect: (id: string) => void }) {
  const { t } = useI18n();
  return (
    <table className="data">
      <thead>
        <tr>
          <th className="w-4" />
          <th className="w-4" />
          <th className="text-right">{t("col.depth")}</th>
          <th className="text-right">{t("col.azimuth")}</th>
          <th className="text-right">{t("col.dip")}</th>
          <th>{t("col.printed")}</th>
          <th>{t("col.page")}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.row_id} className={rowCls(r.row_id, sel, r.review_status)} onClick={() => onSelect(r.row_id)}>
            <td><SeverityMark flags={r.flags} /></td>
            <td><ReviewMark status={r.review_status} /></td>
            <td className="num text-right"><Depth m={r.depth_m} raw={r.depth_raw} unit={r.depth_unit} /></td>
            <td className="num text-right">{deg(r.azimuth)}</td>
            <td className="num text-right">{deg(r.dip)}</td>
            <td className="num text-ink-2">{[r.depth_raw, r.azimuth_raw, r.dip_raw].filter(Boolean).join(" · ")}</td>
            <td className="num text-ink-3">{r.page}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function EditPanel({
  table, row, editable, reviewer, onClose, onSaved,
}: {
  table: RowTable; row: AnyRow; editable: Record<string, string>; reviewer: string;
  onClose: () => void; onSaved: () => void;
}) {
  const { h: tr } = useI18n();
  const fields = Object.keys(editable);
  const [field, setField] = useState(fields[0] ?? "");
  const current = (row as unknown as Record<string, unknown>)[field];
  const [value, setValue] = useState(current == null ? "" : String(current));
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const chooseField = (f: string) => {
    setField(f);
    const v = (row as unknown as Record<string, unknown>)[f];
    setValue(v == null ? "" : String(v));
  };
  const save = async () => {
    if (!reviewer) return setErr(tr("Enter your reviewer name first."));
    try {
      await postJson("/api/review/edit", {
        table, row_id: row.row_id, field, value: value === "" ? null : value, reviewer, note: note || null,
      });
      onSaved();
    } catch (e) {
      setErr(tr((e as Error).message));
    }
  };
  return (
    <div className="flex flex-wrap items-end gap-2 border-b border-rule bg-quartz px-4 py-2.5 text-[12.5px]">
      <label className="flex flex-col gap-0.5">
        <span className="text-ink-3">{tr("Field")}</span>
        <select value={field} onChange={(e) => chooseField(e.target.value)} className="rounded-[3px] border border-rule bg-panel px-1.5 py-1">
          {fields.map((f) => (
            <option key={f} value={f}>{f}</option>
          ))}
        </select>
      </label>
      <label className="flex flex-col gap-0.5">
        <span className="text-ink-3">{tr("New value ({type})", { type: editable[field] ?? "" })}</span>
        <input autoFocus value={value} onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") void save(); if (e.key === "Escape") onClose(); }}
          className="num w-40 rounded-[3px] border border-rule bg-panel px-2 py-1" />
      </label>
      <label className="flex flex-1 flex-col gap-0.5">
        <span className="text-ink-3">{tr("Note (why)")}</span>
        <input value={note} onChange={(e) => setNote(e.target.value)} className="rounded-[3px] border border-rule bg-panel px-2 py-1" />
      </label>
      <button onClick={save} className="rounded-[3px] bg-ink px-3 py-1 text-paper">{tr("Save")}</button>
      <button onClick={onClose} className="rounded-[3px] border border-rule px-3 py-1">{tr("Cancel")}</button>
      <div className="basis-full text-[11.5px] text-ink-3">
        {tr("The original value stays in the database and in the edit log; exports use the corrected value.")}
      </div>
      {err ? <div className="basis-full text-brick">{err}</div> : null}
    </div>
  );
}

function AddRowPanel({
  table, holeUid, page, unit, reviewer, onClose, onSaved,
}: {
  table: "lithology" | "assays"; holeUid: string; page: number; unit: string | null; reviewer: string;
  onClose: () => void; onSaved: () => void;
}) {
  const { h: tr } = useI18n();
  const [f, setF] = useState({ from_raw: "", to_raw: "", description_raw: "", sample_id: "", au_value_raw: "", au_unit_raw: "", note: "" });
  const [pg, setPg] = useState(String(page));
  const [err, setErr] = useState<string | null>(null);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });
  const save = async () => {
    if (!reviewer) return setErr(tr("Enter your reviewer name first."));
    const blank = (v: string) => (v.trim() === "" ? null : v.trim());
    try {
      await postJson("/api/review/add-row", {
        table, hole_uid: holeUid, page: Number(pg), reviewer, from_raw: blank(f.from_raw), to_raw: blank(f.to_raw),
        description_raw: table === "lithology" ? blank(f.description_raw) : null,
        sample_id: table === "assays" ? blank(f.sample_id) : null,
        au_value_raw: table === "assays" ? blank(f.au_value_raw) : null,
        au_unit_raw: table === "assays" ? blank(f.au_unit_raw) : null,
        note: blank(f.note),
      });
      onSaved();
    } catch (e) {
      setErr(tr((e as Error).message));
    }
  };
  const input = (label: string, k: keyof typeof f, w = "w-24") => (
    <label className="flex flex-col gap-0.5">
      <span className="text-ink-3">{label}</span>
      <input value={f[k]} onChange={set(k)} className={`num ${w} rounded-[3px] border border-rule bg-panel px-2 py-1`} />
    </label>
  );
  return (
    <div className="flex flex-wrap items-end gap-2 border-b border-rule bg-quartz px-4 py-2.5 text-[12.5px]">
      <label className="flex flex-col gap-0.5">
        <span className="text-ink-3">{tr("Page")}</span>
        <input value={pg} onChange={(e) => setPg(e.target.value)} className="num w-14 rounded-[3px] border border-rule bg-panel px-2 py-1" />
      </label>
      {input(unit ? tr("From (as printed, {unit})", { unit }) : tr("From (as printed)"), "from_raw")}
      {input(tr("To"), "to_raw")}
      {table === "lithology" ? input(tr("Description (original language)"), "description_raw", "w-72") : (
        <>
          {input(tr("Sample"), "sample_id")}
          {input(tr("Au as printed"), "au_value_raw")}
          {input(tr("Au unit"), "au_unit_raw")}
        </>
      )}
      {input(tr("Note"), "note", "w-40")}
      <button onClick={save} className="rounded-[3px] bg-ink px-3 py-1 text-paper">{tr("Add")}</button>
      <button onClick={onClose} className="rounded-[3px] border border-rule px-3 py-1">{tr("Cancel")}</button>
      <div className="basis-full text-[11.5px] text-ink-3">
        {tr(
          "A row the model missed, typed from the page. It is kept apart from the model's rows, marked as added by you, and counted as a missed row when recall is measured.",
        )}
      </div>
      {err ? <div className="basis-full text-brick">{err}</div> : null}
    </div>
  );
}
