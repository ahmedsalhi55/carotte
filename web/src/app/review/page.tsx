"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

import { ApiState, PageHeader } from "@/components/Shell";
import { FlagBadge } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { QueueItem } from "@/lib/types";

export default function ReviewPage() {
  const { t, h } = useI18n();
  const { data, error, loading } = useApi<QueueItem[]>("/api/review/queue");
  const [code, setCode] = useState<string>("");
  const codes = useMemo(() => {
    const c = new Map<string, number>();
    for (const q of data ?? []) c.set(q.code, (c.get(q.code) ?? 0) + 1);
    return [...c.entries()].sort((a, b) => b[1] - a[1]);
  }, [data]);
  const items = (data ?? []).filter((q) => !code || q.code === code);

  return (
    <div>
      <PageHeader
        title={t("nav.review")}
        sub={t("review.queue")}
        right={
          <div className="text-[12.5px] text-ink-2">
            {h("Keys in a hole:")} <kbd>j</kbd>/<kbd>k</kbd> {h("move")} · <kbd>a</kbd> {h("approve")} · <kbd>x</kbd>{" "}
            {h("reject")} · <kbd>e</kbd> {h("edit")} · <kbd>u</kbd> {h("clear")}
          </div>
        }
      />
      <ApiState error={error} loading={loading && !data} />
      {data ? (
        <div className="grid grid-cols-[220px_1fr] gap-4 px-6 py-4">
          <div className="space-y-0.5 text-[12.5px]">
            <button
              onClick={() => setCode("")}
              className={`flex w-full justify-between rounded-[3px] px-2 py-1 ${!code ? "bg-quartz" : "hover:bg-rule-2"}`}
            >
              {h("All")} <span className="num text-ink-3">{data.length}</span>
            </button>
            {codes.map(([c, n]) => (
              <button
                key={c}
                onClick={() => setCode(c)}
                className={`flex w-full justify-between rounded-[3px] px-2 py-1 font-mono text-[11.5px] ${
                  code === c ? "bg-quartz" : "hover:bg-rule-2"
                }`}
              >
                {c} <span className="num text-ink-3">{n}</span>
              </button>
            ))}
          </div>
          <div className="overflow-hidden rounded-[3px] border border-rule bg-panel">
            <table className="data">
              <thead>
                <tr>
                  <th>{h("Flag")}</th>
                  <th>{h("Report")}</th>
                  <th>{h("p.")}</th>
                  <th>{h("Row as printed")}</th>
                  <th>{h("Why")}</th>
                </tr>
              </thead>
              <tbody>
                {items.map((q) => (
                  <tr key={`${q.row_table}-${q.row_id}-${q.code}`} className="selectable">
                    <td><FlagBadge flag={{ code: q.code, severity: q.severity, message: q.message, stage: "" }} /></td>
                    <td className="whitespace-nowrap text-ink-2">{q.doc_id}</td>
                    <td className="num text-ink-3">{q.page ?? "—"}</td>
                    <td className="max-w-[420px]">
                      <Link
                        href={`/holes/${q.hole_uid}${q.row_table !== "holes" ? `?row=${q.row_id}` : ""}`}
                        className="num text-[12.5px] hover:text-oxide"
                      >
                        {q.evidence_text ?? `(${q.row_table})`}
                      </Link>
                    </td>
                    <td className="text-[12.5px] text-ink-2">{q.message}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {items.length === 0 ? <div className="px-4 py-6 text-[13px] text-ink-3">{h("Nothing to review.")}</div> : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}
