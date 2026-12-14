"""`carotte qa-eval`: score retrieval and answers on eval/qa_testset.json.

Retrieval (no model needed): hit@1/3/6 and mean reciprocal rank of the first retrieved chunk
whose (report, page) is an expected source.
Answers (one model call or two per question): the answer cites an expected page, and contains
the expected key strings (accents and case ignored). For questions with no expected source, the
correct output is "not found". These are automatic checks, not a human judgement of quality.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from carotte.qa.answer import Llm, ask
from carotte.qa.index import Retriever
from carotte.qa.text import fold

TESTSET = Path("eval/qa_testset.json")
RESULTS = Path("eval/qa_results.json")


def _rate(n: int, d: int) -> float | None:
    return round(100.0 * n / d, 1) if d else None


def run(
    con: duckdb.DuckDBPyConnection, retriever: Retriever, llm: Llm | None, testset: Path = TESTSET,
    out: Path = RESULTS,
) -> dict[str, Any]:  # fmt: skip
    qs = json.loads(testset.read_text(encoding="utf-8"))["questions"]
    details = []
    for q in qs:
        expected = {(d, int(p)) for d, p in q["expected"]}
        hits = retriever.search(q["question"], k=6)
        rank = next((i for i, h in enumerate(hits, start=1) if (h.doc_id, h.page) in expected), None)
        row: dict[str, Any] = {
            "id": q["id"], "lang": q["lang"], "question": q["question"], "answerable": bool(expected),
            "first_relevant_rank": rank, "retrieval": hits[0].method if hits else "none",
            "top": [f"{h.doc_id} p{h.page}" for h in hits[:3]],
        }  # fmt: skip
        if llm is not None:
            a = ask(q["question"], con, retriever, llm)
            cited = {(c.doc_id, c.page) for c in a.citations}
            text = fold(a.answer)
            row |= {
                "mode": a.mode, "answer": a.answer, "citations": sorted(f"{d} p{p}" for d, p in cited),
                "cites_expected": bool(cited & expected),
                "contains_expected": all(fold(s) in text for s in q["answer_contains"]),
                "sql": a.sql,
            }  # fmt: skip
        details.append(row)

    def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
        ans = [r for r in rows if r["answerable"]]
        neg = [r for r in rows if not r["answerable"]]
        s: dict[str, Any] = {
            "questions": len(rows),
            "retrieval_hit@1": _rate(sum(1 for r in ans if r["first_relevant_rank"] == 1), len(ans)),
            "retrieval_hit@3": _rate(sum(1 for r in ans if (r["first_relevant_rank"] or 99) <= 3), len(ans)),
            "retrieval_hit@6": _rate(sum(1 for r in ans if r["first_relevant_rank"] is not None), len(ans)),
            "retrieval_mrr": round(
                sum(1 / r["first_relevant_rank"] for r in ans if r["first_relevant_rank"]) / len(ans), 3
            )
            if ans
            else None,
        }
        if llm is not None:
            s |= {
                "answer_cites_expected_page": _rate(sum(1 for r in ans if r["cites_expected"]), len(ans)),
                "answer_contains_key_fact": _rate(sum(1 for r in ans if r["contains_expected"]), len(ans)),
                "answer_correct_and_cited": _rate(
                    sum(1 for r in ans if r["cites_expected"] and r["contains_expected"]), len(ans)
                ),
                "false_not_found": _rate(sum(1 for r in ans if r["mode"] == "not_found"), len(ans)),
                "not_found_when_absent": _rate(sum(1 for r in neg if r["mode"] == "not_found"), len(neg)),
            }
        return s

    result = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "retrieval_method": details[0]["retrieval"] if details else "none",
        "answer_backend": f"{llm.name}/{llm.model}" if llm is not None else None,
        "overall": summarise(details),
        "by_language": {lang: summarise([r for r in details if r["lang"] == lang]) for lang in ("en", "fr")},
        "questions": details,
        "note": "Automatic checks (expected page cited, key string present). "
        "Not a human judgement of answer quality.",
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return result
