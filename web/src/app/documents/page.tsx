"use client";

import { ApiState, PageHeader } from "@/components/Shell";
import { useApi } from "@/lib/api";
import { examineUrl, int } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

interface Doc {
  doc_id: string;
  url: string;
  pages: number;
  status: string;
  extractable: number;
  extracted: number;
  holes: number;
}

export default function DocumentsPage() {
  const { t, h } = useI18n();
  const { data, error, loading } = useApi<Doc[]>("/api/documents");
  return (
    <div>
      <PageHeader
        title={t("nav.documents")}
        sub={h("GM statutory work reports downloaded from EXAMINE. The scans stay on this machine; links open the official copy.")}
      />
      <ApiState error={error} loading={loading && !data} />
      {data ? (
        <div className="px-6 py-4">
          <div className="overflow-hidden rounded-[3px] border border-rule bg-panel">
            <table className="data">
              <thead>
                <tr>
                  <th>{h("Report")}</th>
                  <th className="text-right">{h("Pages")}</th>
                  <th className="text-right">{h("Tables / logs (triage)")}</th>
                  <th className="text-right">{h("Pages extracted")}</th>
                  <th className="text-right">{h("Holes")}</th>
                  <th>{h("Status")}</th>
                  <th>{h("Source")}</th>
                </tr>
              </thead>
              <tbody>
                {data.map((d) => (
                  <tr key={d.doc_id}>
                    <td className="font-medium">{d.doc_id}</td>
                    <td className="num text-right">{int(d.pages)}</td>
                    <td className="num text-right">{int(d.extractable)}</td>
                    <td className="num text-right">{int(d.extracted)}</td>
                    <td className="num text-right">{int(d.holes)}</td>
                    <td className="text-ink-2">{d.status}</td>
                    <td>
                      <a className="text-ink-2 hover:text-oxide" href={examineUrl(d.doc_id)} target="_blank" rel="noreferrer">
                        EXAMINE ↗
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </div>
  );
}
