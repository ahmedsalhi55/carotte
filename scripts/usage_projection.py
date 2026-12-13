"""Rule 6: measured cost per page (from data/usage_ledger.csv) -> projected cost per report.

Per page and model: mean tokens, duration and the API-equivalent cost that `claude -p`
reports (a client-side estimate; nothing is billed on the Pro plan).
Per report: extractable pages (triage) split fast/strong by text quality (ADR-014),
times the per-page means.

usage: uv run python scripts/usage_projection.py [N_REPORTS]
"""

import csv
import statistics as st
import sys
from collections import defaultdict

import duckdb

from carotte.config import get_settings
from carotte.pdf import open_pdf
from carotte.stages.extract import FAST_MODEL_MIN_TEXT_QUALITY
from carotte.stages.ocr import text_quality
from carotte.stages.triage import EXTRACTABLE

n_reports = int(sys.argv[1]) if len(sys.argv) > 1 else 40
s = get_settings()
with (s.data_dir / "usage_ledger.csv").open(newline="", encoding="utf-8") as fh:
    ledger = list(csv.DictReader(fh))
rows = [r for r in ledger if r["ok"] == "True"]
fails = len(ledger) - len(rows)


def num(x: str) -> float:
    return float(x) if x not in ("", "None") else 0.0


per_model: dict[str, dict[str, float]] = {}
by_model = defaultdict(list)
for r in rows:
    by_model[r["model"]].append(r)
print(f"Measured calls: {len(rows)} ok, {fails} failed\n")
print(
    f"{'model':<8} {'calls':>5} {'in+cache':>9} {'cache_rd':>9} {'output':>7} {'turns':>5} {'sec':>5} {'$equiv':>8}"
)
for m, rs in sorted(by_model.items()):
    tot_in = st.mean(
        num(r["input_tokens"]) + num(r["cache_read_tokens"]) + num(r["cache_creation_tokens"])
        for r in rs
    )
    d = {
        "in": tot_in,
        "cache_read": st.mean(num(r["cache_read_tokens"]) for r in rs),
        "out": st.mean(num(r["output_tokens"]) for r in rs),
        "turns": st.mean(num(r["num_turns"]) for r in rs),
        "sec": st.mean(num(r["duration_s"]) for r in rs),
        "usd": st.mean(num(r["total_cost_usd_reported"]) for r in rs),
    }
    per_model[m] = d
    print(
        f"{m:<8} {len(rs):>5} {d['in']:>9.0f} {d['cache_read']:>9.0f} {d['out']:>7.0f} {d['turns']:>5.1f} {d['sec']:>5.0f} {d['usd']:>8.4f}"
    )

fast, strong = s.claude_model_fast, s.claude_model_strong
if fast not in per_model or strong not in per_model:
    sys.exit("\nNeed measured calls for both the fast and the strong model to project.")

con = duckdb.connect(str(s.data_dir / "carotte.duckdb"), read_only=True)
docs = con.execute(
    "select doc_id, local_path from documents where status='ok' order by doc_id"
).fetchall()
print(
    f"\n{'report':<11} {'extract_pg':>10} {'fast':>5} {'strong':>6} {'out_tok':>8} {'hours':>6} {'$equiv':>7}"
)
per_report = []
for doc_id, path in docs:
    labels = dict(
        con.execute("select page, label from page_triage where doc_id=?", [doc_id]).fetchall()
    )
    n_fast = n_strong = 0
    with open_pdf(path) as pdf:
        for i, page in enumerate(pdf, start=1):
            if labels.get(i) not in EXTRACTABLE:
                continue
            q = text_quality([w[4] for w in page.get_text("words")])
            if q >= FAST_MODEL_MIN_TEXT_QUALITY:
                n_fast += 1
            else:
                n_strong += 1
    f, g = per_model[fast], per_model[strong]
    out = n_fast * f["out"] + n_strong * g["out"]
    hours = (n_fast * f["sec"] + n_strong * g["sec"]) / 3600
    usd = n_fast * f["usd"] + n_strong * g["usd"]
    per_report.append((n_fast + n_strong, out, hours, usd))
    print(
        f"{doc_id:<11} {n_fast + n_strong:>10} {n_fast:>5} {n_strong:>6} {out:>8.0f} {hours:>6.2f} {usd:>7.2f}"
    )

med = [st.median(x[i] for x in per_report) for i in range(4)]
print(
    f"\nMedian report: {med[0]:.0f} calls, {med[1]:.0f} output tokens, {med[2]:.2f} h, ${med[3]:.2f} API-equivalent"
)
print(
    f"Projection for {n_reports} reports (median x {n_reports}): {med[0] * n_reports:.0f} calls, "
    f"{med[2] * n_reports:.1f} h of model time, ${med[3] * n_reports:.0f} API-equivalent (estimate)"
)
