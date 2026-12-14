"use client";

import { useState } from "react";

import { EvidenceViewer } from "@/components/EvidenceViewer";
import { PageHeader } from "@/components/Shell";
import { postJson, useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

interface Citation {
  doc_id: string;
  page: number;
  snippet: string;
}
interface AnswerOut {
  question: string;
  language: string;
  mode: "documents" | "sql" | "not_found";
  answer: string;
  citations: Citation[];
  sql: string | null;
  columns: string[];
  rows: (string | number | boolean | null)[][];
  retrieval: string;
  backend: string;
  note: string;
}

const MODE: Record<AnswerOut["mode"], [string, string]> = {
  documents: ["From the report pages", "border-pine/30 bg-pine-soft text-pine"],
  sql: ["From the extracted tables", "border-slate/30 bg-slate-soft text-slate"],
  not_found: ["Not found", "border-rule bg-rule-2 text-ink-2"],
};

export default function AskPage() {
  const { t } = useI18n();
  const examples = useApi<{ lang: string; question: string }[]>("/api/ask/examples");
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [history, setHistory] = useState<AnswerOut[]>([]);
  const [open, setOpen] = useState<Citation | null>(null);

  const submit = async (question: string) => {
    if (question.trim().length < 3 || busy) return;
    setBusy(true);
    setErr(null);
    try {
      const a = await postJson<AnswerOut>("/api/ask", { question });
      setHistory((h) => [a, ...h]);
      setOpen(a.citations[0] ?? null);
      setQ("");
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid h-full min-h-0 grid-cols-[minmax(0,1fr)_minmax(360px,40%)]">
      <div className="flex min-h-0 flex-col overflow-auto">
        <PageHeader
          title={t("nav.ask")}
          sub="Answers come only from the indexed report pages and the extracted tables, with the page for every claim. Check the cited page before relying on an answer."
        />
        <div className="space-y-4 px-6 py-4">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void submit(q);
            }}
            className="flex gap-2"
          >
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Ask in English or French, e.g. What was the ultimate depth of hole AN-1?"
              className="min-w-0 flex-1 rounded-[3px] border border-rule bg-panel px-3 py-2 text-[13.5px]"
            />
            <button
              disabled={busy || q.trim().length < 3}
              className="rounded-[3px] bg-ink px-4 py-2 text-[13px] text-paper hover:bg-ink-2 disabled:opacity-50"
            >
              {busy ? "Searching…" : "Ask"}
            </button>
          </form>
          {err ? <div className="rounded-[3px] bg-brick-soft px-3 py-2 text-[12.5px] text-brick">{err}</div> : null}
          {history.length === 0 && examples.data ? (
            <div>
              <div className="mb-1.5 text-[12px] uppercase tracking-wide text-ink-3">Examples from the test set</div>
              <div className="flex flex-wrap gap-1.5">
                {examples.data.slice(0, 10).map((e) => (
                  <button
                    key={e.question}
                    onClick={() => void submit(e.question)}
                    className="rounded-[3px] border border-rule bg-panel px-2 py-1 text-left text-[12.5px] text-ink-2 hover:border-ink-3 hover:text-ink"
                  >
                    <span className="mr-1 font-mono text-[10.5px] uppercase text-ink-3">{e.lang}</span>
                    {e.question}
                  </button>
                ))}
              </div>
            </div>
          ) : null}
          {history.map((a, i) => (
            <article key={`${a.question}-${i}`} className="rounded-[3px] border border-rule bg-panel">
              <header className="border-b border-rule-2 px-4 py-2.5">
                <div className="text-[13.5px] font-medium">{a.question}</div>
                <div className="mt-1 flex flex-wrap items-center gap-2 text-[11.5px] text-ink-3">
                  <span className={`rounded-[3px] border px-1.5 py-px ${MODE[a.mode][1]}`}>{MODE[a.mode][0]}</span>
                  {a.retrieval ? <span>retrieval: {a.retrieval}</span> : null}
                  <span>model: {a.backend}</span>
                </div>
              </header>
              <div className="px-4 py-3 text-[14px] leading-relaxed">{a.answer}</div>
              {a.citations.length ? (
                <ul className="border-t border-rule-2 px-4 py-2 text-[12.5px]">
                  {a.citations.map((c) => (
                    <li key={`${c.doc_id}-${c.page}`} className="py-0.5">
                      <button
                        onClick={() => setOpen(c)}
                        className={`num mr-2 rounded-[3px] border px-1.5 py-px ${
                          open?.doc_id === c.doc_id && open.page === c.page
                            ? "border-oxide bg-oxide-soft text-oxide"
                            : "border-rule hover:border-ink-3"
                        }`}
                      >
                        {c.doc_id} · p. {c.page}
                      </button>
                      <span className="text-ink-3">{c.snippet}</span>
                    </li>
                  ))}
                </ul>
              ) : null}
              {a.sql ? (
                <div className="border-t border-rule-2 px-4 py-2">
                  <div className="mb-1 text-[11.5px] uppercase tracking-wide text-ink-3">SQL run on the extracted tables (read-only)</div>
                  <pre className="overflow-auto rounded-[3px] bg-quartz px-2.5 py-2 font-mono text-[12px]">{a.sql}</pre>
                  {a.rows.length ? (
                    <div className="mt-2 max-h-64 overflow-auto rounded-[3px] border border-rule">
                      <table className="data">
                        <thead>
                          <tr>{a.columns.map((c) => <th key={c}>{c}</th>)}</tr>
                        </thead>
                        <tbody>
                          {a.rows.slice(0, 50).map((r, j) => (
                            <tr key={j}>{r.map((v, k) => <td key={k} className="num">{v === null ? "—" : String(v)}</td>)}</tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : null}
                </div>
              ) : null}
              {a.note ? <div className="border-t border-rule-2 px-4 py-1.5 text-[11.5px] text-ink-3">{a.note}</div> : null}
            </article>
          ))}
        </div>
      </div>
      <div className="min-h-0 border-l border-rule bg-panel">
        {open ? (
          <EvidenceViewer
            docId={open.doc_id}
            page={open.page}
            pages={[open.page]}
            bbox={null}
            evidence={open.snippet || null}
            label="Cited page"
            onPage={() => undefined}
            locateNote={false}
          />
        ) : (
          <div className="p-6 text-[13px] text-ink-3">The cited page opens here.</div>
        )}
      </div>
    </div>
  );
}
