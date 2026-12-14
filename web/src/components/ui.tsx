"use client";

import type { Check, Flag, HoleSummary, ReviewStatus, Severity } from "@/lib/types";

const STATUS_BG: Record<HoleSummary["status"], string> = {
  matched: "bg-pine",
  unmatched: "bg-slate",
  needs_review: "bg-oxide",
};

export function StatusDot({ status }: { status: HoleSummary["status"] }) {
  return <span className={`inline-block h-2 w-2 shrink-0 rounded-full ${STATUS_BG[status]}`} title={status} />;
}

const CHECK_STYLE: Record<string, string> = {
  pass: "border-pine/30 bg-pine-soft text-pine",
  fail: "border-brick/30 bg-brick-soft text-brick",
  excluded: "border-rule bg-rule-2 text-ink-2",
  "n/a": "border-rule bg-panel text-ink-3",
};

export function CheckChip({ label, value, detail }: { label: string; value: Check; detail?: string }) {
  const v = value ?? "n/a";
  const mark = v === "pass" ? "✓" : v === "fail" ? "✗" : v === "excluded" ? "○" : "–";
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-[3px] border px-1.5 py-0.5 text-[11.5px] ${CHECK_STYLE[v]}`}
      title={v === "excluded" ? "Excluded: the value used is not independent of SIGÉOM" : v}
    >
      <span className="num">{mark}</span>
      {label}
      {detail ? <span className="num opacity-80">{detail}</span> : null}
    </span>
  );
}

const SEV_STYLE: Record<Severity, string> = {
  error: "bg-brick-soft text-brick border-brick/25",
  warning: "bg-amber-soft text-amber border-amber/25",
  info: "bg-slate-soft text-slate border-slate/20",
};

export function FlagBadge({ flag }: { flag: Flag }) {
  return (
    <span
      className={`inline-block rounded-[3px] border px-1 py-px font-mono text-[10.5px] leading-tight ${SEV_STYLE[flag.severity]}`}
      title={flag.message}
    >
      {flag.code}
    </span>
  );
}

export function worstSeverity(flags: Flag[]): Severity | null {
  if (flags.some((f) => f.severity === "error")) return "error";
  if (flags.some((f) => f.severity === "warning")) return "warning";
  if (flags.length) return "info";
  return null;
}

export function SeverityMark({ flags }: { flags: Flag[] }) {
  const s = worstSeverity(flags);
  if (!s) return <span className="inline-block w-2" />;
  const cls = s === "error" ? "bg-brick" : s === "warning" ? "bg-amber" : "bg-slate/60";
  return (
    <span
      className={`inline-block h-2 w-2 rounded-[1px] ${cls}`}
      title={flags.map((f) => `${f.code}: ${f.message}`).join("\n")}
    />
  );
}

const REVIEW_STYLE: Record<ReviewStatus, string> = {
  unreviewed: "text-ink-3",
  approved: "text-pine",
  edited: "text-slate",
  rejected: "text-brick line-through",
};

export function ReviewMark({ status }: { status: ReviewStatus }) {
  const label = { unreviewed: "·", approved: "✓", edited: "✎", rejected: "✗" }[status];
  return (
    <span className={`num text-[12px] ${REVIEW_STYLE[status]}`} title={status}>
      {label}
    </span>
  );
}

export function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-[3px] border border-rule bg-panel px-3.5 py-2.5">
      <div className="text-[11.5px] uppercase tracking-wide text-ink-3">{label}</div>
      <div className="num mt-0.5 text-[20px] font-medium">{value}</div>
      {hint ? <div className="mt-0.5 text-[11.5px] text-ink-3">{hint}</div> : null}
    </div>
  );
}
