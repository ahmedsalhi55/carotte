"""Answer a question: numbers via SQL over the extracted tables, everything else from the pages.

Rules (CLAUDE.md, Q&A):
- every answer cites document and page; citations that do not point to a retrieved passage
  (or to a returned SQL row) are dropped;
- an answer with no valid citation becomes "Not found in the indexed reports." (French
  questions get the French sentence);
- the answer is in the language of the question;
- the SQL, when used, is returned so the UI shows it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import duckdb

from carotte.qa.index import Retriever
from carotte.qa.sql import SCHEMA_DOC, SqlResult, UnsafeSqlError, provenance_sql, run_sql
from carotte.qa.text import guess_language, snippet

NOT_FOUND = {"en": "Not found in the indexed reports.", "fr": "Introuvable dans les rapports indexés."}

_QUANT = re.compile(
    r"\b(how many|combien|count|nombre de|average|moyenne|mean|total|sum|max(imum)?|min(imum)?|highest|"
    r"lowest|plus (?:haut|élevé|profond|long)|deep(?:er|est)|longer|longest|greater|more than|less than|"
    r"plus de|moins de|at least|au moins|list (?:all|the)|liste(?:z)? (?:les|tous)|within \d|à moins de \d|"
    r"g/t|grade|teneur)\b|[<>]=?\s*\d",
    re.IGNORECASE,
)


class Llm(Protocol):
    name: str
    model: str

    def json(self, system: str, user: str, schema: dict[str, Any], purpose: str) -> dict[str, Any]: ...


@dataclass
class Citation:
    doc_id: str
    page: int
    snippet: str


@dataclass
class Answer:
    question: str
    language: str
    mode: str  # "documents" | "sql" | "not_found"
    answer: str
    citations: list[Citation] = field(default_factory=list)
    sql: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[list[Any]] = field(default_factory=list)
    retrieval: str = ""
    backend: str = ""
    note: str = ""


ANSWER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "found": {"type": "boolean"},
        "answer": {"type": "string"},
        "citations": {"type": "array", "items": {"type": "integer"}},
    },
    "required": ["found", "answer", "citations"],
}

SQL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"sql": {"type": ["string", "null"]}, "reason": {"type": "string"}},
    "required": ["sql", "reason"],
}

DOC_SYSTEM = """You answer questions about historical mineral exploration reports from Quebec, using ONLY \
the numbered passages given (text from scanned pages, with OCR errors). Rules:
- Use only facts stated in the passages. If they do not contain the answer, return found=false.
- Cite the passage numbers you used in `citations`.
- Answer in {lang_name}, in one to three sentences. Copy numbers and units exactly as written.
- Never guess a value. If the passages disagree, say so."""

SQL_SYSTEM = """You write one DuckDB SELECT query that answers the question from these views only.
{schema}
Select the columns that answer the question (for example hole_id and the values asked about), plus
report and page for citation. Return {{"sql": "...", "reason": "..."}}.
If the question needs data that is not in these views
(for example coordinates of a named mine or headframe), return sql = null and explain in reason.
Never invent coordinates or values."""

SUMMARY_SYSTEM = (
    "You state the result of a database query in {lang_name}, as one or two complete sentences "
    "that repeat what was asked (never a bare number), using only the rows given. Copy numbers "
    "exactly. Do not add facts that are not in the rows."
)


def _lang_name(lang: str) -> str:
    return "French" if lang == "fr" else "English"


def looks_quantitative(question: str) -> bool:
    return bool(_QUANT.search(question))


def answer_documents(question: str, retriever: Retriever, llm: Llm, k: int = 6) -> Answer:
    lang = guess_language(question)
    hits = retriever.search(question, k=k)
    base = Answer(question, lang, "not_found", NOT_FOUND[lang], backend=f"{llm.name}/{llm.model}")
    if not hits:
        base.note = "no passage shares a word with the question"
        return base
    base.retrieval = hits[0].method
    passages = "\n\n".join(
        f"[{i}] ({h.doc_id}, page {h.page})\n{h.text}" for i, h in enumerate(hits, start=1)
    )
    out = llm.json(
        DOC_SYSTEM.format(lang_name=_lang_name(lang)),
        f"Question: {question}\n\nPassages:\n{passages}",
        ANSWER_SCHEMA,
        "qa_answer",
    )
    valid = sorted({int(c) for c in out.get("citations", []) if isinstance(c, int) and 1 <= c <= len(hits)})
    if not out.get("found") or not valid or not str(out.get("answer", "")).strip():
        base.note = (
            "model found no supported answer" if not out.get("found") else "answer had no valid citation"
        )
        return base
    cites = [
        Citation(hits[i - 1].doc_id, hits[i - 1].page, snippet(hits[i - 1].text, question)) for i in valid
    ]
    return Answer(
        question, lang, "documents", str(out["answer"]).strip(), cites,
        retrieval=hits[0].method, backend=f"{llm.name}/{llm.model}",
    )  # fmt: skip


def answer_sql(question: str, con: duckdb.DuckDBPyConnection, llm: Llm) -> Answer | None:
    """Return None when the question cannot be answered from the views (caller falls back)."""
    lang = guess_language(question)
    plan = llm.json(SQL_SYSTEM.format(schema=SCHEMA_DOC), f"Question: {question}", SQL_SCHEMA, "qa_sql")
    sql = plan.get("sql")
    if not sql:
        return None
    try:
        res: SqlResult = run_sql(con, str(sql))
    except (UnsafeSqlError, duckdb.Error) as exc:
        backend = f"{llm.name}/{llm.model}"
        return Answer(question, lang, "not_found", NOT_FOUND[lang], sql=str(sql), backend=backend,
                      note=f"query refused or failed: {exc}")  # fmt: skip
    cites: list[Citation] = []
    if "report" in res.columns and "page" in res.columns:
        ri, pi = res.columns.index("report"), res.columns.index("page")
        seen: set[tuple[str, int]] = set()
        for r in res.rows:
            if r[ri] is not None and r[pi] is not None and (str(r[ri]), int(r[pi])) not in seen:
                seen.add((str(r[ri]), int(r[pi])))
                cites.append(Citation(str(r[ri]), int(r[pi]), ""))
    if not cites and (prov := provenance_sql(res.sql)):
        try:  # an aggregate: cite the pages of the rows it was computed from
            for rep, pg in run_sql(con, prov).rows[:20]:
                if rep is not None and pg is not None:
                    label = "ligne comptée dans le résultat" if lang == "fr" else "row counted in the result"
                    cites.append(Citation(str(rep), int(pg), label))
        except (UnsafeSqlError, duckdb.Error):
            pass
    if not res.rows:
        text = (
            "No rows match in the extracted tables."
            if lang == "en"
            else "Aucune ligne ne correspond dans les tables extraites."
        )
    else:
        preview = "\n".join(
            ", ".join(f"{c}={v}" for c, v in zip(res.columns, r, strict=True)) for r in res.rows[:30]
        )
        out = llm.json(
            SUMMARY_SYSTEM.format(lang_name=_lang_name(lang)),
            f"Question: {question}\nSQL: {res.sql}\n"
            f"Rows ({len(res.rows)}{'+' if res.truncated else ''}):\n{preview}",
            {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]},
            "qa_answer",
        )
        text = str(out.get("answer", "")).strip() or f"{len(res.rows)} rows."
    return Answer(question, lang, "sql", text, cites[:20], sql=res.sql, columns=res.columns,
                  rows=res.rows, backend=f"{llm.name}/{llm.model}")  # fmt: skip


def ask(question: str, con: duckdb.DuckDBPyConnection, retriever: Retriever, llm: Llm) -> Answer:
    if looks_quantitative(question):
        got = answer_sql(question, con, llm)
        if got is not None and (got.mode == "sql" and got.rows):
            return got
        fallback = answer_documents(question, retriever, llm)
        if got is not None and got.sql and fallback.mode == "not_found":
            fallback.sql, fallback.note = got.sql, got.note or "the query returned no rows"
        return fallback
    return answer_documents(question, retriever, llm)
