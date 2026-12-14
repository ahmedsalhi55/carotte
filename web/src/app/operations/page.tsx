"use client";

import { ApiState, PageHeader } from "@/components/Shell";
import { Stat } from "@/components/ui";
import { useApi } from "@/lib/api";
import { int, num } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { Summary } from "@/lib/types";

interface Ops {
  summary: Summary;
  runs: { run_id: string; command: string; status: string; started_at: string; seconds: number; error: string | null }[];
  stages: { stage: string; docs: number; errors: number; avg_ms: number; total_s: number }[];
  errors: { ts: string; stage: string; doc_id: string; detail: string }[];
  usage: {
    backend: string;
    model: string;
    calls: number;
    failed: number;
    input_tokens: number;
    output_tokens: number;
    avg_s: number;
    api_equivalent_usd: number;
  }[];
}

const STATUS: Record<string, string> = {
  ok: "text-pine",
  partial: "text-amber",
  error: "text-brick",
  stopped: "text-amber",
  running: "text-slate",
};

export default function OperationsPage() {
  const { t, h } = useI18n();
  const { data, error, loading, reload } = useApi<Ops>("/api/operations");
  const s = data?.summary;
  return (
    <div>
      <PageHeader
        title={t("ops.title")}
        sub={h("Local telemetry: every pipeline run, stage timing, errors and model usage. Nothing leaves this machine.")}
        right={
          <button onClick={reload} className="rounded-[3px] border border-rule bg-panel px-2.5 py-1 text-[12.5px]">
            {h("Refresh")}
          </button>
        }
      />
      <ApiState error={error} loading={loading && !data} />
      {data && s ? (
        <div className="space-y-5 px-6 py-4">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <Stat label={h("Reports")} value={int(s.documents.ok)} hint={h("{n} pages", { n: int(s.pages_total) })} />
            <Stat label={h("Pages triaged")} value={int(s.pages_triaged)} hint={h("{n} rendered", { n: int(s.pages_rendered) })} />
            <Stat
              label={h("Pages extracted")}
              value={int(s.pages_extracted)}
              hint={h("{n} failed or invalid", { n: int(s.extraction_failures) })}
            />
            <Stat label={h("Holes")} value={int(s.holes)} hint={h("{n} matched to SIGÉOM", { n: int(s.holes_matched) })} />
            <Stat
              label={h("Interval rows")}
              value={int(s.rows.lithology + s.rows.assays + s.rows.surveys)}
              hint={h("{l} lith · {a} assay · {s} survey", { l: int(s.rows.lithology), a: int(s.rows.assays), s: int(s.rows.surveys) })}
            />
            <Stat
              label={h("Errors + warnings")}
              value={int((s.flags.error ?? 0) + (s.flags.warning ?? 0))}
              hint={`${h("{n} errors", { n: int(s.flags.error ?? 0) })} · ${h("{n} warnings", { n: int(s.flags.warning ?? 0) })}`}
            />
          </div>

          <section>
            <h2 className="mb-2 text-[14px] font-semibold">{h("Model usage (from data/usage_ledger.csv)")}</h2>
            <div className="overflow-hidden rounded-[3px] border border-rule bg-panel">
              <table className="data">
                <thead>
                  <tr>
                    <th>{h("Backend")}</th>
                    <th>{h("Model")}</th>
                    <th className="text-right">{h("Calls")}</th>
                    <th className="text-right">{h("Failed")}</th>
                    <th className="text-right">{h("Input tokens")}</th>
                    <th className="text-right">{h("Output tokens")}</th>
                    <th className="text-right">{h("Avg s / page")}</th>
                    <th className="text-right">{h("API-equivalent (estimate)")}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.usage.map((u) => (
                    <tr key={`${u.backend}-${u.model}`}>
                      <td>{u.backend}</td>
                      <td className="font-mono text-[12px]">{u.model}</td>
                      <td className="num text-right">{int(u.calls)}</td>
                      <td className="num text-right">{int(u.failed)}</td>
                      <td className="num text-right">{int(u.input_tokens)}</td>
                      <td className="num text-right">{int(u.output_tokens)}</td>
                      <td className="num text-right">{num(u.avg_s, 1)}</td>
                      <td className="num text-right">
                        {u.backend === "ollama" ? h("local, $0") : `$${num(u.api_equivalent_usd, 3)}`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {data.usage.length === 0 ? <div className="px-4 py-3 text-[13px] text-ink-3">{h("No model calls yet.")}</div> : null}
            </div>
            <p className="mt-1.5 text-[11.5px] text-ink-3">
              {h(
                "The API-equivalent figure is what `claude -p` reports for the call at list prices. On the Claude Pro plan nothing is billed per call. Local Ollama calls cost nothing but electricity.",
              )}
            </p>
          </section>

          <div className="grid gap-5 xl:grid-cols-2">
            <section>
              <h2 className="mb-2 text-[14px] font-semibold">{h("Stages")}</h2>
              <div className="overflow-hidden rounded-[3px] border border-rule bg-panel">
                <table className="data">
                  <thead>
                    <tr>
                      <th>{h("Stage")}</th>
                      <th className="text-right">{h("Documents")}</th>
                      <th className="text-right">{h("Errors")}</th>
                      <th className="text-right">{h("Avg ms / doc")}</th>
                      <th className="text-right">{h("Total s")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.stages.map((st) => (
                      <tr key={st.stage}>
                        <td>{st.stage}</td>
                        <td className="num text-right">{int(st.docs)}</td>
                        <td className={`num text-right ${st.errors ? "text-brick" : "text-ink-3"}`}>{int(st.errors)}</td>
                        <td className="num text-right">{int(st.avg_ms)}</td>
                        <td className="num text-right">{num(st.total_s, 1)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
            <section>
              <h2 className="mb-2 text-[14px] font-semibold">{h("Recent runs")}</h2>
              <div className="max-h-[360px] overflow-auto rounded-[3px] border border-rule bg-panel">
                <table className="data">
                  <thead>
                    <tr>
                      <th>{h("Command")}</th>
                      <th>{h("Started")}</th>
                      <th className="text-right">{h("Seconds")}</th>
                      <th>{h("Status")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.runs.map((r) => (
                      <tr key={r.run_id} title={r.error ?? undefined}>
                        <td className="font-mono text-[12px]">carotte {r.command}</td>
                        <td className="num text-[12px] text-ink-2">{String(r.started_at).slice(0, 19).replace("T", " ")}</td>
                        <td className="num text-right">{num(r.seconds, 1)}</td>
                        <td className={STATUS[r.status] ?? ""}>{r.status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </div>

          {data.errors.length ? (
            <section>
              <h2 className="mb-2 text-[14px] font-semibold">{h("Recent document errors")}</h2>
              <ul className="space-y-1 rounded-[3px] border border-rule bg-panel px-4 py-2 text-[12.5px]">
                {data.errors.map((e, i) => (
                  <li key={i} className="num">
                    <span className="text-ink-3">{String(e.ts).slice(0, 19)}</span> {e.stage} {e.doc_id}:{" "}
                    <span className="text-brick">{e.detail}</span>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
