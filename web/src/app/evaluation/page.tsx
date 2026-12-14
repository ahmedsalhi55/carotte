"use client";

import { ApiState, PageHeader } from "@/components/Shell";
import { useApi } from "@/lib/api";
import { num } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

interface Metric {
  name: string;
  value: number | null;
  n: number;
  unit: string;
  note?: string;
}
interface EvalResult {
  available: boolean;
  status?: "provisional" | "verified";
  generated_at?: string;
  gold_holes?: number;
  gold_verified?: number;
  sigeom_checks?: Metric[];
  field_metrics?: Metric[];
  by_era?: Record<string, Metric[]>;
  operational?: Metric[];
}

export default function EvaluationPage() {
  const { t, h } = useI18n();
  const { data, error, loading } = useApi<EvalResult>("/api/evaluation");
  return (
    <div>
      <PageHeader
        title={t("eval.title")}
        sub={h("Accuracy measured by `carotte eval`. Every number here can be reproduced from the repository.")}
      />
      <ApiState error={error} loading={loading && !data} />
      {data && !data.available ? (
        <div className="m-6 max-w-3xl rounded-[3px] border border-rule bg-panel px-4 py-3 text-[13px] text-ink-2">
          {h("No evaluation results yet. Run")} <code className="font-mono">uv run carotte eval</code>.
        </div>
      ) : null}
      {data?.available ? (
        <div className="space-y-5 px-6 py-4">
          <div
            className={`inline-block rounded-[3px] border px-2.5 py-1 text-[12.5px] ${
              data.status === "verified"
                ? "border-pine/30 bg-pine-soft text-pine"
                : "border-amber/30 bg-amber-soft text-amber"
            }`}
          >
            {data.status === "verified"
              ? h("Verified: gold values checked against the scans by a person.")
              : h("Provisional: {a} of {b} gold holes verified by a person so far.", { a: data.gold_verified ?? 0, b: data.gold_holes ?? 0 })}
          </div>
          <MetricTable title={h("Automatic checks against SIGÉOM (matched holes)")} rows={data.sigeom_checks ?? []} />
          <MetricTable title={h("Field accuracy against the gold set")} rows={data.field_metrics ?? []} />
          {Object.entries(data.by_era ?? {}).map(([era, rows]) => (
            <MetricTable key={era} title={h("By era: {era}", { era })} rows={rows} />
          ))}
          <MetricTable title={h("Operational")} rows={data.operational ?? []} />
        </div>
      ) : null}
    </div>
  );
}

function MetricTable({ title, rows }: { title: string; rows: Metric[] }) {
  const { h } = useI18n();
  if (!rows.length) return null;
  return (
    <section>
      <h2 className="mb-2 text-[14px] font-semibold">{title}</h2>
      <div className="max-w-4xl overflow-hidden rounded-[3px] border border-rule bg-panel">
        <table className="data">
          <thead>
            <tr>
              <th>{h("Metric")}</th>
              <th className="text-right">{h("Value")}</th>
              <th className="text-right">{h("n")}</th>
              <th>{h("Note")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.name}>
                <td>{r.name}</td>
                <td className="num text-right">{r.value === null ? "—" : `${num(r.value, 2)}${r.unit}`}</td>
                <td className="num text-right">{r.n}</td>
                <td className="text-[12px] text-ink-3">{r.note ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
